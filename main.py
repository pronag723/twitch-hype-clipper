"""Stream Highlight Clipper — entry point.

Monitors a live Twitch stream's chat and prints a stream timecode whenever chat
explodes with hype. Use the timecodes as cut points in your video editor.

Run live:
    python main.py --channel https://twitch.tv/somestreamer

Try it offline (no network, replays a scripted hype moment):
    python main.py --simulate
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from chat_monitor import DEFAULT_MARKERS, ChatMonitor, score_message
from hype_engine import HypeEngine, TriggerEvent
from timecode import elapsed_since, format_timecode, get_stream_start

__version__ = "1.0.0"

STATUS_REFRESH = 0.5  # seconds between live status-line repaints

DEFAULT_MULTIPLIER = 3.0
DEFAULT_COOLDOWN = 120.0


# --- small input helpers ------------------------------------------------------
def parse_channel(url: str) -> str:
    """Accept a full URL, a bare channel name, or '#channel'."""
    url = url.strip()
    if "twitch.tv" in url:
        path = urllib.parse.urlparse(url if "://" in url else "https://" + url).path
        return path.strip("/").split("/")[0].lower()
    return url.lstrip("#").lower()


def build_markers(raw: str) -> list[str]:
    """Empty -> defaults; '+a, b' -> defaults plus a,b; 'a, b' -> replace."""
    raw = raw.strip()
    if not raw:
        return list(DEFAULT_MARKERS)
    extend = raw.startswith("+")
    if extend:
        raw = raw[1:]
    words = [w.strip() for w in raw.split(",") if w.strip()]
    if not words:
        return list(DEFAULT_MARKERS)
    return list(DEFAULT_MARKERS) + words if extend else words


def _float(raw: str, default: float) -> float:
    raw = raw.strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _safe_print(line: str) -> None:
    """print() that survives consoles which cannot encode emoji or Cyrillic."""
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(line.encode(encoding, errors="replace").decode(encoding), flush=True)


def _prompt(label: str, *, secret: bool = False) -> str:
    """Ask the user for a value, with a clear error when there is no terminal."""
    if not sys.stdin.isatty():
        raise SystemExit(
            f"error: {label} is required. stdin is not a terminal, so it cannot be "
            "prompted for — pass it as a flag or environment variable "
            "(see --help)."
        )
    return (getpass.getpass(label) if secret else input(label)).strip()


# --- session: shared trigger/display logic for live + simulate ----------------
class Session:
    """Formats triggers and the live status line for one monitoring run."""

    def __init__(
        self,
        engine: HypeEngine,
        markers: list[str],
        reference_start: datetime,
        log=None,
        show_status: bool | None = None,
        quiet: bool = False,
    ) -> None:
        self.engine = engine
        self.markers = markers
        self.reference_start = reference_start
        self.log = log
        self.quiet = quiet
        self.trigger_count = 0
        self.triggers: list[TriggerEvent] = []
        self._status_width = 0
        self._last_status = 0.0
        self._use_status = sys.stderr.isatty() if show_status is None else show_status

    def clear_status(self) -> None:
        if self._use_status and self._status_width:
            sys.stderr.write("\r" + " " * self._status_width + "\r")
            sys.stderr.flush()
            self._status_width = 0

    def show_status(self, now_wall: datetime, mono: float) -> None:
        if not self._use_status:
            return
        if (mono - self._last_status) < STATUS_REFRESH:
            return
        self._last_status = mono
        tc = format_timecode(elapsed_since(self.reference_start, now_wall))
        line = (
            f"[live {tc}] msgs/s {self.engine.message_rate:4.1f} | "
            f"score {self.engine.window_score:5.0f} | "
            f"avg {self.engine.baseline:5.1f} | "
            f"cooldown {self.engine.cooldown_remaining(mono):3.0f}s"
        )
        padded = line.ljust(self._status_width)
        sys.stderr.write("\r" + padded)
        sys.stderr.flush()
        self._status_width = len(line)

    def emit_trigger(self, ev: TriggerEvent, now_wall: datetime) -> None:
        self.trigger_count += 1
        self.triggers.append(ev)
        self.clear_status()
        clock = now_wall.astimezone().strftime("%H:%M:%S")
        tc = format_timecode(elapsed_since(self.reference_start, now_wall))
        line = (
            f"[{clock}] 🔥 HYPE — timecode {tc} — "
            f"score: {ev.score:.0f} (avg: {ev.avg:.1f})"
        )
        self.write(line)

    def write(self, line: str) -> None:
        if not self.quiet:
            _safe_print(line)
        if self.log:
            self.log.write(line + "\n")
            self.log.flush()


def _open_log(prefix: str, enabled: bool):
    if not enabled:
        return None, None
    path = f"{prefix}_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.log"
    return open(path, "w", encoding="utf-8"), path


# --- live mode ----------------------------------------------------------------
def run_live(args: argparse.Namespace) -> int:
    print("🎬 Stream Highlight Clipper\n")

    url = args.channel or _prompt("Stream URL: ")
    channel = parse_channel(url)
    if not channel:
        print("Could not parse a channel from that URL.", file=sys.stderr)
        return 1

    token = os.environ.get("TWITCH_CHAT_TOKEN") or _prompt(
        "Twitch chat OAuth token (oauth:...): ", secret=True
    )
    client_id = os.environ.get("TWITCH_CLIENT_ID") or _prompt("Twitch app Client ID: ")
    client_secret = os.environ.get("TWITCH_CLIENT_SECRET") or _prompt(
        "Twitch app Client Secret: ", secret=True
    )

    if args.markers is not None:
        markers = build_markers(args.markers)
    else:
        print(
            "\nMarker words (comma-separated; prefix with + to extend defaults; "
            "Enter for defaults):"
        )
        markers = build_markers(_prompt("> "))

    multiplier = args.multiplier
    if multiplier is None:
        multiplier = _float(
            _prompt("\nHype multiplier (default 3.0, lower = more sensitive): "),
            DEFAULT_MULTIPLIER,
        )
    cooldown = args.cooldown
    if cooldown is None:
        cooldown = _float(
            _prompt("Cooldown between triggers in seconds (default 120): "),
            DEFAULT_COOLDOWN,
        )

    # True stream timecode, with graceful fallback to connection time.
    started = get_stream_start(client_id, client_secret, channel)
    if started is None:
        print(
            "[warn] Stream offline or lookup failed — timecodes will be measured "
            "from connection time."
        )
        started = datetime.now(timezone.utc)

    monitor = ChatMonitor(channel, token)
    try:
        monitor.connect()
    except OSError as exc:
        print(f"Failed to connect to chat: {exc}", file=sys.stderr)
        return 1

    log, log_path = _open_log("session", not args.no_log)
    engine = HypeEngine(multiplier=multiplier, cooldown=cooldown)
    session = Session(engine, markers, started, log)

    connected = datetime.now().strftime("%H:%M:%S")
    session.write(f"[{connected}] Connected to #{channel}")
    session.write(f"[{connected}] Monitoring started. Waiting for hype...")
    if log_path:
        session.write(f"# session log — channel #{channel} — saved to {log_path}")

    try:
        for kind, text in monitor.events():
            mono = time.monotonic()
            now_wall = datetime.now(timezone.utc)
            if kind == "message":
                engine.add_score(score_message(text, markers), mono)
            ev = engine.tick(mono)
            if ev:
                session.emit_trigger(ev, now_wall)
            session.show_status(now_wall, mono)
    except KeyboardInterrupt:
        session.clear_status()
        print("\nStopping...")
    finally:
        monitor.close()
        session.clear_status()
        session.write(
            f"# session ended — {session.trigger_count} hype moment(s), "
            f"{engine.total_messages} messages seen"
        )
        if log:
            log.close()
            print(f"Session log saved to {log_path}")
    return 0


# --- simulate mode (offline verification) -------------------------------------
def simulated_timeline() -> list[tuple[str, float]]:
    """A scripted stream: ~150s of calm chat, then a 6s hype burst.

    Returns (message_text, virtual_timestamp) pairs.
    """
    events: list[tuple[str, float]] = []
    # Calm baseline: one low-score message per second.
    for t in range(0, 150):
        events.append(("kek" if t % 5 == 0 else "+", float(t)))
    # Hype burst: many high-score messages over 6 seconds.
    burst = ["АХАХАХ ору 😂", "WWWWW", "OMEGALUL )))) ", "орнул KEKW 💀", "ХАХАХАХ"]
    for t in range(150, 156):
        for i in range(18):
            events.append((burst[i % len(burst)], t + i * 0.05))
    # A little calm tail so the burst window can be evaluated.
    for t in range(156, 162):
        events.append(("+", float(t)))
    return events


def replay(session: Session, timeline: list[tuple[str, float]], stream_offset: float) -> None:
    """Feed a scripted timeline through the real scorer and engine.

    ``stream_offset`` pretends the broadcast started that many seconds before
    the timeline's t=0, so printed timecodes look like a real session.
    """
    last_second = -1
    for text, vt in timeline:
        session.engine.add_score(score_message(text, session.markers), vt)
        if int(vt) != last_second:  # tick once per virtual second (heartbeat cadence)
            last_second = int(vt)
            ev = session.engine.tick(vt)
            if ev:
                now_wall = session.reference_start + timedelta(seconds=stream_offset + vt)
                session.emit_trigger(ev, now_wall)


def run_simulate(args: argparse.Namespace) -> int:
    print("🎬 Stream Highlight Clipper — SIMULATE mode (no network)\n")
    engine = HypeEngine(
        multiplier=args.multiplier if args.multiplier is not None else DEFAULT_MULTIPLIER,
        cooldown=args.cooldown if args.cooldown is not None else DEFAULT_COOLDOWN,
    )
    log, log_path = _open_log("session_simulate", not args.no_log)
    session = Session(
        engine,
        build_markers(args.markers or ""),
        datetime.now(timezone.utc),
        log,
        show_status=False,  # deterministic output for verification
    )

    replay(session, simulated_timeline(), stream_offset=3900.0)  # 1h05m into the stream

    session.write(
        f"# simulation ended — {session.trigger_count} hype moment(s), "
        f"{engine.total_messages} messages"
    )
    if log:
        log.close()
        print(f"Log saved to {log_path}")

    # Verification contract: exactly one trigger should fire.
    if session.trigger_count != 1:
        print(
            f"error: expected exactly 1 trigger, got {session.trigger_count}",
            file=sys.stderr,
        )
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description=(
            "Print a Twitch stream timecode every time chat explodes with hype."
        ),
        epilog=(
            "Credentials are read from TWITCH_CHAT_TOKEN, TWITCH_CLIENT_ID and "
            "TWITCH_CLIENT_SECRET when set; otherwise you are prompted. "
            "Run `python main.py --simulate` to see the output with no network "
            "and no credentials."
        ),
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="replay a scripted calm-then-hype timeline offline and exit",
    )
    parser.add_argument(
        "--channel",
        metavar="URL",
        help="stream URL or channel name (prompted for if omitted)",
    )
    parser.add_argument(
        "--markers",
        metavar="LIST",
        help="comma-separated marker words; prefix with + to extend the defaults",
    )
    parser.add_argument(
        "--multiplier",
        type=float,
        metavar="X",
        help=f"burst must exceed this multiple of the baseline (default {DEFAULT_MULTIPLIER})",
    )
    parser.add_argument(
        "--cooldown",
        type=float,
        metavar="SECONDS",
        help=f"minimum gap between triggers (default {DEFAULT_COOLDOWN})",
    )
    parser.add_argument(
        "--no-log",
        action="store_true",
        help="do not write a session log file",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    # The tool prints emoji and Cyrillic; force UTF-8 so it works on Windows
    # consoles (cp1251/cp866) without crashing.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    args = build_parser().parse_args(argv)
    return run_simulate(args) if args.simulate else run_live(args)


if __name__ == "__main__":
    raise SystemExit(main())
