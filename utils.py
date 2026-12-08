"""e약은요 API·캐시·카탈로그, 세션 상태, 시간 시뮬레이션·자동 초기화, 복약 기록 조작."""
import copy
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone, time as dtime
from urllib.parse import unquote

import requests
import streamlit as st

import config
import dose_log as DL
from data import (API_FIELDS, BUILTIN_BY_NAME, BUILTIN_DB, CAT_GUESS, CAT_PRICE, CAT_TIMES, DEFAULT_DEPOSIT, DETAIL_FIELDS,
                  DRUG_KEY_NAMES, EASY_DRUG_URL, FOOD_SCAN_WORDS, TAG_KEYWORDS, _foods)

try:
    from zoneinfo import ZoneInfo
    KST = ZoneInfo("Asia/Seoul")
except Exception:
    KST = timezone(timedelta(hours=9))

CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drugs_cache.json")
SPEEDS = {"정지": 0, "1배": 1, "10배": 10, "60배": 60}
EXPIRE_OPTS = {"끄기": 0, "3분 후": 3, "10분 후": 10, "30분 후": 30}
ss = st.session_state
config.load_env()  # .env → 환경변수 (실제 환경변수가 우선)


# ---------------- 작은 헬퍼 ----------------
def uniq(seq):
    return list(dict.fromkeys(seq))


def short(s, n=90):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n].rstrip() + "…"


def won(n):
    return f"₩{int(n):,}"


def price_txt(p):
    return f"{won(p[0])}~{won(p[1])}" if p else "가격 정보 없음"


def hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def nm(ms):
    return ", ".join(f"**{m['name']}**" for m in ms)


def plain(ms):
    return ", ".join(m["name"] for m in ms)


def auto_tags(text):
    t = (text or "").replace(" ", "").lower()
    found = [tag for tag, kws in TAG_KEYWORDS.items() if tag != "iron" and any(k.lower() in t for k in kws)]
    if any(k in t for k in TAG_KEYWORDS["iron"]) or re.search(r"(^|[,/+·])철($|[,/+·(])", t):
        found.append("iron")
    return uniq(found)


tag_foods = _foods


# ---------------- e약은요 OpenAPI ----------------
class DrugApiError(Exception):
    pass


def clean_text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(s or "")))).strip()


SECRET_PATHS = [os.path.expanduser("~/.streamlit/secrets.toml"), os.path.join(os.getcwd(), ".streamlit", "secrets.toml"),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), ".streamlit", "secrets.toml")]


def _st_secret(name):
    """secrets.toml이 있을 때만 st.secrets를 읽는다(없을 때 접근하면 일부 버전이 화면에 오류 상자를 띄움)."""
    return st.secrets.get(name) if any(os.path.exists(p) for p in SECRET_PATHS) else None


def secret_or_env(names):
    """서버 키: 환경변수 → .env → secrets.toml. (사용자 입력 키는 resolve_key로 따로 처리)"""
    return config.server_key(names, _st_secret)


def resolve_key(names, byok=""):
    """(키, 출처) — 사용자 키(BYOK) > 서버 키 > 없음. 출처는 config.USER / SERVER / NONE."""
    return config.resolve_key(names, byok, _st_secret)


def drug_api_key():
    key, _ = resolve_key(DRUG_KEY_NAMES, ss.settings.get("api_key_mfds", ""))
    return unquote(key) if "%" in key else key  # 인코딩 키도 디코딩 키로 통일


@st.cache_data(ttl=3600, show_spinner=False)
def _easy_drug_request(key, item_name, entp_name, item_seq, rows):
    params = {"serviceKey": key, "pageNo": 1, "numOfRows": rows, "type": "json",
              "itemName": item_name or None, "entpName": entp_name or None, "itemSeq": item_seq or None}
    try:
        r = requests.get(EASY_DRUG_URL, params={k: v for k, v in params.items() if v}, timeout=12)
    except requests.exceptions.RequestException:
        raise DrugApiError("e약은요 서버에 연결하지 못했어요.")
    text = (r.text or "").strip()
    if not text.startswith("{"):
        m = re.search(r"<(?:returnAuthMsg|resultMsg|errMsg)>(.*?)</", text)
        raise DrugApiError(f"e약은요 응답 오류: {m.group(1) if m else f'HTTP {r.status_code}'}")
    data = r.json()
    header, body = data.get("header") or {}, data.get("body") or {}
    if str(header.get("resultCode", "00")) not in ("00", "0"):
        raise DrugApiError(f"e약은요 오류: {header.get('resultMsg', '알 수 없음')}")
    items = body.get("items") or []
    items = items.get("item", []) if isinstance(items, dict) else items
    items = [items] if isinstance(items, dict) else items
    out = [{k: (str(it.get(k) or "").strip() if k == "itemImage" else clean_text(it.get(k))) for k in API_FIELDS} for it in items]
    return {"total": int(body.get("totalCount") or len(out)), "items": out}


def easy_drug_search(item_name="", entp_name="", item_seq="", rows=10):
    key = drug_api_key()
    if not key:
        raise DrugApiError("e약은요 인증키(ServiceKey)가 설정되지 않았어요.")
    return _easy_drug_request(key, item_name.strip(), entp_name.strip(), str(item_seq).strip(), int(rows))


# ---------------- drugs_cache.json (쓰기 불가 시 세션 메모리 폴백) ----------------
def _mtime():
    try:
        return os.path.getmtime(CACHE_PATH)
    except OSError:
        return 0.0


@st.cache_data(show_spinner=False)
def _read_cache(mtime):
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data.get("items"), dict) else {"items": {}}
    except (OSError, ValueError, AttributeError):
        return {"items": {}}


def cache_items():
    items = dict(_read_cache(_mtime())["items"])
    items.update(ss.get("cache_overlay", {}))
    return items


def save_cache_items(new):
    items = cache_items()
    items.update(new)
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"updated": datetime.now(KST).isoformat(timespec="seconds"), "items": items}, f, ensure_ascii=False, indent=1)
        return True
    except OSError:
        ss.setdefault("cache_overlay", {}).update(new)
        return False


def clear_cache():
    ss["cache_overlay"] = {}
    try:
        os.remove(CACHE_PATH)
    except OSError:
        pass
    _read_cache.clear()


def _scan_avoid(avoid, text):
    for kw, label in FOOD_SCAN_WORDS:
        if kw in text and label not in avoid:
            avoid.append(label)
    return avoid


def merge_api(base, api):
    """내장 항목에 e약은요 문구·업체·낱알이미지를 덮어쓴다."""
    e = copy.deepcopy(base)
    for key, field, _ in DETAIL_FIELDS:
        e[key] = api.get(field) or e[key]
    e.update(company=api.get("entpName") or e["company"], image=api.get("itemImage", ""), item_seq=api.get("itemSeq", ""),
             source="내장+e약은요")
    _scan_avoid(e["avoid_foods"], f"{e['intrc']} {e['caution']}")
    return e


def entry_from_api(api):
    """e약은요 단독 항목 → 앱 항목. e약은요에는 성분 필드가 없어 명칭·효능에서 추정한다."""
    name, efcy = api.get("itemName") or "이름 없는 의약품", api.get("efcyQesitm", "")
    probe = f"{name} {efcy}".replace(" ", "")
    ings = uniq(k for kws in TAG_KEYWORDS.values() for k in kws if len(k) >= 3 and k in probe)
    tags = auto_tags(", ".join(ings))
    cat = next((c for c, kws in CAT_GUESS if any(k in f"{name} {efcy}" for k in kws)), "기타 의약품")
    good, avoid = tag_foods(tags)
    e = {key: api.get(field, "") for key, field, _ in DETAIL_FIELDS}
    e.update(name=name, company=api.get("entpName", ""), category=cat, tags=tags, good_foods=good,
             ingredients=", ".join(ings) + " (추정)" if ings else "성분 정보 미제공 - 허가정보 확인 필요",
             avoid_foods=_scan_avoid(avoid, f"{e['intrc']} {e['caution']}"), deposit=e["deposit"] or DEFAULT_DEPOSIT,
             default_times=CAT_TIMES.get(cat, ["08:00"]), price=CAT_PRICE.get(cat, (3000, 9000)),
             drowsy="졸음" in f"{e['atpn_warn']} {e['caution']} {e['side_effects']}" or bool({"antihistamine", "sedative"} & set(tags)),
             caffeine="카페인" in ", ".join(ings), image=api.get("itemImage", ""), item_seq=api.get("itemSeq", ""), source="e약은요")
    return e


_CAT_MEMO = {}


def catalog():
    """내장 81종 + e약은요 캐시 병합 목록(요청마다 재계산하지 않도록 캐시 상태로 메모)."""
    items = cache_items()
    sig = (_mtime(), json.dumps(sorted(items), ensure_ascii=False))
    if sig not in _CAT_MEMO:
        linked = {v["link"]: v["api"] for v in items.values() if v.get("link") and v.get("api")}
        cat = [merge_api(b, linked[b["name"]]) if b["name"] in linked else b for b in BUILTIN_DB]
        names = {c["name"] for c in cat}
        for v in items.values():
            if not v.get("link") and v.get("api") and not v.get("auto") and v["api"].get("itemName") not in names:
                cat.append(entry_from_api(v["api"]))
                names.add(cat[-1]["name"])
        _CAT_MEMO.clear()
        _CAT_MEMO[sig] = (cat, {d["name"]: d for d in cat})
    return _CAT_MEMO[sig]


def get_entry(name):
    d = catalog()[1].get(name)
    return copy.deepcopy(d) if d else None


def sync_builtin(names, progress=None):
    """내장 약품을 e약은요에서 제품명이 일치할 때만 연결한다."""
    ok, fail, saved = 0, [], {}
    for i, n in enumerate(names):
        q = BUILTIN_BY_NAME[n]["api_query"]
        try:
            hit = next((it for it in easy_drug_search(item_name=q, rows=5)["items"]
                        if q.replace(" ", "") in it["itemName"].replace(" ", "")), None)
            if hit:
                saved[f"builtin::{n}"] = {"link": n, "api": hit}
                ok += 1
            else:
                fail.append(n)
        except DrugApiError as e:
            fail.append(f"{n}({e})")
            break
        if progress:
            progress((i + 1) / len(names), n)
    if saved:
        save_cache_items(saved)
    return ok, fail


# ---------------- 복약 기록 ----------------
def make_med(entry, times, total, memo, mid):
    times = sorted(uniq(DL.norm_slot(t) for t in times)) or ["08:00"]
    med = {k: copy.deepcopy(v) for k, v in entry.items() if k not in ("default_times", "api_query")}
    med.update(id=mid, times=times, done=[False] * len(times), tver=0, total=int(total), taken=0, memo=memo,
               price=tuple(entry.get("price") or (3000, 8000)), category=entry.get("category") or "기타 의약품")
    return med


def add_med(entry, times, total=30, memo=""):
    mid = max([m["id"] for m in ss.meds], default=0) + 1
    ss.meds.append(make_med(entry, times, total, memo, mid))


def find_med(mid):
    return next((m for m in ss.meds if m["id"] == mid), None)


def remaining(m):
    return max(0, m["total"] - m["taken"])


def today_stats():
    return sum(sum(m["done"]) for m in ss.meds), sum(len(m["times"]) for m in ss.meds)


def day_now():
    return ss.get("day_key") or day_key_of(app_now())


def sync_done_from_log(m=None):
    """m["done"]은 저장 원본이 아니라 dose_log(날짜+슬롯)에서 파생한 표시용 사본이다."""
    for x in ([m] if m else ss.meds):
        x["done"] = [DL.is_taken(ss.dose_log, day_now(), x["id"], t) for t in x["times"]]


def slot_taken_time(mid, slot):
    """복용 기록 시각 'HH:MM' (없으면 '')."""
    iso = DL.taken_at(ss.dose_log, day_now(), mid, slot)
    return iso[11:16] if iso else ""


def set_slot(mid, slot, value, quiet=False):
    """슬롯(slot_id) 하나만 복용 완료/취소. 다른 슬롯은 건드리지 않고, 이미 같은 상태면 아무 일도 하지 않는다(멱등)."""
    m = find_med(mid)
    try:
        slot = DL.norm_slot(slot)
    except ValueError:
        return False
    if not m or slot not in m["times"]:
        return False
    day = day_now()
    changed = (DL.mark(ss.dose_log, day, mid, slot, DL.now_iso(app_now())) if value
               else DL.cancel(ss.dose_log, day, mid, slot))
    m["done"][m["times"].index(slot)] = DL.is_taken(ss.dose_log, day, mid, slot)
    if not changed:
        return False
    step = 1 if value else -1
    m["taken"] = min(m["total"], max(0, m["taken"] + step))
    ss.points = max(0, ss.points + 10 * step)
    if value and not quiet:
        st.toast(f"{m['name']} {slot} 복용 완료 +10P", icon="✅")
    return True


def set_done(mid, idx, value, quiet=False):
    """(호환용) 인덱스로 부르던 기존 코드 → 슬롯 id로 바꿔 set_slot에 위임."""
    m = find_med(mid)
    if m and 0 <= idx < len(m["times"]):
        set_slot(mid, m["times"][idx], value, quiet)


def request_slot_click(mid, slot):
    """슬롯 버튼 on_click. 누른 슬롯의 상태만 보고 '바로 체크 / 미리 체크 확인 / 취소 확인'을 정한다."""
    m = find_med(mid)
    if not m or slot not in m["times"]:
        return
    kind = DL.decide_click(DL.is_taken(ss.dose_log, day_now(), mid, slot), slot, now_min())
    if kind == "take":
        ss.slot_confirm = None
        set_slot(mid, slot, True)
    else:  # 확인 단계: 아직 아무 것도 바꾸지 않는다
        ss.slot_confirm = {"mid": mid, "slot": slot, "kind": kind, "day": day_now()}


def resolve_slot_confirm(accept):
    """확인 박스의 '네/아니요'. 확인 시점에 상태가 이미 바뀌었거나 날짜가 넘어갔다면 아무것도 하지 않는다."""
    c, ss.slot_confirm = ss.get("slot_confirm"), None
    if not c or not accept or c["day"] != day_now():
        return
    taken = DL.is_taken(ss.dose_log, day_now(), c["mid"], c["slot"])
    if c["kind"] == "ask_cancel" and taken:
        set_slot(c["mid"], c["slot"], False)
    elif c["kind"] == "ask_early" and not taken:
        set_slot(c["mid"], c["slot"], True)


def parse_times(text):
    """'07:15, 오후 9시, 2130, 7시30분' 같은 직접 입력을 HH:MM 목록으로 바꾼다. (정상 목록, 해석 못 한 조각) 반환."""
    times, bad, pm = [], [], None
    for tok in re.split(r"[,\s/·]+", (text or "").strip()):
        if tok in ("오전", "오후"):
            pm = tok == "오후"
            continue
        half = pm
        if tok[:2] in ("오전", "오후"):
            half, tok = tok[:2] == "오후", tok[2:]
        m = re.fullmatch(r"(\d{1,2})(?::|시|\.)?\s*(\d{2})?분?", tok)
        if not tok:
            continue
        if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
            bad.append(tok)
            continue
        h = int(m.group(1))
        h = h + 12 if half and h < 12 else (0 if half is False and h == 12 else h)
        times.append(f"{h:02d}:{int(m.group(2) or 0):02d}")
        pm = None
    return sorted(uniq(times)), bad


def set_times(mid, times):
    """복용 시각 전체를 교체한다. 그대로 남은 시각의 오늘 복용 기록은 유지."""
    m = find_med(mid)
    if m and times:
        m["times"] = sorted(uniq(DL.norm_slot(t) for t in times))
        sync_done_from_log(m)  # 그대로 남은 시각의 오늘 기록은 로그에서 복원, 새 시각은 미복용
        m["tver"] += 1
        ss.toasted, ss.slot_confirm = [], None


# ---------------- 상태 원칙 ----------------
# 1) 앱 로직이 쓰는 값은 모두 일반 상태(ss.page, ss.settings[...] 등)에만 저장한다.
# 2) 위젯 key에는 코드에서 절대 값을 대입하지 않는다(읽기만 함).
# 3) 코드가 위젯 표시값을 바꿔야 할 때는 key에 버전 번호를 붙여 '새 위젯'을 만들고, 초기값은 일반 상태에서 넘긴다.
def go_to(page):
    ss.page = page
    ss.nav_ver += 1


def on_nav(key):
    if ss.get(key):  # 선택된 탭을 다시 눌러 해제(None)한 경우는 현재 화면 유지
        ss.page = ss[key]
    ss.nav_ver += 1


def ask_ai(q):
    ss.pending_q = q
    go_to("상담")


def pick_pharm(name):
    ss.pharm_med = name
    ss.pharm_ver += 1
    go_to("약국")


# ---------------- 세션 상태 ----------------
def real_now():
    return datetime.now(KST).replace(tzinfo=None)


THEME_ORIGINAL, THEME_PINK = "green", "pink"  # 화면 테마 (세션 설정값, 약품·복용 기록과 무관)

DEFAULT_SETTINGS = {
    "theme": THEME_ORIGINAL, "demo": False, "speed": "1배", "expire": "10분 후", "restore": True, "reset_hour": 0, "direct": dtime(7, 50), "notif": True, "live": True,
    "provider": "Gemini (무료 티어)", "consent": False, "model_gemini": "gemini-flash-lite-latest", "model_openai": "gpt-4o-mini",
    "custom_gemini": "", "custom_openai": "", "api_key_gemini": "", "api_key_openai": "", "api_key_mfds": "",
}


def init_state():
    if "meds" not in ss:
        ss.meds = []
        for name, times, total, taken in [("타이레놀정500mg", ["08:00", "20:00"], 20, 3), ("지르텍정10mg", ["20:00"], 10, 6),
                                           ("훼마틴에이연질캡슐", ["08:00"], 30, 8)]:
            add_med(get_entry(name), times, total, "샘플")
            ss.meds[-1]["taken"] = taken
    defaults = {
        "points": 120, "page": "홈", "nav_ver": 0, "ui_ver": 0, "bind_ver": 0, "pharm_ver": 0, "scan_ver": 0, "scan_name": None, "pharm_med": "타이레놀정500mg", "pending_q": None, "visit_plan": None,
        "allergies": [{"id": 1, "name": "페니실린계 항생제", "kind": "약물", "reaction": "두드러기", "severity": "보통", "memo": "샘플"}],
        "alg_next_id": 2, "alg_ver": 0, "form_ver": 0, "hospital": {"name": "늘봄가정의학과", "phone": "02-555-1234", "memo": "내과"},
        "chat_history": [{"role": "assistant", "content": "안녕하세요! \"귤 먹어도 돼?\"처럼 물어보시면 **등록 약의 성분·e약은요 정보·알레르기**를 근거로 "
                          "먹어도 되는지, 시간 간격이 필요한지 정리해 드려요. 시연용 참고 정보이며 진단·처방을 대신하지 않아요."}],
        "sim_on": False, "sim_base": real_now(), "sim_anchor": time.time(), "sim_speed": 1, "sim_started": 0.0,
        "sim_snapshot": None, "toasted": [], "day_key": None,
        "llm_cooldown_until": 0.0, "llm_calls": 0, "llm_shared_calls": 0, "target_key": "",
        "dose_log": {}, "slot_confirm": None, "api_miss": set(),
    }
    for k, v in defaults.items():
        if k not in ss:
            ss[k] = v
    if "settings" not in ss:
        ss.settings = dict(DEFAULT_SETTINGS)


# ---------------- 시간 시뮬레이션 · 자동 초기화 ----------------
def app_now():
    if ss.get("sim_on"):
        return ss.sim_base + timedelta(seconds=(time.time() - ss.sim_anchor) * ss.sim_speed)
    return real_now()


def now_min():
    n = app_now()
    return n.hour * 60 + n.minute


def day_key_of(dt):
    return (dt - timedelta(hours=int(ss.settings["reset_hour"]))).date().isoformat()


def set_sim(dt):
    ss.sim_base, ss.sim_anchor, ss.toasted = dt.replace(second=0, microsecond=0), time.time(), []


def start_test(dt):
    if not ss.sim_on:
        ss.sim_snapshot = ({"meds": {m["id"]: (list(m["done"]), m["taken"]) for m in ss.meds}, "points": ss.points,
                            "day_key": ss.day_key, "dose_log": copy.deepcopy(ss.dose_log)} if ss.settings["restore"] else None)
        ss.sim_on, ss.sim_started = True, time.time()
    set_sim(dt)


def stop_test(auto=False):
    if not ss.sim_on:
        return
    snap = ss.sim_snapshot if ss.settings["restore"] else None
    if snap:
        for m in ss.meds:
            if m["id"] in snap["meds"]:
                done, taken = snap["meds"][m["id"]]
                m["done"], m["taken"] = (done + [False] * len(m["times"]))[:len(m["times"])], taken
        ss.points, ss.day_key, ss.dose_log = snap["points"], snap["day_key"], snap["dose_log"]
        sync_done_from_log()
    ss.sim_on, ss.sim_snapshot, ss.toasted, ss.slot_confirm = False, None, [], None
    ss.flash = ("테스트 시간이 끝나 실시간으로 자동 복귀했어요." if auto else "실시간으로 복귀했어요.") + \
               (" 테스트 중 기록(복용 체크·포인트·잔여량)은 원래대로 되돌렸어요." if snap else "")


def expire_left():
    mins = EXPIRE_OPTS.get(ss.settings["expire"], 0)
    return mins * 60 - (time.time() - ss.sim_started) if ss.sim_on and mins else None


def check_sim_expire():
    left = expire_left()
    if left is not None and left <= 0:
        stop_test(auto=True)


def ensure_daily_reset():
    key = day_key_of(app_now())
    if ss.day_key and ss.day_key != key:
        ss.day_key = key
        sync_done_from_log()  # 새 날짜 키 기준으로 다시 계산 → 새 날은 모두 미복용(이전 날 기록은 보존)
        ss.toasted, ss.slot_confirm = [], None
        ss.flash = f"새 하루({key})가 시작돼 복용 체크와 알림을 자동으로 초기화했어요."
    ss.day_key = key


def all_slots():
    return sorted(({"mid": m["id"], "idx": i, "name": m["name"], "time": t, "done": m["done"][i], "mins": hm(t)}
                   for m in ss.meds for i, t in enumerate(m["times"])), key=lambda s: (s["mins"], s["name"]))


def next_slot():
    slots, now = all_slots(), now_min()
    pending = [s for s in slots if not s["done"]]
    return next((s for s in pending if s["mins"] >= now), pending[-1] if pending else (slots[0] if slots else None))


def fmt_gap(mins):
    m = abs(mins)
    txt = f"{m // 60}시간 {m % 60}분" if m >= 60 else f"{m}분"
    return "지금" if mins == 0 else f"{txt.replace(' 0분', '')} {'후' if mins > 0 else '전'}"


def time_action(action):
    """시간 테스트 패널의 칩 동작. 점프 계열은 기준 복용 체크를 자동 해제해 같은 알림을 다시 볼 수 있게 한다."""
    now = app_now()
    go = set_sim if ss.sim_on else start_test
    offsets = {"10분 전": -10, "5분 전": -5, "정각": 0, "3분 지남": 3}
    nudges = {"−5분": -5, "−1분": -1, "+1분": 1, "+5분": 5}
    if action in offsets:
        key = ss.get(ss.target_key, "") if ss.target_key else ""  # 위젯 값은 읽기만
        s = next((x for x in all_slots() if f"{x['mid']}|{x['idx']}" == key), None) or next_slot()
        if s:
            go(datetime.combine(now.date(), dtime(*divmod(s["mins"], 60))) + timedelta(minutes=offsets[action]))
            set_done(s["mid"], s["idx"], False)
    elif action in nudges:
        go(now + timedelta(minutes=nudges[action]))
    elif action == "다음날 07:50":
        go(datetime.combine(now.date() + timedelta(days=1), dtime(7, 50)))
    elif action == "직접 지정":
        go(datetime.combine(now.date(), ss.settings["direct"] or dtime(7, 50)))
    elif action == "실시간 복귀":
        stop_test()
    elif action == "오늘 체크 초기화":
        for m in ss.meds:
            for i in range(len(m["done"])):
                set_done(m["id"], i, False)
        ss.toasted = []
    elif action == "알림 다시":
        ss.toasted = []


def apply_speed():
    cur = app_now()
    ss.sim_speed = SPEEDS.get(ss.settings["speed"], 1)
    if ss.sim_on:
        ss.sim_base, ss.sim_anchor = cur, time.time()


def apply_reset_hour():
    ss.day_key = day_key_of(app_now())


# ---------------- 복약 알림 ----------------
def compute_alerts():
    now, out = now_min(), []
    for m in ss.meds:
        for i, t in enumerate(m["times"]):
            diff = hm(t) - now
            if not m["done"][i] and diff <= 10:
                level = "pre10" if diff > 5 else "pre5" if diff > 0 else "over"
                out.append({"mid": m["id"], "idx": i, "med": m["name"], "time": t, "diff": diff, "level": level,
                            "key": f"{ss.day_key}-{m['id']}-{i}-{t}-{level}"})
    return sorted(out, key=lambda a: a["diff"])


def alert_text(a):
    if a["level"] != "over":
        return f"{'10분' if a['level'] == 'pre10' else '5분'} 전", f"{a['med']} {a['time']} ({a['diff']}분 남음)"
    late = -a["diff"]
    return ("지금 복용", f"{a['med']} {a['time']}") if late == 0 else ("미복용", f"{a['med']} {a['time']} · {late}분 지남")
