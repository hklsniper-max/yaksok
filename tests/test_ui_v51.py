"""v5.1 화면 개편 보조 로직 테스트: 시간대 라벨, 약국 영업 판정(자정 넘김 포함), 원클릭 복용 완료."""
import os
import sys
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import fake_streamlit  # noqa: E402

st = fake_streamlit.install()
import dose_log as DL  # noqa: E402
import ui_components as U  # noqa: E402
import utils as X  # noqa: E402
import pharmacy_view as P  # noqa: E402

ss = X.ss  # 다른 테스트 모듈이 먼저 설치한 가짜 세션을 공유한다


class PeriodTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(U.period_of("08:00"), "아침")
        self.assertEqual(U.period_of("12:30"), "점심")
        self.assertEqual(U.period_of("20:00"), "저녁")
        self.assertEqual(U.period_of("22:30"), "취침 전")


class PharmacyHoursTests(unittest.TestCase):
    NIGHT = P.META["새벽빛 심야약국"]
    DAY = P.META["우리동네 중앙약국"]

    def test_overnight_open_after_midnight(self):
        self.assertTrue(P.is_open(self.NIGHT, datetime(2026, 12, 8, 1, 30)))   # 화 01:30 (월 18:00~02:00)
        self.assertFalse(P.is_open(self.NIGHT, datetime(2026, 12, 8, 3, 0)))
        self.assertTrue(P.is_open(self.NIGHT, datetime(2026, 12, 8, 23, 0)))

    def test_closed_on_sunday(self):
        self.assertFalse(P.is_open(self.DAY, datetime(2026, 12, 13, 11, 0)))  # 일요일
        self.assertEqual(P.hours_text(self.DAY, datetime(2026, 12, 13, 11, 0)), "오늘 휴무")


class TakeGroupTests(unittest.TestCase):
    def setUp(self):
        ss.clear()
        X.init_state()
        ss.meds = []
        X.add_med(X.get_entry("타이레놀정500mg"), ["08:00", "20:00"], 20)
        X.add_med(X.get_entry("지르텍정10mg"), ["20:00"], 10)
        ss.sim_on, ss.sim_speed, ss.sim_snapshot = True, 0, None
        ss.group_confirm = None

    def go(self, h, m=0):
        X.set_sim(datetime(2026, 12, 8, h, m))
        X.ensure_daily_reset()

    def test_on_time_marks_only_that_slot(self):
        self.go(19, 55)
        U.take_group("20:00", [1, 2])
        self.assertTrue(DL.is_taken(ss.dose_log, ss.day_key, 1, "20:00"))
        self.assertTrue(DL.is_taken(ss.dose_log, ss.day_key, 2, "20:00"))
        self.assertFalse(DL.is_taken(ss.dose_log, ss.day_key, 1, "08:00"))

    def test_early_asks_first(self):
        self.go(15, 0)
        U.take_group("20:00", [1, 2])
        self.assertFalse(DL.is_taken(ss.dose_log, ss.day_key, 2, "20:00"))
        self.assertEqual(ss.group_confirm["slot"], "20:00")
        U.resolve_group(True)
        self.assertTrue(DL.is_taken(ss.dose_log, ss.day_key, 2, "20:00"))
        self.assertIsNone(ss.group_confirm)


if __name__ == "__main__":
    unittest.main()
