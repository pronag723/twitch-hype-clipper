"""Stream-start lookup and timecode formatting.

To print the *true* stream timecode (time since the broadcast actually went live)
we ask the Twitch Helix API. That needs an app access token, which we mint with
the client-credentials grant from a Twitch application's Client ID + Secret.
``GET /streams`` returns public data, so no user scopes are required.

Everything here uses the standard library only (urllib + json) — no third-party
HTTP dependency.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone

_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
_STREAMS_URL = "https://api.twitch.tv/helix/streams"


def _post_form(url: str, fields: dict[str, str]) -> dict:
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())


def _get_json(url: str, headers: dict[str, str]) -> dict:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())


def get_app_token(client_id: str, client_secret: str) -> str:
    """Mint an app access token via the client-credentials grant."""
    payload = _post_form(
        _TOKEN_URL,
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
        },
    )
    return payload["access_token"]


def get_stream_start(
    client_id: str, client_secret: str, channel: str
) -> datetime | None:
    """Return when the channel's current stream went live (UTC), or None.

    None means the channel is offline / not found, or the lookup failed — the
    caller should fall back to the connection time.
    """
    try:
        token = get_app_token(client_id, client_secret)
        url = f"{_STREAMS_URL}?{urllib.parse.urlencode({'user_login': channel})}"
        payload = _get_json(
            url,
            {"Client-Id": client_id, "Authorization": f"Bearer {token}"},
        )
    except Exception as exc:  # network / auth / parse — degrade gracefully
        print(f"[warn] Helix stream lookup failed: {exc}")
        return None

    data = payload.get("data") or []
    if not data:
        return None
    started_at = data[0].get("started_at")
    if not started_at:
        return None
    # e.g. "2026-06-06T18:00:00Z"
    return datetime.fromisoformat(started_at.replace("Z", "+00:00"))


def elapsed_since(start: datetime, now: datetime | None = None) -> float:
    """Seconds elapsed from ``start`` to ``now`` (defaults to current UTC)."""
    now = now or datetime.now(timezone.utc)
    return (now - start).total_seconds()


def format_timecode(seconds: float) -> str:
    """Format a duration in seconds as HH:MM:SS (clamped at zero)."""
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"
