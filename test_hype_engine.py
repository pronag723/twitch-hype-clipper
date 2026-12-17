"""Offline unit tests for the hype trigger logic.

Run with:  python -m unittest test_hype_engine
"""

import unittest

from chat_monitor import DEFAULT_MARKERS, score_message
from hype_engine import HypeEngine


class HypeEngineTests(unittest.TestCase):
    def _calm(self, engine: HypeEngine, seconds: int) -> None:
        """Feed low, steady traffic to establish a baseline."""
        for t in range(seconds):
            engine.add_score(2, float(t))
            engine.tick(float(t))

    def test_burst_triggers_once(self):
        engine = HypeEngine(multiplier=3.0, cooldown=120.0)
        self._calm(engine, 150)

        triggers = []
        # A dense burst within one window.
        for i in range(20):
            engine.add_score(15, 150.0 + i * 0.05)
        for t in (151, 152, 153, 154):  # several ticks while burst is in window
            ev = engine.tick(float(t))
            if ev:
                triggers.append(ev)

        self.assertEqual(len(triggers), 1, "burst should fire exactly one trigger")
        self.assertGreater(triggers[0].score, triggers[0].avg * 3)

    def test_cooldown_suppresses_second_trigger(self):
        engine = HypeEngine(multiplier=3.0, cooldown=120.0)
        self._calm(engine, 60)
        for i in range(20):
            engine.add_score(20, 60.0 + i * 0.05)
        first = engine.tick(61.0)
        # Another burst shortly after, still inside cooldown.
        for i in range(20):
            engine.add_score(20, 90.0 + i * 0.05)
        second = engine.tick(91.0)
        self.assertIsNotNone(first)
        self.assertIsNone(second, "second burst within cooldown must be suppressed")

    def test_steady_low_traffic_never_triggers(self):
        engine = HypeEngine(multiplier=3.0, cooldown=120.0)
        fired = []
        for t in range(600):
            engine.add_score(3, float(t))
            ev = engine.tick(float(t))
            if ev:
                fired.append(ev)
        self.assertEqual(fired, [], "steady chat should never trigger")

    def test_scoring_picks_up_hype_markers(self):
        calm = score_message("hello everyone", DEFAULT_MARKERS)
        hype = score_message("АХАХАХ ору 😂 OMEGALUL ))))", DEFAULT_MARKERS)
        self.assertEqual(calm, 0)
        self.assertGreater(hype, calm)


if __name__ == "__main__":
    unittest.main()
