import unittest
from pathlib import Path


TEMPLATE = Path(__file__).parent / "templates" / "studio.html"


class PreviewAudioTests(unittest.TestCase):
    def test_render_payload_includes_selected_audio_file(self):
        source = TEMPLATE.read_text()
        form_builder = source.split("function buildForm(includeAudio = false)", 1)[1].split("/* preview refresh */", 1)[0]
        self.assertIn("function buildForm(includeAudio = false)", source)
        self.assertIn("if (includeAudio && audioFile) fd.append('audio', audioFile, audioFile.name)", form_builder)
        render = source.split("/* render */", 1)[1].split("async function poll", 1)[0]
        self.assertIn("const fd = buildForm(true)", render)

    def test_preview_playback_uses_audio_clock_when_track_is_loaded(self):
        source = TEMPLATE.read_text()
        playback = source.split("/* preview playback */", 1)[1].split("/* render */", 1)[0]
        self.assertIn("audioEl.currentTime", playback)
        self.assertIn("audioEl.play()", playback)
        self.assertIn("audioEl.pause()", playback)

    def test_audio_upload_stores_a_local_preview_source(self):
        source = TEMPLATE.read_text()
        upload = source.split("/* uploads */", 1)[1].split("/* form payload */", 1)[0]
        self.assertIn("URL.createObjectURL(f)", upload)
        self.assertIn("audioEl.src", upload)


if __name__ == "__main__":
    unittest.main()
