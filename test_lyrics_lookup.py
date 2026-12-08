import io
import json
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import app


class LyricsLookupTests(unittest.TestCase):
    def setUp(self):
        app.app.config["TESTING"] = True
        self.client = app.app.test_client()

    def test_studio_does_not_prefill_an_unrelated_demo_track(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('id="song" value=""', html)
        self.assertIn('id="artist" value=""', html)

    @patch("app.fetch_lrclib")
    def test_synced_timestamps_scale_to_uploaded_audio_duration(self, fetch):
        fetch.return_value = [{
            "trackName": "Short Cut", "artistName": "Singer",
            "syncedLyrics": "[00:24.00]First line\n[00:48.00]Second line",
            "duration": 180,
        }]
        response = self.client.post("/api/lyrics", data={
            "song": "Short Cut", "artist": "Singer", "audio_duration": "150",
            "audio": (io.BytesIO(b"not actually audio"), "clip.mp3"),
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual([line["t"] for line in result["lines"]], [20.0, 40.0])
        self.assertAlmostEqual(result["sync_ratio"], 150 / 180)

    @patch("app.fetch_lrclib")
    def test_upload_file_duration_overrides_client_duration(self, fetch):
        fetch.return_value = [{
            "trackName": "Timed Song", "artistName": "Artist",
            "syncedLyrics": "[00:12.00]A line", "duration": 4,
        }]
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(bytes(48000))
        audio.seek(0)
        response = self.client.post("/api/lyrics", data={
            "song": "Timed Song", "artist": "Artist", "audio_duration": "2",
            "audio": (audio, "clip.wav"),
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["lines"][0]["t"], 9.0)
        self.assertEqual(result["sync_ratio"], 0.75)

    def test_extreme_duration_mismatch_does_not_warp_timestamps(self):
        lines = [{"t": 20.0, "text": "line"}]
        synced, ratio = app.sync_lines_to_duration(lines, 100, 200)
        self.assertEqual(synced, lines)
        self.assertEqual(ratio, 1.0)

    @patch("app.fetch_lrclib")
    def test_uploaded_track_returns_synced_lines(self, fetch):
        fetch.return_value = [{
            "trackName": "December", "artistName": "Neck Deep",
            "syncedLyrics": "[00:12.20]First line\n[00:16.00]Second line",
            "plainLyrics": "First line\nSecond line", "duration": 220,
        }]
        response = self.client.post("/api/lyrics", data={
            "song": "December", "artist": "Neck Deep",
            "audio": (io.BytesIO(b"not actually audio"), "track.mp3"),
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["lines"], [
            {"t": 12.2, "text": "First line"},
            {"t": 16.0, "text": "Second line"},
        ])

    @patch("app.fetch_lrclib", return_value=[])
    def test_missing_match_returns_clear_not_found(self, _fetch):
        response = self.client.post("/api/lyrics", data={"song": "Unknown song"})
        self.assertEqual(response.status_code, 404)
        self.assertIn("tidak ditemukan", response.get_json()["error"].lower())


if __name__ == "__main__":
    unittest.main()
