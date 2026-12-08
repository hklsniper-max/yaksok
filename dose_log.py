"""복용 슬롯 상태 관리 — Streamlit에 의존하지 않는 순수 파이썬 모듈(단위 테스트 가능).

저장 구조 (날짜 → 약 id → 슬롯 id → 기록):
    {
      "2026-12-08": {
        "1": {"08:00": {"taken": True,  "taken_at": "2026-12-08T08:03:12"},
              "20:00": {"taken": False, "taken_at": None}},
        "2": {"20:00": {"taken": False, "taken_at": None}}
      }
    }
- 슬롯은 "인덱스"가 아니라 "HH:MM 문자열(slot_id)"로 식별한다. 순서·개수가 바뀌어도 다른 슬롯과 섞이지 않는다.
- 모든 쓰기는 mark()/cancel() 두 함수만 거치고, 각각 '그 슬롯 하나'만 바꾼다(멱등).
"""
import re
from datetime import datetime

EARLY_MIN = 60   # 슬롯 시각보다 이만큼(분) 넘게 이르면 '미리 체크' 확인을 받는다
SOON_MIN = 10    # 슬롯 시각 N분 전부터는 '예정'이 아니라 '미복용(임박)'으로 표시

TAKEN, SCHEDULED, PENDING = "taken", "scheduled", "pending"
LABELS = {TAKEN: "복용 완료", SCHEDULED: "예정", PENDING: "미복용"}


def norm_slot(t):
    """'8:00' / '08:00:00' → '08:00' (슬롯 id 정규화). 형식이 틀리면 ValueError."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*", str(t))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"잘못된 복용 시각: {t!r}")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def slot_minutes(slot):
    h, m = norm_slot(slot).split(":")
    return int(h) * 60 + int(m)


def now_iso(dt=None):
    return (dt or datetime.now()).isoformat(timespec="seconds")


# ---------------- 저장소 ----------------
def _rec(log, day, mid, slot, create=False):
    slot = norm_slot(slot)
    node = log.setdefault(day, {}).setdefault(str(mid), {}) if create else log.get(day, {}).get(str(mid), {})
    if create:
        return node.setdefault(slot, {"taken": False, "taken_at": None})
    return node.get(slot)


def is_taken(log, day, mid, slot):
    r = _rec(log, day, mid, slot)
    return bool(r and r["taken"])


def taken_at(log, day, mid, slot):
    r = _rec(log, day, mid, slot)
    return r["taken_at"] if r and r["taken"] else None


def mark(log, day, mid, slot, when_iso):
    """해당 슬롯 하나만 '복용 완료'. 이미 완료면 아무것도 하지 않고 False(=중복 클릭 무시)."""
    r = _rec(log, day, mid, slot, create=True)
    if r["taken"]:
        return False
    r["taken"], r["taken_at"] = True, when_iso
    return True


def cancel(log, day, mid, slot):
    """해당 슬롯 하나만 '미복용'으로 되돌림. 이미 미복용이면 False."""
    r = _rec(log, day, mid, slot, create=True)
    if not r["taken"]:
        return False
    r["taken"], r["taken_at"] = False, None
    return True


# ---------------- 표시 상태 · 클릭 판정 ----------------
def slot_status(taken, slot, now_min):
    """미복용 / 복용 완료 / 예정 — 세 가지로만 표시한다."""
    if taken:
        return TAKEN
    return SCHEDULED if slot_minutes(slot) - now_min > SOON_MIN else PENDING


def decide_click(taken, slot, now_min, early_min=EARLY_MIN):
    """버튼을 눌렀을 때 무엇을 할지 결정한다. 같은 슬롯의 상태만 보고 판단한다.
    - ask_cancel : 이미 완료된 슬롯 → '체크를 취소하시겠습니까?'
    - ask_early  : 아직 한참 이른 슬롯 → '정말 미리 복용 체크를 하시겠습니까?'
    - take       : 바로 복용 처리
    """
    if taken:
        return "ask_cancel"
    if slot_minutes(slot) - now_min > early_min:
        return "ask_early"
    return "take"


def confirm_text(kind, slot):
    slot = norm_slot(slot)
    return {"ask_cancel": f"이미 {slot} 복용이 완료되었습니다. 체크를 취소하시겠습니까?",
            "ask_early": f"아직 {slot} 복용 시간이 아닙니다. 정말 미리 복용 체크를 하시겠습니까?"}[kind]
