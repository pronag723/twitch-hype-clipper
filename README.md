# Twitch Hype Clipper

When chat suddenly takes off, this tool writes down the stream timestamp. Open the recording at that point to decide whether the moment is worth a clip.

[![CI](https://github.com/pronag723/twitch-hype-clipper/actions/workflows/ci.yml/badge.svg)](https://github.com/pronag723/twitch-hype-clipper/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-success.svg)](requirements.txt)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

The tool watches a live Twitch chat over raw IRC, scores every message for "hype",
and prints a **stream timecode** each time chat explodes. Those timecodes are cut
points — open the VOD, jump straight there, clip a minute either side.

```
🎬 Stream Highlight Clipper

[21:14:55] 🔥 HYPE — timecode 01:11:55 — score: 87 (avg: 9.2)
[21:31:02] 🔥 HYPE — timecode 01:28:02 — score: 74 (avg: 10.1)
```

The timecode is the **true broadcast timecode** — time since the stream actually
went live, looked up once at startup through the Twitch Helix API — so it lines
up with the VOD timeline even if you start the tool three hours into the stream.

---

## Try it in 10 seconds

No credentials, no network, no install:

```bash
git clone https://github.com/pronag723/twitch-hype-clipper.git
cd twitch-hype-clipper
python main.py --simulate
```

This replays a scripted timeline — 150 seconds of calm chat, then a six-second
burst — through the real scorer and the real detection engine:

```
🎬 Stream Highlight Clipper — SIMULATE mode (no network)

[18:07:35] 🔥 HYPE — timecode 01:07:30 — score: 23 (avg: 5.0)
# simulation ended — 1 hype moment(s), 264 messages
```

Exactly one trigger, in the middle of the burst, none during the calm stretch.
That contract is asserted in the test suite.

---

## Why it exists

I edit clips for a streamer. Finding the good moments meant watching the whole
VOD at 2× speed — roughly three hours of scrubbing per stream. Chat already knows
where the good moments are: it starts spamming `АХАХАХ`, `)))))`, `OMEGALUL`.
So instead of watching the video, watch the chat and write down the timestamps.

Clips cut with these timecodes did **~5M views** and brought the channel ~500
subscribers. The tool itself paid **$300** in editing work.

---

## How detection works

Anyone can count messages per second. The problem is that a channel with 40k
viewers is *always* fast, and a channel with 200 viewers is never fast — one
fixed threshold cannot serve both. So the engine compares chat against **itself**.

```
message ──► score_message()  ──► points
                                   │
                                   ▼
                        ┌──────────────────────┐
                        │ burst window (5s sum) │──┐
                        └──────────────────────┘  │
                                   │              │  ratio ≥ multiplier?
                                   ▼              │  AND above abs floor?
                        ┌──────────────────────┐  │  AND cooldown elapsed?
                        │ baseline (EMA, 120s) │──┘        │
                        └──────────────────────┘           ▼
                                                      🔥 TriggerEvent
```

| Piece | What it does | Why |
|---|---|---|
| `window_score` | sum of message scores in the last 5 s | catches the burst |
| `baseline` | EMA of `window_score`, 120 s half-life | the channel's own "calm" level |
| `multiplier` | burst must be ≥ 3× baseline | scales to any channel size |
| `abs_floor` | burst must clear 15 points outright | a dead chat can't trigger on two messages |
| `warmup` | no triggers in the first 30 s | the baseline hasn't learned the channel yet |
| `cooldown` | ≥ 120 s between triggers | one moment, one clip — not eight |

Because the baseline half-life (120 s) is far longer than the burst window (5 s),
a spike barely moves the baseline it is measured against — the detector doesn't
talk itself out of a long hype moment.

### Message scoring

Every line is scored on the things chat does when something is funny:

| Signal | Examples | Points |
|---|---|---|
| Marker words | `ору`, `орнул`, `кек`, `лол`, `lmao` | 4 each hit |
| Twitch emotes | `LUL`, `LULW`, `KEKW`, `OMEGALUL`, `PogChamp` | 4 each hit |
| Hype emoji | 😂 💀 🤣 🔥 😭 | 3 each |
| Keyboard / laugh runs | `))))`, `WWWW`, `АХАХАХАХ` | 3 + length bonus |
| ALL CAPS | `WHAT JUST HAPPENED` | 5 |

Defaults are tuned for a Russian-speaking audience. Replace them or add to them
at startup — no file editing:

```bash
python main.py --markers "+kekw, holy, insane"   # defaults plus these
python main.py --markers "lol, lmao, omg"        # only these
```

---

## Live usage

```bash
python main.py --channel https://twitch.tv/somestreamer
```

Anything you don't pass as a flag is prompted for:

```
Stream URL: https://www.twitch.tv/somestreamer
Twitch chat OAuth token (oauth:...): ********
Twitch app Client ID: ...

Marker words (comma-separated; prefix with + to extend defaults; Enter for defaults):
> +ору, орнул, kekw

Hype multiplier (default 3.0, lower = more sensitive):
>
Cooldown between triggers in seconds (default 120):
>

[21:03:12] Connected to #somestreamer
[21:03:12] Monitoring started. Waiting for hype...
```

While it runs, a live status line on stderr shows what the detector is thinking:

```
[live 01:12:04] msgs/s  6.4 | score    31 | avg   9.8 | cooldown  47s
```

Because it's on stderr, piping stdout to a file stays clean. Every run also
writes `session_<date>_<time>.log` with the connection info and all timecodes.

### All options

```
python main.py [--simulate] [--channel URL] [--markers LIST]
               [--multiplier X] [--cooldown SECONDS] [--no-log] [--version]
```

| Flag | Meaning |
|---|---|
| `--simulate` | offline replay, no credentials needed |
| `--channel` | stream URL or bare channel name |
| `--markers` | comma-separated words; `+` prefix extends the defaults |
| `--multiplier` | sensitivity — lower fires more often (default 3.0) |
| `--cooldown` | minimum seconds between triggers (default 120) |
| `--no-log` | don't write a session log file |

---

## Credentials

Two separate things, both free:

1. **A chat OAuth token** (`oauth:...`) for the IRC connection. Run the included
   helper to mint one through your own Twitch app:
   ```bash
   python get_chat_token.py
   ```
2. **A Twitch app Client ID + Secret** — used once at startup to look up when the
   broadcast went live. Create an app at
   [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps); the OAuth
   redirect URL can be `http://localhost:3000`.

Set them as environment variables to skip the prompts:

```powershell
$env:TWITCH_CHAT_TOKEN     = "oauth:..."
$env:TWITCH_CLIENT_ID      = "..."
$env:TWITCH_CLIENT_SECRET  = "..."
```

> If the stream is offline or the lookup fails, the tool warns you and measures
> timecodes from connection time instead. It never dies on a failed lookup.

---

## Requirements

Python 3.10+. **No third-party packages** — the chat connection is a raw IRC
socket (`socket`) and every HTTP call uses `urllib`. `requirements.txt` is
intentionally empty; `pip install` is not a step.

---

## Project layout

```
twitch-hype-clipper/
├── main.py              # CLI, live orchestration, status line, session log
├── chat_monitor.py      # raw IRC socket + message scoring
├── hype_engine.py       # burst window, baseline EMA, trigger rules  ← the interesting part
├── timecode.py          # Helix stream-start lookup, HH:MM:SS formatting
├── get_chat_token.py    # one-time OAuth helper (local callback server)
├── test_hype_engine.py  # trigger logic: fires once, respects cooldown, ignores calm chat
├── test_scoring.py      # scoring + IRC line parsing
└── test_cli.py          # argument/URL/marker parsing, timecode math, simulate contract
```

`hype_engine.py` is pure and network-free — it takes `(points, timestamp)` in and
returns trigger events out, which is why the whole detector is testable offline.

---

## Tests

```bash
python -m unittest discover -p "test_*.py"
```

```
Ran 35 tests in 0.017s

OK
```

Covered: burst fires exactly one trigger; cooldown suppresses the second;
steady traffic never fires; scoring is case-insensitive and counts repeats;
IRC lines with colons in the body parse correctly; timecodes clamp at zero and
pass 100 hours; `--help` exits 0 instead of falling into live mode.

CI runs the suite on Python 3.10–3.13 on every push.

---

## Tuning

| Symptom | Fix |
|---|---|
| Too many triggers | raise `--multiplier` to 4.0, or `--cooldown` to 180 |
| Missing moments | lower `--multiplier` to 2.5, add marker words |
| Nothing fires at all | chat may be too slow to clear the 15-point floor |
| Token rejected | chat tokens expire — re-run `get_chat_token.py` |

---

## License

[MIT](LICENSE).
