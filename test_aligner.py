import unittest

from aligner import align_words


class AlignWordsTests(unittest.TestCase):
    def test_matched_words_inherit_vocal_timestamps(self):
        lines = [{"t": 12.2, "text": "stuck in a moment"},
                 {"t": 16.0, "text": "long lonely december"}]
        heard = [
            {"w": "Stuck", "t": 12.4, "end": 12.7},
            {"w": "in", "t": 12.7, "end": 12.85},
            {"w": "a", "t": 12.85, "end": 12.95},
            {"w": "moment,", "t": 13.1, "end": 13.8},
            {"w": "long", "t": 16.2, "end": 16.6},
            {"w": "lonely", "t": 16.7, "end": 17.3},
            {"w": "December", "t": 17.4, "end": 18.2},
        ]
        out = align_words(lines, heard)
        self.assertIsNotNone(out)
        self.assertEqual(out[0]["t"], 12.4)
        self.assertEqual([w["w"] for w in out[0]["words"]],
                         ["stuck", "in", "a", "moment"])
        self.assertEqual(out[1]["words"][-1]["end"], 18.2)

    def test_unmatched_word_is_interpolated_between_anchors(self):
        lines = [{"t": 10.0, "text": "hello brave world"}]
        heard = [{"w": "hello", "t": 10.0, "end": 10.4},
                 {"w": "world", "t": 11.4, "end": 12.0}]
        out = align_words(lines, heard)
        self.assertIsNotNone(out)
        brave = out[0]["words"][1]
        self.assertGreaterEqual(brave["t"], 10.4)
        self.assertLessEqual(brave["end"], 11.4)

    def test_low_match_ratio_falls_back(self):
        lines = [{"t": 1.0, "text": "completely different lyric words here"}]
        heard = [{"w": "unrelated", "t": 1.0, "end": 1.3}]
        self.assertIsNone(align_words(lines, heard))

    def test_word_times_are_monotonic(self):
        lines = [{"t": 5.0, "text": "one two three four"}]
        heard = [{"w": w, "t": 5.0 + i, "end": 5.4 + i}
                 for i, w in enumerate(["one", "two", "three", "four"])]
        out = align_words(lines, heard)
        starts = [w["t"] for w in out[0]["words"]]
        self.assertEqual(starts, sorted(starts))


if __name__ == "__main__":
    unittest.main()
