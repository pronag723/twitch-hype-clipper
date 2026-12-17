"""Unit tests for message scoring and the IRC line parser."""

import unittest

from chat_monitor import DEFAULT_MARKERS, _extract_privmsg, score_message


class ScoringTests(unittest.TestCase):
    def test_neutral_message_scores_zero(self):
        self.assertEqual(score_message("what time does he start", DEFAULT_MARKERS), 0)

    def test_empty_message_scores_zero(self):
        self.assertEqual(score_message("", DEFAULT_MARKERS), 0)

    def test_marker_word_counts_each_occurrence(self):
        once = score_message("kek", DEFAULT_MARKERS)
        twice = score_message("kek kek", DEFAULT_MARKERS)
        self.assertGreater(once, 0)
        self.assertEqual(twice, 2 * once)

    def test_emoji_and_markers_stack(self):
        markers_only = score_message("ору", DEFAULT_MARKERS)
        with_emoji = score_message("ору 😂", DEFAULT_MARKERS)
        self.assertGreater(with_emoji, markers_only)

    def test_longer_runs_score_higher(self):
        short = score_message(")))", DEFAULT_MARKERS)
        long = score_message(")))))))))))", DEFAULT_MARKERS)
        self.assertGreater(long, short)

    def test_all_caps_bonus_needs_enough_letters(self):
        # Too few letters to count as a caps explosion.
        self.assertEqual(score_message("OK!", DEFAULT_MARKERS), 0)
        self.assertGreater(score_message("WHAT JUST HAPPENED", DEFAULT_MARKERS), 0)

    def test_custom_markers_replace_defaults(self):
        self.assertEqual(score_message("kek", ["banana"]), 0)
        self.assertGreater(score_message("banana", ["banana"]), 0)

    def test_marker_matching_is_case_insensitive(self):
        # "KekW" is mixed case, so the ALL-CAPS bonus does not confound this.
        self.assertEqual(
            score_message("KekW", DEFAULT_MARKERS),
            score_message("kekw", DEFAULT_MARKERS),
        )

    def test_all_caps_adds_on_top_of_marker_hits(self):
        self.assertGreater(
            score_message("KEKW", DEFAULT_MARKERS),
            score_message("kekw", DEFAULT_MARKERS),
        )

    def test_hype_outscores_calm_by_a_wide_margin(self):
        calm = score_message("hello everyone", DEFAULT_MARKERS)
        hype = score_message("АХАХАХ ору 😂 OMEGALUL ))))", DEFAULT_MARKERS)
        self.assertEqual(calm, 0)
        self.assertGreater(hype, 15)


class PrivmsgParsingTests(unittest.TestCase):
    def test_extracts_message_body(self):
        line = ":bob!bob@bob.tmi.twitch.tv PRIVMSG #channel :hello there"
        self.assertEqual(_extract_privmsg(line), "hello there")

    def test_keeps_colons_inside_the_body(self):
        line = ":bob!bob@bob.tmi.twitch.tv PRIVMSG #channel :time is 12:30 :)"
        self.assertEqual(_extract_privmsg(line), "time is 12:30 :)")

    def test_ignores_non_privmsg_lines(self):
        self.assertIsNone(_extract_privmsg(":tmi.twitch.tv 001 nick :Welcome"))
        self.assertIsNone(_extract_privmsg("PING :tmi.twitch.tv"))

    def test_malformed_privmsg_returns_none(self):
        self.assertIsNone(_extract_privmsg(":bob PRIVMSG #channel"))


if __name__ == "__main__":
    unittest.main()
