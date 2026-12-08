import unittest
from pathlib import Path

ROOT = Path(__file__).parent


class LightModeTests(unittest.TestCase):
    def test_studio_declares_color_scheme(self):
        css = (ROOT / "static" / "studio.css").read_text()
        self.assertIn("color-scheme:dark", css)
        html = (ROOT / "templates" / "studio.html").read_text()
        self.assertIn('name="color-scheme"', html)

    def test_studio_has_real_light_palette(self):
        css = (ROOT / "static" / "studio.css").read_text()
        self.assertIn("@media (prefers-color-scheme: light)", css)
        light = css.split("@media (prefers-color-scheme: light)", 1)[1]
        self.assertIn("color-scheme:light", light)
        self.assertIn("--fg:#1b1c1e", light)  # dark text on light UI
        self.assertIn("--p:#ffffff", light)

    def test_stage_stays_dark_for_rendering(self):
        css = (ROOT / "static" / "stage.css").read_text()
        self.assertIn("color-scheme:dark", css)
        self.assertNotIn("prefers-color-scheme: light", css)


if __name__ == "__main__":
    unittest.main()
