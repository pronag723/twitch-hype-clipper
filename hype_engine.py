"""Hype detection engine.

Pure, network-free, and unit-testable. It receives per-message scores over time
and, on each ~1s tick, decides whether chat has "exploded" relative to its own
rolling baseline.

Model
-----
* Each message contributes ``points`` at a timestamp.
* ``window_score`` = sum of points in the last ``window_seconds`` (a short burst).
* ``baseline``     = exponential moving average of ``window_score`` over a long
  horizon (``baseline_half_life`` seconds). Because the horizon is long, a brief
  spike barely moves the baseline, so it stays close to the "calm" level.
* A trigger fires when the current burst is ``multiplier`` times the baseline,
  is above an absolute floor (so near-silent chat can't trigger on noise), and
  the cooldown since the last trigger has elapsed.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

# --- Tunable defaults (see plan: revisit after first live run) ----------------
WINDOW_SECONDS = 5.0          # length of the short "burst" window
BASELINE_HALF_LIFE = 120.0    # seconds for the baseline EMA to halve toward a value
MIN_BASELINE = 5.0            # floor for the baseline used in the ratio test
ABS_FLOOR = 15.0              # window_score must clear this absolute value to trigger
WARMUP_SECONDS = 30.0         # learn the baseline before allowing any trigger


@dataclass
class TriggerEvent:
    """Emitted when a hype spike is detected."""
    ts: float        # monotonic-ish timestamp passed to tick()
    score: float     # the burst score (window_score)
    avg: float       # the baseline it was compared against


class HypeEngine:
    def __init__(
        self,
        multiplier: float = 3.0,
        cooldown: float = 120.0,
        window_seconds: float = WINDOW_SECONDS,
        baseline_half_life: float = BASELINE_HALF_LIFE,
        min_baseline: float = MIN_BASELINE,
        abs_floor: float = ABS_FLOOR,
        warmup_seconds: float = WARMUP_SECONDS,
    ) -> None:
        self.multiplier = multiplier
        self.cooldown = cooldown
        self.window_seconds = window_seconds
        self.baseline_half_life = baseline_half_life
        self.min_baseline = min_baseline
        self.abs_floor = abs_floor
        self.warmup_seconds = warmup_seconds

        # (timestamp, points) for messages still inside the window.
        self._events: deque[tuple[float, float]] = deque()
        self.baseline: float = min_baseline
        self.window_score: float = 0.0
        self.message_rate: float = 0.0  # messages/sec over the window

        self._last_tick: float | None = None
        self._first_tick: float | None = None
        self._last_trigger: float = float("-inf")
        self._total_messages: int = 0

    # -- input ----------------------------------------------------------------
    def add_score(self, points: float, ts: float) -> None:
        """Record one scored chat message."""
        self._events.append((ts, points))
        self._total_messages += 1

    @property
    def total_messages(self) -> int:
        return self._total_messages

    # -- per-tick evaluation --------------------------------------------------
    def tick(self, now: float) -> TriggerEvent | None:
        """Advance the clock to ``now`` and return a TriggerEvent if one fires."""
        # Drop events that have aged out of the burst window.
        cutoff = now - self.window_seconds
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()

        self.window_score = sum(points for _, points in self._events)
        self.message_rate = len(self._events) / self.window_seconds

        # Update the long-horizon baseline EMA. dt-aware so it behaves the same
        # whether ticks land every 0.2s or every 1.0s.
        if self._last_tick is not None:
            dt = max(0.0, now - self._last_tick)
            decay = 0.5 ** (dt / self.baseline_half_life)
            self.baseline = decay * self.baseline + (1.0 - decay) * self.window_score
        if self._first_tick is None:
            self._first_tick = now
        self._last_tick = now

        # During warm-up the baseline is still learning the calm level, so a
        # half-full window would look like a spike. Suppress triggers until then.
        if (now - self._first_tick) < self.warmup_seconds:
            return None

        reference = max(self.baseline, self.min_baseline)
        spiked = (
            self.window_score >= self.multiplier * reference
            and self.window_score >= self.abs_floor
        )
        if spiked and (now - self._last_trigger) >= self.cooldown:
            self._last_trigger = now
            return TriggerEvent(ts=now, score=self.window_score, avg=self.baseline)
        return None

    def cooldown_remaining(self, now: float) -> float:
        """Seconds left before another trigger is allowed (0 if ready)."""
        return max(0.0, self.cooldown - (now - self._last_trigger))
