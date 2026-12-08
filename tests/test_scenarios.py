"""실행: cd my_doctor_agent && python -m unittest discover -s tests -v   (Streamlit 설치 불필요)"""
import csv
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import fake_streamlit  # noqa: E402

st = fake_streamlit.install()
import config  # noqa: E402
import dose_log as DL  # noqa: E402
import drug_store  # noqa: E402
import engine as E  # noqa: E402
import ui_components as U  # noqa: E402
import utils as X  # noqa: E402

ss = st.session_state
D1, D2 = datetime(2026, 12, 8), datetime(2026, 12, 9)


def at(day, hh, mm=0):
    return day.replace(hour=hh, minute=mm)


class Base(unittest.TestCase):
    def setUp(self):
        ss.clear()
        X.init_state()
        ss.meds = []
        X.add_med(X.get_entry("타이레놀정500mg"), ["08:00", "20:00"], 20)   # id 1: 하루 2회
        X.add_med(X.get_entry("지르텍정10mg"), ["20:00"], 10)               # id 2: 저녁 1회(같은 20:00 슬롯, 다른 약)
        ss.sim_on, ss.sim_speed, ss.sim_snapshot = True, 0, None             # 시계 정지 모드
        self.go(at(D1, 8, 5))
        X.ensure_daily_reset()

    def go(self, dt):
        X.set_sim(dt)
        X.ensure_daily_reset()

    def render(self, mid=1, scope="home"):
        st.rec = fake_streamlit.Rec()
        U.slot_controls(X.find_med(mid), scope)
        return st.rec

    def click(self, slot, mid=1, scope="home"):
        rec = self.render(mid, scope)
        key = f"slot_{scope}_{mid}_{slot}_{X.find_med(mid)['tver']}"
        b = rec.buttons[key]
        b["on_click"](*b["args"])            # Streamlit: 콜백 실행 후 스크립트 재실행
        return self.render(mid, scope)

    def answer(self, yes, mid=1, scope="home"):
        rec = self.render(mid, scope)
        key = f"cf_{'yes' if yes else 'no'}_{scope}_{mid}"
        b = rec.buttons[key]
        b["on_click"](*b["args"])
        return self.render(mid, scope)

    def taken(self, slot, mid=1):
        return DL.is_taken(ss.dose_log, ss.day_key, mid, slot)


class TestSlotIndependence(Base):
    def test_1_check_0800_does_not_touch_2000(self):
        rec = self.click("08:00")
        self.assertTrue(self.taken("08:00"))
        self.assertFalse(self.taken("20:00"))
        self.assertEqual(rec.buttons["slot_home_1_08:00_0"]["label"], "취소")
        self.assertEqual(rec.buttons["slot_home_1_20:00_0"]["label"], "복용 체크")  # 버튼이 20:00으로 '이동'하지 않는다

    def test_2_reclick_0800_asks_cancel_and_never_checks_2000(self):
        self.click("08:00")
        rec = self.click("08:00")                                   # 같은 버튼을 한 번 더
        self.assertIn("이미 08:00 복용이 완료되었습니다. 체크를 취소하시겠습니까?", "".join(rec.markdown))
        self.assertTrue(self.taken("08:00"))
        self.assertFalse(self.taken("20:00"))
        self.answer(False)                                          # '아니요'
        self.assertTrue(self.taken("08:00")); self.assertFalse(self.taken("20:00"))
        self.click("08:00"); self.answer(True)                      # '네, 취소할게요'
        self.assertFalse(self.taken("08:00")); self.assertFalse(self.taken("20:00"))

    def test_3_early_2000_needs_confirmation(self):
        self.click("08:00")
        rec = self.click("20:00")                                   # 지금 08:05
        self.assertIn("아직 20:00 복용 시간이 아닙니다. 정말 미리 복용 체크를 하시겠습니까?", "".join(rec.markdown))
        self.assertFalse(self.taken("20:00"))                       # 확인 전에는 체크되지 않음
        self.answer(False)
        self.assertFalse(self.taken("20:00"))
        self.click("20:00"); self.answer(True)
        self.assertTrue(self.taken("08:00")); self.assertTrue(self.taken("20:00"))

    def test_4_slot_at_2000_no_confirmation_when_due(self):
        self.go(at(D1, 19, 55))
        self.click("20:00")                                         # 5분 전 → 바로 체크
        self.assertTrue(self.taken("20:00")); self.assertFalse(self.taken("08:00"))

    def test_5_same_time_other_med_is_independent(self):
        self.go(at(D1, 19, 59))
        self.click("20:00", mid=1)
        self.assertTrue(self.taken("20:00", 1)); self.assertFalse(self.taken("20:00", 2))

    def test_6_new_day_resets_and_keeps_history(self):
        self.click("08:00"); self.go(at(D1, 19, 59)); self.click("20:00")
        self.go(at(D2, 7, 50))
        self.assertEqual(X.find_med(1)["done"], [False, False])
        self.assertEqual(X.today_stats(), (0, 3))
        self.assertTrue(DL.is_taken(ss.dose_log, "2026-12-08", 1, "08:00"))   # 어제 기록은 보존
        self.go(at(D2, 8, 1)); self.click("08:00")
        self.assertTrue(self.taken("08:00")); self.assertFalse(self.taken("20:00"))

    def test_7_idempotent_and_counters(self):
        before = (ss.points, X.find_med(1)["taken"])
        for _ in range(3):                                          # 같은 on_click이 여러 번 실행돼도
            X.set_slot(1, "08:00", True)
        self.assertEqual((ss.points, X.find_med(1)["taken"]), (before[0] + 10, before[1] + 1))
        X.set_slot(1, "08:00", False); X.set_slot(1, "08:00", False)
        self.assertEqual((ss.points, X.find_med(1)["taken"]), before)

    def test_8_stale_confirm_is_ignored(self):
        self.click("08:00"); self.click("08:00")                    # 취소 확인창이 열린 상태
        X.set_slot(1, "08:00", False)                               # 그 사이 다른 경로로 이미 취소됨
        self.answer(True)                                           # → '네'를 눌러도 되살아나거나 다른 슬롯이 바뀌지 않음
        self.assertFalse(self.taken("08:00")); self.assertFalse(self.taken("20:00"))

    def test_9_keys_unique_and_stable_per_slot(self):
        r = self.render()
        self.assertEqual(sorted(r.buttons), ["slot_home_1_08:00_0", "slot_home_1_20:00_0"])
        self.click("08:00")
        self.assertEqual(sorted(self.render().buttons), ["slot_home_1_08:00_0", "slot_home_1_20:00_0"])   # 체크해도 key 불변
        self.assertIn("slot_med_1_08:00_0", self.render(scope="med").buttons)                          # 화면별 prefix

    def test_10_change_times_keeps_other_slot(self):
        self.click("08:00")
        X.set_times(1, ["08:00", "13:00", "20:00"])
        self.assertEqual(X.find_med(1)["done"], [True, False, False])

    def test_11_status_labels(self):
        self.assertEqual(DL.slot_status(False, "08:00", 8 * 60 + 5), DL.PENDING)      # 미복용
        self.assertEqual(DL.slot_status(False, "20:00", 8 * 60 + 5), DL.SCHEDULED)    # 예정
        self.assertEqual(DL.slot_status(True, "08:00", 8 * 60 + 5), DL.TAKEN)         # 복용 완료

    def test_12_test_mode_restore_brings_back_log(self):
        self.click("08:00")
        X.stop_test()                                               # 스냅샷이 없으면 그대로
        ss.sim_on = False
        X.start_test(at(D1, 9, 0)); self.click("08:00"); X.set_slot(1, "20:00", True)
        self.assertTrue(self.taken("20:00"))
        X.stop_test()
        self.assertFalse(DL.is_taken(ss.dose_log, "2026-12-08", 1, "20:00"))


class TestHybridApi(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.patches = [mock.patch.object(X, "CACHE_PATH", os.path.join(t, "drugs_cache.json")),
                        mock.patch.object(drug_store, "STATIC_CSV", os.path.join(t, "s.csv")),
                        mock.patch.object(drug_store, "STATIC_JSON", os.path.join(t, "s.json"))]
        for p in self.patches:
            p.start()
        with open(drug_store.STATIC_CSV, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["itemName", "entpName", "itemSeq", "efcyQesitm"]); w.writeheader()
            w.writerow({"itemName": "테스트정 500mg", "entpName": "가나다제약", "itemSeq": "1", "efcyQesitm": "<p>시험용 효능</p>"})
        self.api = mock.Mock(return_value={"total": 1, "items": [{**{k: "" for k in X.API_FIELDS}, "itemName": "라마바정", "itemSeq": "99", "entpName": "라마제약"}]})
        self.p_api = mock.patch.object(drug_store, "easy_drug_search", self.api); self.p_api.start()
        self.p_key = mock.patch.object(drug_store, "drug_api_key", lambda: "KEY"); self.p_key.start()

    def tearDown(self):
        for p in self.patches + [self.p_api, self.p_key]:
            p.stop()
        self.tmp.cleanup()

    def test_static_hit_skips_api(self):
        r = drug_store.hybrid_search("테스트정")
        self.assertEqual((r["source"], len(r["items"])), ("static", 1))
        self.assertEqual(r["items"][0]["efcyQesitm"], "시험용 효능")        # HTML 태그 제거
        self.api.assert_not_called()

    def test_miss_calls_api_once_then_cache(self):
        r1 = drug_store.hybrid_search("라마바")
        self.assertEqual(r1["source"], "api"); self.assertEqual(self.api.call_count, 1)
        r2 = drug_store.hybrid_search("라마바")
        self.assertEqual(r2["source"], "cache"); self.assertEqual(self.api.call_count, 1)   # 두 번째는 API 미호출
        self.assertNotIn("라마바정", [d["name"] for d in X.catalog()[0]])                    # 자동 캐시는 카탈로그를 오염시키지 않음

    def test_force_live_and_negative_cache(self):
        drug_store.hybrid_search("테스트정", force_live=True)
        self.assertEqual(self.api.call_count, 1)
        self.api.return_value = {"total": 0, "items": []}
        drug_store.hybrid_search("없는약"); drug_store.hybrid_search("없는약")
        self.assertEqual(self.api.call_count, 2)                                             # 실패한 검색어는 재호출하지 않음

    def test_no_key_falls_back_without_error(self):
        with mock.patch.object(drug_store, "drug_api_key", lambda: ""):
            r = drug_store.hybrid_search("라마바")
        self.assertEqual(r["source"], "none"); self.api.assert_not_called()

    def test_api_error_propagates_only_when_no_local(self):
        self.api.side_effect = X.DrugApiError("연결 실패")
        self.assertEqual(drug_store.hybrid_search("테스트정")["source"], "static")           # 로컬이 있으면 오류 없음
        with self.assertRaises(X.DrugApiError):
            drug_store.hybrid_search("모르는약")


class TestKeys(Base):
    ENVS = ["T_LLM_KEY"]

    def test_priority_byok_over_server(self):
        with mock.patch.dict(os.environ, {"T_LLM_KEY": "server"}):
            self.assertEqual(X.resolve_key(self.ENVS, ""), ("server", config.SERVER))
            self.assertEqual(X.resolve_key(self.ENVS, " mine "), ("mine", config.USER))
        os.environ.pop("T_LLM_KEY", None)
        self.assertEqual(X.resolve_key(self.ENVS, ""), ("", config.NONE))

    def test_shared_quota_only_for_server_key(self):
        ss.settings.update(provider="OpenAI", consent=True)
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "srv", "SHARED_LLM_SESSION_LIMIT": "2"}):
            cfg, _ = E.llm_config(); self.assertEqual(cfg["origin"], config.SERVER)
            ss.llm_shared_calls = 2
            cfg, why = E.llm_config(); self.assertIsNone(cfg); self.assertIn("한도", why)       # 공용 한도 소진 → 규칙 기반 폴백
            ss.settings["api_key_openai"] = "mine"
            cfg, _ = E.llm_config(); self.assertEqual((cfg["origin"], cfg["key"]), (config.USER, "mine"))  # 내 키는 한도 없음

    def test_dotenv_loaded_without_overriding_env(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"T_B": "real"}, clear=False):
            open(os.path.join(d, ".env"), "w").write('T_A="from_file"\nT_B=file\n# c\n')
            config._LOADED = False; config.load_env(d)
            self.assertEqual((os.environ["T_A"], os.environ["T_B"]), ("from_file", "real"))
        os.environ.pop("T_A", None); config._LOADED = True


if __name__ == "__main__":
    unittest.main()
