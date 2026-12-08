"""화면 테마 테스트: CSS 조합과 전환 시 기존 상태 유지. 실행: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import fake_streamlit  # noqa: E402

st = fake_streamlit.install()
import ui_components as U  # noqa: E402
from utils import THEME_ORIGINAL, THEME_PINK, DEFAULT_SETTINGS  # noqa: E402


class ThemeCssTests(unittest.TestCase):
    def test_original_css_is_unchanged(self):
        self.assertEqual(U.theme_css(THEME_ORIGINAL), U.CSS)

    def test_pink_css_extends_original_and_defines_palette(self):
        css = U.theme_css(THEME_PINK)
        self.assertTrue(css.startswith(U.CSS))
        self.assertIn("--accent:#C93A6E", css)

    def test_default_theme_is_original(self):
        self.assertEqual(DEFAULT_SETTINGS["theme"], THEME_ORIGINAL)


if __name__ == "__main__":
    unittest.main()
