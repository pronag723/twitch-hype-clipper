"""Twitch chat connection (raw IRC socket) and message scoring.

The connection uses only the standard library ``socket`` — it speaks Twitch's
IRC protocol directly against ``irc.chat.twitch.tv``. The ``oauth:`` token from
https://twitchapps.com/tmi/ authenticates the read-only chat session.

``score_message`` turns a chat line into a "hype" number that the HypeEngine
aggregates. Scoring is heuristic and intentionally generous about matching the
kinds of spam that accompany a hype moment.
"""

from __future__ import annotations

import re
import socket
import urllib.request
from collections.abc import Iterator

IRC_HOST = "irc.chat.twitch.tv"
IRC_PORT = 6667
SOCKET_TIMEOUT = 1.0  # wake the loop ~1/s even when chat is silent

# Default marker words for a Russian-speaking audience (see README). The user
# can replace or extend this list at startup.
DEFAULT_MARKERS: list[str] = [
    "ору", "орнул", "орнула", "ахах", "хах", "кек", "лол", "лмао",
    "lol", "lmao", "kek",
    # Twitch emotes
    "lul", "lulw", "kekw", "omegalul", "pogchamp", "pog",
]

# Emoji that signal laughter / hype.
HYPE_EMOJI = ["😂", "💀", "🤣", "🔥", "😭"]

# Points
_MARKER_POINTS = 4
_EMOJI_POINTS = 3
_CAPS_BONUS = 5
_RUN_POINTS = 3  # per qualifying ")" / "w" / laugh run

_PAREN_RUN = re.compile(r"\){3,}")
_W_RUN = re.compile(r"(?i)w{3,}")
_LAUGH_RUN = re.compile(r"(?i)(?:ах|ха|az|ah){3,}")
_LETTERS = re.compile(r"[A-Za-zА-Яа-яЁё]")


def score_message(text: str, markers: list[str]) -> int:
    """Return a non-negative hype score for a single chat message."""
    if not text:
        return 0
    lower = text.lower()
    score = 0

    # Marker-word hits (substring match, each occurrence counts).
    for word in markers:
        w = word.lower()
        if not w:
            continue
        score += lower.count(w) * _MARKER_POINTS

    # Hype emoji.
    for emo in HYPE_EMOJI:
        score += text.count(emo) * _EMOJI_POINTS

    # Keyboard / laugh runs scale with length.
    for pattern in (_PAREN_RUN, _W_RUN, _LAUGH_RUN):
        for match in pattern.finditer(text):
            score += _RUN_POINTS + (len(match.group()) // 4)

    # ALL CAPS explosion (only if the message has enough letters to mean it).
    letters = _LETTERS.findall(text)
    if len(letters) >= 4 and all(c == c.upper() for c in letters):
        score += _CAPS_BONUS

    return score


def validate_token(token: str) -> str | None:
    """Return the login name owning ``token`` (for IRC NICK), or None.

    Uses Twitch's token-validation endpoint. If it fails we fall back to an
    anonymous justinfan nick (read-only) in :class:`ChatMonitor`.
    """
    raw = token[6:] if token.lower().startswith("oauth:") else token
    try:
        req = urllib.request.Request(
            "https://id.twitch.tv/oauth2/validate",
            headers={"Authorization": f"OAuth {raw}"},
        )
        import json

        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode()).get("login")
    except Exception:
        return None


class ChatMonitor:
    """Connects to a Twitch channel's chat and yields message/heartbeat events."""

    def __init__(self, channel: str, token: str, nick: str | None = None) -> None:
        self.channel = channel.lstrip("#").lower()
        raw = token[6:] if token.lower().startswith("oauth:") else token
        self._pass = f"oauth:{raw}"
        self._nick = nick
        self._sock: socket.socket | None = None
        self._buffer = ""

    def connect(self) -> None:
        if self._nick is None:
            self._nick = validate_token(self._pass) or "justinfan12345"
        sock = socket.create_connection((IRC_HOST, IRC_PORT), timeout=15)
        sock.settimeout(SOCKET_TIMEOUT)
        sock.sendall(f"PASS {self._pass}\r\n".encode())
        sock.sendall(f"NICK {self._nick}\r\n".encode())
        sock.sendall(f"JOIN #{self.channel}\r\n".encode())
        self._sock = sock

    def _send(self, line: str) -> None:
        assert self._sock is not None
        self._sock.sendall(f"{line}\r\n".encode())

    def events(self) -> Iterator[tuple[str, str]]:
        """Yield ('message', text) for chat lines and ('heartbeat', '') ~1/s.

        Handles PING/PONG keepalive internally. Runs until the socket closes or
        the caller stops consuming (e.g. KeyboardInterrupt).
        """
        assert self._sock is not None, "call connect() first"
        while True:
            try:
                chunk = self._sock.recv(4096)
            except socket.timeout:
                yield ("heartbeat", "")
                continue
            if not chunk:
                return  # connection closed
            self._buffer += chunk.decode("utf-8", errors="replace")

            lines = self._buffer.split("\r\n")
            self._buffer = lines.pop()  # keep any partial trailing line
            for line in lines:
                if not line:
                    continue
                if line.startswith("PING"):
                    self._send("PONG :tmi.twitch.tv")
                    continue
                text = _extract_privmsg(line)
                if text is not None:
                    yield ("message", text)

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None


def _extract_privmsg(line: str) -> str | None:
    """Pull the message body out of a PRIVMSG line, else None.

    Example line:
      :user!user@user.tmi.twitch.tv PRIVMSG #channel :hello there
    """
    if "PRIVMSG" not in line:
        return None
    marker = "PRIVMSG"
    idx = line.find(marker)
    rest = line[idx + len(marker):]
    body_idx = rest.find(" :")
    if body_idx == -1:
        return None
    return rest[body_idx + 2:]
