"""Unit tests for CLI parsing, timecode formatting and the simulate contract."""

import contextlib
import io
import unittest
from datetime import datetime, timedelta, timezone

import main as cli
from chat_monitor import DEFAULT_MARKERS
from timecode import elapsed_since, format_timecode


class ChannelParsingTests(unittest.TestCase):
    def test_full_url(self):
        self.assertEqual(cli.parse_channel("https://www.twitch.tv/Booster"), "booster")

    def test_url_without_scheme(self):
        self.assertEqual(cli.parse_channel("twitch.tv/booster"), "booster")

    def test_url_with_trailing_path(self):
        self.assertEqual(
            cli.parse_channel("https://twitch.tv/booster/videos?filter=all"), "booster"
        )

    def test_bare_name_and_hash(self):
        self.assertEqual(cli.parse_channel("Booster"), "booster")
        self.assertEqual(cli.parse_channel("#booster"), "booster")


class MarkerParsingTests(unittest.TestCase):
    def test_empty_uses_defaults(self):
        self.assertEqual(cli.build_markers("  "), DEFAULT_MARKERS)

    def test_plain_list_replaces_defaults(self):
        self.assertEqual(cli.build_markers("aaa, bbb"), ["aaa", "bbb"])

    def test_plus_prefix_extends_defaults(self):
        markers = cli.build_markers("+aaa, bbb")
        self.assertEqual(markers[: len(DEFAULT_MARKERS)], DEFAULT_MARKERS)
        self.assertEqual(markers[len(DEFAULT_MARKERS):], ["aaa", "bbb"])

    def test_only_separators_falls_back_to_defaults(self):
        self.assertEqual(cli.build_markers(" , , "), DEFAULT_MARKERS)


class TimecodeTests(unittest.TestCase):
    def test_format_basic(self):
        self.assertEqual(format_timecode(0), "00:00:00")
        self.assertEqual(format_timecode(59.9), "00:00:59")
        self.assertEqual(format_timecode(3661), "01:01:01")
        self.assertEqual(format_timecode(360000), "100:00:00")

    def test_negative_is_clamped(self):
        self.assertEqual(format_timecode(-10), "00:00:00")

    def test_elapsed_since(self):
        start = datetime(2026, 6, 6, 18, 0, tzinfo=timezone.utc)
        self.assertEqual(elapsed_since(start, start + timedelta(minutes=90)), 5400.0)


class ArgumentParsingTests(unittest.TestCase):
    def test_defaults(self):
        args = cli.build_parser().parse_args([])
        self.assertFalse(args.simulate)
        self.assertIsNone(args.channel)
        self.assertIsNone(args.multiplier)

    def test_flags(self):
        args = cli.build_parser().parse_args(
            ["--simulate", "--multiplier", "2.5", "--cooldown", "30", "--no-log"]
        )
        self.assertTrue(args.simulate)
        self.assertEqual(args.multiplier, 2.5)
        self.assertEqual(args.cooldown, 30.0)
        self.assertTrue(args.no_log)

    def test_help_exits_cleanly(self):
        """`--help` must print usage and exit 0, not fall through to live mode."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
            cli.build_parser().parse_args(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("--simulate", buf.getvalue())


class SimulateTests(unittest.TestCase):
    """The scripted timeline must produce exactly one hype moment."""

    def _run(self) -> cli.Session:
        engine = cli.HypeEngine(multiplier=3.0, cooldown=120.0)
        session = cli.Session(
            engine,
            list(DEFAULT_MARKERS),
            datetime(2026, 6, 6, 18, 0, tzinfo=timezone.utc),
            log=None,
            show_status=False,
            quiet=True,
        )
        cli.replay(session, cli.simulated_timeline(), stream_offset=3900.0)
        return session

    def test_exactly_one_trigger(self):
        self.assertEqual(self._run().trigger_count, 1)

    def test_trigger_lands_inside_the_scripted_burst(self):
        session = self._run()
        # The burst runs over virtual seconds 150..156.
        self.assertGreaterEqual(session.triggers[0].ts, 150.0)
        self.assertLessEqual(session.triggers[0].ts, 157.0)

    def test_calm_traffic_alone_never_triggers(self):
        calm = [(text, ts) for text, ts in cli.simulated_timeline() if ts < 150.0]
        engine = cli.HypeEngine(multiplier=3.0, cooldown=120.0)
        session = cli.Session(
            engine,
            list(DEFAULT_MARKERS),
            datetime.now(timezone.utc),
            show_status=False,
            quiet=True,
        )
        cli.replay(session, calm, stream_offset=0.0)
        self.assertEqual(session.trigger_count, 0)


if __name__ == "__main__":
    unittest.main()
