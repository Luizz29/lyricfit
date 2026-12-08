import unittest
from pathlib import Path

import renderer as R

ROOT = Path(__file__).parent


class WordTimingTests(unittest.TestCase):
    def test_renderer_preserves_word_timestamps(self):
        project = R.build_project({
            "lines": [{"t": 12.2, "text": "long lonely december",
                       "words": [{"w": "long", "t": 12.4, "end": 12.9},
                                 {"w": "lonely", "t": 13.0, "end": 13.8},
                                 {"w": "december", "t": 14.0, "end": 15.1}]}],
            "duration": 20, "theme": "player", "song": "December",
        })
        words = project["lines"][0]["words"]
        self.assertEqual([w["w"] for w in words], ["long", "lonely", "december"])
        self.assertEqual(words[0]["t"], 12.4)

    def test_renderer_drops_malformed_words(self):
        project = R.build_project({
            "lines": [{"t": 1, "text": "hello world",
                       "words": [{"w": "hello", "t": "x", "end": 2},
                                 {"w": "", "t": 1, "end": 2}]}],
            "duration": 10, "theme": "player", "song": "x",
        })
        self.assertNotIn("words", project["lines"][0])

    def test_stage_reveals_by_word_timestamps(self):
        source = (ROOT / "templates" / "stage.html").read_text()
        self.assertIn("function wordShown(L, t)", source)
        self.assertIn("L.words && L.words.length", source)

    def test_studio_carries_words_from_lyrics_response_to_payload(self):
        source = (ROOT / "templates" / "studio.html").read_text()
        self.assertIn("addRow(line.t, line.text, line.words)", source)
        self.assertIn("row.dataset.words", source)
        self.assertIn("line.words = words", source)
        self.assertIn("data.aligned", source)


if __name__ == "__main__":
    unittest.main()
