"""실행: cd my_doctor_agent && python -m unittest discover -s tests -v
Streamlit·실제 카메라·외부 API 없이 돌아간다. 외부 호출은 모두 mock으로 대체한다."""
import io
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import fake_streamlit  # noqa: E402

st = fake_streamlit.install()
import drug_match as M  # noqa: E402
import vision_ocr as V  # noqa: E402
import utils as X  # noqa: E402
from data import BUILTIN_DB  # noqa: E402

TEST_KEY = "TESTKEY-DO-NOT-LEAK-123"


def _png(size=(40, 20)):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, format="PNG")
    return buf.getvalue()


def _ok_response(text):
    resp = mock.MagicMock(status_code=200)
    resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
    return resp


class MatchTests(unittest.TestCase):
    def test_exact_name_with_strength_wins(self):
        top = M.score_candidates("타이레놀정500mg 아세트아미노펜", BUILTIN_DB)[0]
        self.assertEqual(top["name"], "타이레놀정500mg")
        self.assertEqual(top["level"], "높음")
        self.assertIn("제품명 일치", top["reasons"])

    def test_typo_is_fuzzy_matched_with_reason(self):
        names = [c for c in M.score_candidates("타이레노 500", BUILTIN_DB)]
        tylenol = [c for c in names if c["name"].startswith("타이레놀")]
        self.assertTrue(tylenol)
        self.assertGreaterEqual(tylenol[0]["score"], 50)
        self.assertTrue(any("유사도" in r for r in tylenol[0]["reasons"]))

    def test_strength_breaks_tie_between_same_brand(self):
        cands = M.score_candidates("타이레노 500 아세트아미노펜", BUILTIN_DB)
        self.assertEqual(cands[0]["name"], "타이레놀정500mg")
        self.assertTrue(any("용량 500" in r for r in cands[0]["reasons"]))

    def test_fuzzy_only_match_is_never_high_confidence(self):
        cands = M.score_candidates("타이레노", BUILTIN_DB)
        self.assertTrue(cands)
        self.assertTrue(all(c["level"] != "높음" for c in cands))

    def test_alias_matches_brand_short_name(self):
        top = M.score_candidates("판콜 감기", BUILTIN_DB)[0]
        self.assertEqual(top["name"], "판콜에이내복액")
        self.assertTrue(any("별칭" in r for r in top["reasons"]))

    def test_ingredient_only_is_low_confidence(self):
        cands = M.score_candidates("아세트아미노펜", BUILTIN_DB)
        self.assertTrue(cands)
        self.assertTrue(all(c["level"] == "낮음" for c in cands))

    def test_empty_text_gives_no_candidates(self):
        self.assertEqual(M.score_candidates("   ", BUILTIN_DB), [])

    def test_ingredient_keys_skip_unknown_placeholders(self):
        keys = M.ingredient_keys("성분 정보 미제공 - 허가정보 확인 필요")
        self.assertEqual(keys, [])
        self.assertIn("카페인", M.ingredient_keys("아세트아미노펜, 카페인무수물"))

    def test_manual_entry_is_saved_into_slots(self):
        entry = M.make_manual_entry("우리집 비타민D")
        med = X.make_med(entry, ["20:00", "8:00", "8:00"], 10, "", 7)
        self.assertEqual(med["times"], ["08:00", "20:00"])
        self.assertEqual(med["done"], [False, False])
        self.assertEqual(med["name"], "우리집 비타민D")
        self.assertEqual(med["total"], 10)


class VisionParseTests(unittest.TestCase):
    def test_parses_fenced_json_with_extra_text(self):
        text = "여기 결과예요\n```json\n{\"raw_text\": \"게보린 정\", \"products\": [\"게보린\"]}\n```"
        res = V.from_vision(V.parse_vision_json(text), "gemini")
        self.assertTrue(res["ok"])
        self.assertEqual(res["products"], ["게보린"])
        self.assertEqual(res["source"], "vision_llm")

    def test_empty_vision_result_is_not_ok(self):
        res = V.from_vision(V.parse_vision_json("{\"raw_text\": \"\", \"products\": []}"), "openai")
        self.assertFalse(res["ok"])

    def test_bad_json_raises_safe_message(self):
        with self.assertRaises(V.VisionError):
            V.parse_vision_json("글자를 못 읽었어요")


class OcrFallbackTests(unittest.TestCase):
    def test_no_key_and_no_tesseract_reports_manual_path(self):
        with mock.patch.object(V, "local_ocr_ready", return_value=False):
            res = V.read_image(_png(), vision=None, allow_local=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["source"], "none")
        self.assertIn("직접", res["message"])

    def test_vision_success_is_used_and_key_never_leaks(self):
        with mock.patch.object(V, "call_gemini", return_value="{\"raw_text\": \"지르텍\", \"products\": [\"지르텍\"]}"):
            res = V.read_image(_png(), vision={"provider": "gemini", "api_key": TEST_KEY, "model": "m"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["source"], "vision_llm")
        self.assertNotIn(TEST_KEY, repr(res))

    def test_vision_failure_falls_back_and_hides_key(self):
        with mock.patch.object(V, "call_gemini", side_effect=V.VisionError("Gemini 응답 오류 HTTP 429")), \
                mock.patch.object(V, "local_ocr_ready", return_value=False):
            res = V.read_image(_png(), vision={"provider": "gemini", "api_key": TEST_KEY, "model": "m"})
        self.assertFalse(res["ok"])
        self.assertIn("429", res["message"])
        self.assertNotIn(TEST_KEY, repr(res))

    def test_key_is_sent_in_header_not_url(self):
        with mock.patch.object(V.requests, "post", return_value=_ok_response("{\"raw_text\": \"x\"}")) as post:
            V.call_gemini(_png(), TEST_KEY, "gemini-test")
        url = post.call_args.args[0]
        self.assertNotIn(TEST_KEY, url)
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], TEST_KEY)

    def test_connection_error_does_not_echo_exception_text(self):
        import requests

        err = requests.RequestException(f"failed for key={TEST_KEY}")
        with mock.patch.object(V.requests, "post", side_effect=err):
            with self.assertRaises(V.VisionError) as cm:
                V.call_gemini(_png(), TEST_KEY, "m")
        self.assertNotIn(TEST_KEY, str(cm.exception))


class PreprocessTests(unittest.TestCase):
    def test_large_photo_is_resized_to_max_side(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow 미설치")
        from PIL import Image

        out = V.preprocess(_png((3000, 1000)), max_side=1000, contrast=1.2, sharpen=True, grayscale=True)
        img = Image.open(io.BytesIO(out))
        self.assertEqual(img.size[0], 1000)
        self.assertEqual(img.mode, "L")


if __name__ == "__main__":
    unittest.main()
