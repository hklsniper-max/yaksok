"""재사용 UI 컴포넌트 (v5.1 가독성 개편)
- 디자인 토큰: 소프트 틸(#1B8A7A) 포인트 · 오프화이트(#F8FAFC) 배경 · 짙은 슬레이트 본문
- 상단바(브랜드 + 시연 모드 토글) · 7개 메뉴 내비 · 알림 시간 테스트 패널(시연 모드에서만 펼침)
- 카드·배지·섹션 제목, 다음 복용 카드, 퀵 액션, 시간대별 복약 타임라인, 음식 판정 카드
상태 원칙은 v4.2와 같다: 위젯 key에는 값을 대입하지 않고, 바꿔야 하면 key에 버전 번호를 붙여 새 위젯을 만든다."""
import html
import json
import re

import streamlit as st
import streamlit.components.v1 as components

import dose_log as DL
from data import DETAIL_FIELDS, TAG_LABELS, TIME_PRESETS
from engine import allergy_conflicts, filter_foods, is_severe
from utils import THEME_ORIGINAL, THEME_PINK, short  # noqa: E402
from utils import (EXPIRE_OPTS, SPEEDS, all_slots, alert_text, app_now, apply_reset_hour, apply_speed, day_now, expire_left, fmt_gap,
                   go_to, next_slot, now_min, on_nav, parse_times, price_txt, real_now, remaining, request_slot_click,
                   resolve_slot_confirm, set_slot, slot_taken_time, ss, start_test, stop_test, time_action)

esc = html.escape
PAGES = {"홈": "home", "복약": "medication", "상담": "forum", "알레르기": "health_and_safety", "촬영": "photo_camera",
         "약국": "local_pharmacy", "내 정보": "person"}

# =========================================================
# 디자인 토큰 + CSS
#   레이아웃은 Streamlit 기본 흐름 + flex gap만 사용 (absolute·음수 margin·고정 height 없음)
#   카드 컨테이너는 key를 'card'로 시작하게 만들면 [class*="st-key-card"] 규칙으로 스타일이 붙는다.
# =========================================================
CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.css');
:root {
  --accent:#1B8A7A; --accent-dark:#136B5F; --accent-soft:#E7F5F2; --accent-text:#0F5C52; --accent-line:#A9D9CF;
  --bg:#F8FAFC; --card:#FFFFFF; --ink:#0F172A; --body:#334155; --sub:#64748B; --line:#E2E8F0; --head:#F1F5F9; --input-bg:#FFFFFF;
  --danger:#DC2626; --danger-soft:#FEF2F2; --danger-line:#FECACA; --danger-ink:#991B1B;
  --warn:#D97706;   --warn-soft:#FFFBEB;   --warn-line:#FDE68A;   --warn-ink:#92400E;
  --ok-soft:#ECFDF5; --ok-line:#A7F3D0; --ok-ink:#065F46;
  --info-soft:#EFF6FF; --info-ink:#1E40AF;
  --radius:18px; --shadow:0 1px 2px rgba(15,23,42,.04), 0 6px 20px rgba(15,23,42,.05);
}
.stApp {background:var(--bg);}
.stApp, .stApp button, .stApp input, .stApp textarea {font-family:'Pretendard',-apple-system,'Segoe UI',sans-serif;}
.block-container, [data-testid="stMainBlockContainer"] {max-width:1120px; padding-top:4.2rem !important; padding-bottom:3rem;}
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none;}

/* ── 타이포 계층: 화면 제목 > 섹션 제목 > 카드 제목 > 본문 > 보조 ── */
.title {font-size:1.75rem; font-weight:800; color:var(--ink); line-height:1.3; letter-spacing:-.01em;}
.sub {font-size:.95rem; color:var(--sub); line-height:1.55; margin-top:2px;}
.sec {display:flex; align-items:baseline; gap:10px; margin:1.6rem 0 .55rem;}
.sec b {font-size:1.18rem; font-weight:800; color:var(--ink);}
.sec span {font-size:.85rem; color:var(--sub);}
.card-title {font-size:1.06rem; font-weight:800; color:var(--ink); margin-bottom:4px;}
.eyebrow {font-size:.78rem; font-weight:700; color:var(--accent); letter-spacing:.02em;}
.big {font-size:2.1rem; font-weight:800; color:var(--ink); line-height:1.15;}
.stApp h3 {font-size:1.18rem !important; font-weight:800 !important; color:var(--ink) !important; margin:1.4rem 0 .4rem;}
.stApp .stMarkdown p, .stApp .stMarkdown li {font-size:.96rem; line-height:1.65; color:var(--body);}
[data-testid="stCaptionContainer"], .muted {font-size:.83rem !important; color:var(--sub) !important;}
.muted {line-height:1.5;}

/* ── 카드 ── */
.card {background:var(--card); border:1px solid var(--line); border-radius:var(--radius); padding:18px 20px; box-shadow:var(--shadow);
       line-height:1.6; color:var(--body); font-size:.95rem; margin-bottom:10px;}
.card.danger {background:var(--danger-soft); border-color:var(--danger-line); border-left:6px solid var(--danger); color:var(--danger-ink);}
.card.warn {background:var(--warn-soft); border-color:var(--warn-line); border-left:6px solid var(--warn); color:var(--warn-ink);}
.card.ok {background:var(--ok-soft); border-color:var(--ok-line); border-left:6px solid var(--accent); color:var(--ok-ink);}
.card.info {background:var(--info-soft); border-color:#BFDBFE; color:var(--info-ink);}
.card.flat {box-shadow:none;}
.card .card-title {color:inherit;}
[class*="st-key-card"] {background:var(--card) !important; border:1px solid var(--line) !important; border-radius:var(--radius) !important;
  box-shadow:var(--shadow); padding:18px 20px !important;}
[class*="st-key-cardhero"] {background:linear-gradient(135deg,#FFFFFF 0%,#F0FAF7 100%) !important; border-color:var(--accent-line) !important;}
[data-testid="stVerticalBlockBorderWrapper"] {border-radius:var(--radius) !important; border-color:var(--line) !important; background:var(--card);}

/* 이전 버전 호환 상자(box) */
.box {border-radius:14px; padding:12px 16px; line-height:1.6; font-size:.93rem; border:1px solid var(--line); background:#fff; color:var(--body);}
.box.warn {background:var(--warn-soft); border-color:var(--warn-line); color:var(--warn-ink);}
.box.ok {background:var(--ok-soft); border-color:var(--ok-line); color:var(--ok-ink);}
.box.danger {background:var(--danger-soft); border-color:var(--danger-line); color:var(--danger-ink);}
.box.tip {background:var(--accent-soft); border:none; color:var(--accent-text);}
.box.v3, .card.v3 {border-left:6px solid var(--danger);} .box.v2, .card.v2 {border-left:6px solid var(--warn);}
.box.v1, .box.v0, .card.v1, .card.v0 {border-left:6px solid var(--accent);}

/* ── 배지·칩 ── */
.row {display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px;}
.chips {display:flex; flex-wrap:wrap; gap:6px; margin-top:6px;}
.chip, .badge {display:inline-flex; align-items:center; gap:4px; white-space:nowrap; line-height:1.4; border-radius:999px;
  padding:3px 11px; font-size:.78rem; font-weight:700; background:var(--accent-soft); color:var(--accent-text);}
.chip.warn, .badge.todo {background:#FEF3C7; color:var(--warn-ink);}
.chip.red, .badge.late, .badge.danger {background:#FEE2E2; color:#B91C1C;}
.chip.blue, .badge.info {background:#DBEAFE; color:#1D4ED8;}
.chip.gray, .badge.plan {background:var(--head); color:#475569;}
.badge.done {background:var(--accent-soft); color:var(--accent-dark);}
.badge.solid {background:var(--accent); color:#fff;}
.thumb {width:48px; max-width:48px; border-radius:10px; border:1px solid var(--line);}

/* ── 상단바 · 내비 ── */
.brand {display:flex; align-items:center; gap:10px;}
.brand-mark {background:var(--accent); color:#fff; font-weight:800; font-size:1.05rem; padding:6px 14px; border-radius:16px 16px 16px 4px;}
.brand-sub {color:var(--sub); font-size:.88rem;}
.st-key-topnav button[data-variant="pills"] {padding:6px 16px !important; font-size:.95rem !important;}
.st-key-topnav {border-bottom:1px solid var(--line); padding-bottom:10px; margin-bottom:6px;}

/* ── 시간대 타임라인 ── */
.tl-head {display:flex; align-items:baseline; gap:10px;}
.tl-period {font-size:.85rem; font-weight:700; color:var(--accent); background:var(--accent-soft); padding:2px 10px; border-radius:999px;}
.tl-time {font-size:1.45rem; font-weight:800; color:var(--ink);}
.tl-name {font-size:1rem; font-weight:700; color:var(--ink);}
.left-low {color:var(--danger); font-weight:700;}

/* ── 단계(촬영) ── */
.step {display:flex; align-items:center; gap:10px; margin-bottom:6px;}
.step-no {width:30px; height:30px; border-radius:50%; background:var(--accent); color:#fff; font-weight:800; display:inline-flex;
          align-items:center; justify-content:center; font-size:.9rem; flex:none;}
.step-no.off {background:#CBD5E1;}
.step-t {font-size:1.02rem; font-weight:800; color:var(--ink);}
.step-s {font-size:.8rem; color:var(--sub);}

/* ── KPI ── */
.kpi {background:var(--head); border-radius:14px; padding:12px 14px;}
.kpi b {display:block; font-size:1.35rem; color:var(--ink); font-weight:800;}
.kpi span {font-size:.8rem; color:var(--sub);}

/* ── 조작 요소: 버튼·칩·입력칸 ── */
.stApp button[kind="primary"], .stApp [data-testid="stBaseButton-primary"] {background:var(--accent) !important; color:#fff !important;
  border:none !important; border-radius:12px !important; font-weight:700 !important;}
.stApp button[kind="primary"]:hover, .stApp [data-testid="stBaseButton-primary"]:hover {background:var(--accent-dark) !important;}
.stApp button[kind="secondary"], .stApp [data-testid="stBaseButton-secondary"] {background:#fff !important; color:var(--accent-text) !important;
  border:1.5px solid var(--accent-line) !important; border-radius:12px !important; font-weight:600 !important;}
[data-testid="stPills"] button, [data-testid="stSegmentedControl"] button,
button[data-variant="pills"], button[data-variant="segmented_control"] {background:#fff !important; color:var(--body) !important;
  border:1.5px solid var(--line) !important; border-radius:999px !important; font-weight:600 !important; font-size:.88rem !important;}
[data-testid="stPills"] button[aria-checked="true"], [data-testid="stSegmentedControl"] button[aria-checked="true"],
button[data-variant="pills"][aria-checked="true"], button[data-variant="segmented_control"][aria-checked="true"] {
  background:var(--accent) !important; border-color:var(--accent) !important; color:#fff !important;}
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {border:1.5px solid var(--line) !important;
  background:var(--input-bg) !important; border-radius:12px !important;}
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within, [data-baseweb="select"] > div:focus-within {border-color:var(--accent) !important;}
[data-testid="stExpander"] details {border:1px solid var(--line) !important; border-radius:14px !important; background:#fff;}
[data-testid="stExpander"] summary p {font-size:.98rem; font-weight:700; color:var(--ink);}
[data-testid="stProgress"] div[role="progressbar"] > div:first-child {background-color:#E2E8F0 !important; height:10px !important; border-radius:99px;}
[data-testid="stProgress"] div[role="progressbar"] > div:first-child > div {background:var(--accent) !important; border-radius:99px;}
[data-baseweb="tab-highlight"] {background-color:var(--accent) !important;}
[data-baseweb="tab"][aria-selected="true"] p {color:var(--accent-text) !important; font-weight:700;}

/* ── 모바일(640px 이하): 열은 Streamlit이 세로로 쌓는다. 여백·글자만 줄인다 ── */
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] {padding-left:.8rem !important; padding-right:.8rem !important; padding-top:3.6rem !important;}
  .title {font-size:1.35rem;} .big {font-size:1.7rem;} .tl-time {font-size:1.2rem;}
  [class*="st-key-card"] {padding:14px 14px !important;}
  .stApp button {min-height:42px;}
}
/* 이전 버전 '오늘 복용' 표 (today_table) — 홈에서는 더 이상 쓰지 않지만 호환을 위해 유지 */
.st-key-today_table [data-testid="stHorizontalBlock"] {align-items:center; padding:10px 12px; border-bottom:1px solid var(--line); gap:8px;}
.th {font-size:13px; font-weight:700; color:var(--sub);} .tcell {line-height:1.45; font-size:14px;}
</style>
"""

# 분홍 테마: 기본 CSS 위에 색 변수만 덮어쓴다(레이아웃 구조·키·상태는 건드리지 않음).
PINK_CSS = """
<style>
:root {--accent:#C93A6E; --accent-dark:#9E2B54; --accent-soft:#FCEEF3; --accent-text:#9E2B54; --accent-line:#F2C4D5;
       --bg:#FFF9FB; --line:#F0E4EA; --head:#FCEEF3; --input-bg:#FFF7FA; --ink:#34313A; --sub:#85818D;}
[class*="st-key-cardhero"] {background:linear-gradient(135deg,#FFFFFF 0%,#FFF1F6 100%) !important;}
</style>
"""


def current_theme():
    # inject_css는 init_state보다 먼저 불릴 수 있어 settings가 아직 없을 수 있다
    return (ss.get("settings") or {}).get("theme", THEME_ORIGINAL)


def theme_css(theme):
    return CSS + PINK_CSS if theme == THEME_PINK else CSS


def inject_css():
    st.markdown(theme_css(current_theme()), unsafe_allow_html=True)


def theme_picker(kp=""):
    """테마 전환. 값은 ss.settings['theme']에만 저장하고 CSS만 바꾼다."""
    bind(st.segmented_control, "화면 스타일", "theme", param="default", options=[THEME_ORIGINAL, THEME_PINK], kp=kp,
         format_func=lambda t: {"green": "기본(틸)", "pink": "분홍"}.get(t, t))


# =========================================================
# 기본 조각: 텍스트·칩·카드·섹션
# =========================================================
def rich(text):
    """엔진 문구(**굵게** 마크다운 포함)를 HTML 카드 안에서 쓸 수 있게 이스케이프 후 굵게만 살린다."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text or ""))


def chips(items):
    """items: [(텍스트, 종류)] → 줄바꿈 가능한 칩 묶음 HTML."""
    return '<div class="chips">' + "".join(f'<span class="chip {k}">{esc(t)}</span>' for t, k in items if t) + "</div>"


def badge(text, kind=""):
    return f'<span class="badge {kind}">{esc(text)}</span>'


def box(body_html, kind=""):
    st.markdown(f'<div class="box {kind}">{body_html}</div>', unsafe_allow_html=True)


def card(body_html, kind="", title=""):
    t = f'<div class="card-title">{esc(title)}</div>' if title else ""
    st.markdown(f'<div class="card {kind}">{t}{body_html}</div>', unsafe_allow_html=True)


def section(title, sub=""):
    st.markdown(f'<div class="sec"><b>{esc(title)}</b>{f"<span>{esc(sub)}</span>" if sub else ""}</div>', unsafe_allow_html=True)


def page_header(title, sub=""):
    st.markdown(f'<div class="title">{esc(title)}</div>' + (f'<div class="sub">{esc(sub)}</div>' if sub else ""), unsafe_allow_html=True)


def kpis(items):
    """items: [(값, 라벨)] → 같은 너비 KPI 타일 한 줄."""
    for col, (v, lab) in zip(st.columns(len(items)), items):
        col.markdown(f'<div class="kpi"><b>{esc(str(v))}</b><span>{esc(lab)}</span></div>', unsafe_allow_html=True)


def step_header(no, title, sub="", active=True):
    st.markdown(f'<div class="step"><span class="step-no {"" if active else "off"}">{no}</span>'
                f'<div><div class="step-t">{esc(title)}</div><div class="step-s">{esc(sub)}</div></div></div>', unsafe_allow_html=True)


def med_chips(m, tags=False):
    items = [(m.get("category"), "blue"), ("졸음" if m.get("drowsy") else "", "warn"), ("카페인" if m.get("caffeine") else "", "warn"),
             ("e약은요" if "e약은요" in (m.get("source") or "") else "", "gray")]
    items += [(TAG_LABELS.get(t, t), "") for t in m.get("tags", [])[:4]] if tags else []
    items += [("알레르기 확인", "red")] if allergy_conflicts([m]) else []
    return chips(items)


def med_title(m, extra=""):
    img = f'<img class="thumb" src="{esc(m["image"])}" alt="낱알 이미지">' if m.get("image") else ""
    return (f'<div class="row">{img}<div><b>{esc(m["name"])}</b> <span class="muted">{esc(extra)}</span>'
            f'{med_chips(m)}</div></div>')


def entry_details(e, label="성분·주의사항·음식 궁합", key=None):
    """key가 있으면(=이미 접힘 영역 안) 토글로 펼친다. expander 중첩을 피하기 위해서다."""
    if key and not st.toggle(label, key=key):
        return
    with st.container(border=True) if key else st.expander(label):
        st.markdown(f"**업체** {e.get('company') or '-'} · **성분** {e['ingredients']} · **예상 가격** {price_txt(e['price'])}")
        for key_, _, lab in DETAIL_FIELDS:
            if e.get(key_):
                st.markdown(f"**{lab}** · {e[key_]}")
        good, removed = filter_foods(e.get("good_foods") or [])
        st.markdown(f"**함께 먹으면 좋은 음식** {', '.join(good) or '-'}" + (f" (알레르기로 제외: {', '.join(removed)})" if removed else "") +
                    f"  \n**기피 음식** {', '.join(e.get('avoid_foods') or []) or '-'}")


DRUG_SECTIONS = [("효능", ("effect",)), ("복용법", ("usage",)), ("주의사항", ("atpn_warn", "caution")), ("보관법", ("deposit",))]


def drug_info_card(e, n=160):
    """촬영 2단계용 상세 카드: 효능·복용법·주의사항·보관법·음식 궁합을 고정 순서로 보여 준다."""
    rows = []
    for lab, keys in DRUG_SECTIONS:
        txt = " ".join(e.get(k) or "" for k in keys).strip()
        rows.append(f"<div style='margin-top:8px'><b>{lab}</b><div class='muted' style='font-size:.9rem !important'>"
                    f"{esc(short(txt, n)) or '-'}</div></div>")
    good, _ = filter_foods(e.get("good_foods") or [])
    rows.append("<div style='margin-top:8px'><b>음식 궁합</b>" + chips([(f, "") for f in good[:5]] + [(f, "warn") for f in (e.get("avoid_foods") or [])[:5]]
                                                                  or [("정보 없음", "gray")]) + "</div>")
    st.markdown(f"<div class='card flat'>{med_title(e, e.get('company') or '')}<div class='muted'>성분 · {esc(e['ingredients'])}</div>"
                + "".join(rows) + "</div>", unsafe_allow_html=True)


def time_picker(kp, current):
    """복용 시각 입력: '고르기'(자주 쓰는 시각) 또는 '직접 적기'(07:15, 오후 9시 등). 정렬된 HH:MM 목록 반환."""
    mode = st.segmented_control("복용 시각 입력 방식", ["고르기", "직접 적기"], key=f"{kp}_mode", default="고르기") or "고르기"
    if mode == "직접 적기":
        txt = st.text_input("복용 시각 (쉼표로 구분)", ", ".join(current), key=f"{kp}_txt",
                            placeholder="예: 07:15, 13:30, 오후 9시, 2130")
        times, bad = parse_times(txt)
        if bad:
            st.warning(f"알아보지 못한 값: {', '.join(bad)} — 07:15, 2130, 오후 9시처럼 적어 주세요.")
        st.caption("인식된 시각: " + (" · ".join(times) if times else "없음"))
        return times
    opts = sorted(set(TIME_PRESETS) | set(current))
    return sorted(st.multiselect("복용 시각 고르기", opts, default=list(current), key=f"{kp}_sel"))


# ---------------- 설정 위젯 바인딩 ----------------
def _sync_setting(name, key, after):
    value = ss.get(key)  # 위젯 값은 읽기만 한다
    if value is None:  # 선택 해제 → 위젯을 새로 만들어 저장된 값을 다시 표시
        ss.bind_ver += 1
        return
    ss.settings[name] = value
    if after:
        after()


def bind(widget, label, name, param="value", options=None, after=None, kp="", **kw):
    """설정 위젯: 값은 ss.settings[name]에 보관하고 위젯 key에는 절대 대입하지 않는다.
    param: 초기값을 넘길 인자 이름(value / index / default). kp: 같은 설정을 두 화면에 그릴 때 key 충돌을 막는 접두어."""
    key = f"wg_set_{kp}{name}_{ss.bind_ver}"
    cur = ss.settings[name]
    kw[param] = options.index(cur) if param == "index" else cur
    pos = (label, options) if options is not None else (label,)
    return widget(*pos, key=key, on_change=_sync_setting, args=(name, key, after), **kw)


# =========================================================
# 상단바 · 내비게이션 · 알림 시간 테스트(시연 모드)
# =========================================================
def brand():
    st.markdown('<div class="brand"><span class="brand-mark">약속!</span><span class="brand-sub">나만의 주치의 AI 에이전트</span></div>',
                unsafe_allow_html=True)


def topbar():
    """브랜드(좌) + 시연 모드 토글(우). 기술 설정은 '내 정보 › 개발자 · API 설정'으로 옮겼다."""
    c1, c2 = st.columns([4, 1.3], vertical_alignment="center")
    with c1:
        brand()
    with c2:
        bind(st.toggle, "시연 모드", "demo", kp="top_", help="발표·검증용 '알림 시간 테스트' 도구를 열고 닫아요.")


def nav():
    key = f"wg_nav_{ss.nav_ver}"  # 코드가 화면을 바꾸면 버전이 올라가 새 위젯으로 그려짐
    with st.container(key="topnav"):
        st.pills("메뉴", list(PAGES), key=key, default=ss.page, on_change=on_nav, args=(key,), label_visibility="collapsed",
                 format_func=lambda p: f":material/{PAGES[p]}: {p}")


def _chip_action(key):
    action = ss.get(key)
    ss.ui_ver += 1  # 칩 선택 표시는 새 위젯으로 초기화(위젯 key에는 대입하지 않음)
    if action:
        time_action(action)


def _sim_toggle(key):
    start_test(real_now()) if ss.get(key) else stop_test()
    ss.ui_ver += 1


def time_panel():
    """시연 모드일 때만 '알림 시간 테스트' 패널을 펼친다. 테스트 시각이 켜진 채 시연 모드를 끄면 한 줄 안내만 남긴다."""
    now = app_now()
    demo = ss.settings.get("demo")
    if ss.sim_on:
        left = expire_left()
        msg = f"🧪 테스트 시각 {now:%m/%d %H:%M}" + (f" · {int(left // 60)}분 {int(left % 60):02d}초 뒤 실시간 자동 복귀" if left else "")
        if not demo:
            msg += " · 끄려면 상단 '시연 모드'를 켜고 '실시간 복귀'를 누르세요."
        st.caption(msg)
    if not demo:
        return
    with st.expander("알림 시간 테스트 · 시연 모드", icon=":material/science:", expanded=True):
        tkey = f"wg_simtog_{int(ss.sim_on)}_{ss.ui_ver}"
        st.toggle("테스트 시각 사용", value=ss.sim_on, key=tkey, on_change=_sim_toggle, args=(tkey,))
        t_move, t_set = st.tabs(["시각 이동", "자동 초기화·설정"])
        with t_move:
            slots = all_slots()
            if slots:
                opts = [f"{s['mid']}|{s['idx']}" for s in slots]
                labels = {f"{s['mid']}|{s['idx']}": f"{s['time']} {s['name']}{' (완료)' if s['done'] else ''}" for s in slots}
                n = next_slot()
                key = f"wg_target_{abs(hash(tuple(opts)))}"
                ss.target_key = key  # 일반 상태에 '어느 위젯을 읽을지'만 기록
                st.selectbox("기준 복용 일정", opts, index=opts.index(f"{n['mid']}|{n['idx']}"), format_func=labels.get, key=key,
                             help=f"현재 {now:%H:%M} · 다음 복용 {n['name']} {n['time']} ({fmt_gap(n['mins'] - now_min())})")
            jkey = f"wg_jump_{ss.ui_ver}"
            st.pills("누르면 바로 그 시각으로 이동해요", ["10분 전", "5분 전", "정각", "3분 지남", "−5분", "−1분", "+1분", "+5분"],
                     key=jkey, on_change=_chip_action, args=(jkey,))
            bind(st.segmented_control, "시계 속도", "speed", "default", options=list(SPEEDS), after=apply_speed)
            c1, c2 = st.columns(2, vertical_alignment="bottom")
            bind(c1.time_input, "특정 시각으로 이동", "direct", step=60)
            c2.button("이 시각으로 이동", on_click=time_action, args=("직접 지정",), use_container_width=True)
        with t_set:
            akey = f"wg_act_{ss.ui_ver}"
            st.pills("빠른 관리", ["실시간 복귀", "오늘 체크 초기화", "알림 다시", "다음날 07:50"], key=akey,
                     on_change=_chip_action, args=(akey,))
            c1, c2 = st.columns(2)
            bind(c1.selectbox, "실시간 자동 복귀", "expire", "index", options=list(EXPIRE_OPTS))
            bind(c2.selectbox, "하루 기준 시각", "reset_hour", "index", options=list(range(6)), after=apply_reset_hour,
                 format_func=lambda h: f"매일 {h:02d}:00")
            bind(st.checkbox, "복귀 시 테스트 기록(복용 체크·포인트·잔여량) 자동 원복", "restore")
            c1, c2 = st.columns(2)
            bind(c1.toggle, "브라우저 알림", "notif")
            bind(c2.toggle, "자동 갱신", "live")
            st.caption(f"매일 {ss.settings['reset_hour']:02d}:00에 복용 체크·알림이 자동 초기화돼요(테스트 시계로 날짜를 넘겨도 동작). "
                       "시각을 바꾸면 알림 기록도 비워져 10분 전·5분 전·미복용 알림이 다시 울려요.")


# =========================================================
# 알림
# =========================================================
def notify(alerts):
    """새 알림만 토스트·브라우저 알림으로 1회 발송."""
    fresh = [a for a in alerts if a["key"] not in ss.toasted]
    for a in fresh:
        ss.toasted.append(a["key"])
        head, body = alert_text(a)
        st.toast(f"{head} · {body}", icon="💊")
    if fresh and ss.settings["notif"]:
        payload = json.dumps([" · ".join(alert_text(a)) for a in fresh], ensure_ascii=False).replace("</", "<\\/")
        components.html(f"""<script>(function(){{var t={payload};function f(){{t.forEach(function(b){{try{{new Notification('💊 복약 알림',{{body:b}});}}catch(e){{}}}});}}
try{{if(!('Notification' in window))return;if(Notification.permission==='granted')f();else if(Notification.permission!=='denied')Notification.requestPermission().then(function(p){{if(p==='granted')f();}});}}catch(e){{}}}})();</script>""", height=0)


def alert_banner(alerts):
    """홈 이외 화면: 요약 한 줄 + 복약 타임라인으로 가는 단일 버튼."""
    if not alerts:
        return
    over = sum(a["level"] == "over" for a in alerts)
    c1, c2 = st.columns([4, 1], vertical_alignment="center")
    with c1:
        box(f"<b>{'미복용 ' + str(over) + '건' if over else ''}{' · ' if over and len(alerts) > over else ''}"
            f"{'곧 복용 ' + str(len(alerts) - over) + '건' if len(alerts) > over else ''}</b> · "
            + esc(", ".join(f"{a['med']} {a['time']}" for a in alerts[:3])), "danger" if over else "warn")
    c2.button("복용 체크", type="primary", on_click=go_to, args=("복약",), use_container_width=True, key="alert_go")


# =========================================================
# 복용 슬롯: 상태 배지 · 확인 상자 · (호환) 슬롯 컨트롤
# =========================================================
PERIODS = [(5, "새벽"), (11, "아침"), (15, "점심"), (18, "오후"), (21, "저녁"), (24, "취침 전")]


def period_of(slot):
    h = DL.slot_minutes(slot) // 60
    return next(lab for lim, lab in PERIODS if h < lim)


def slot_badge(m, slot, now=None):
    """(배지 HTML, 상태) — 미복용(지남)은 빨강, 미복용(임박)은 주황, 예정은 회색, 완료는 틸."""
    now = now_min() if now is None else now
    taken = DL.is_taken(ss.dose_log, day_now(), m["id"], slot)
    status = DL.slot_status(taken, slot, now)
    at = slot_taken_time(m["id"], slot)
    kind = {DL.TAKEN: "done", DL.SCHEDULED: "plan", DL.PENDING: "late" if DL.slot_minutes(slot) < now else "todo"}[status]
    return badge(DL.LABELS[status] + (f" · {at}" if taken and at else ""), kind), status


def _slot_confirm_box(m, scope, slot=None):
    """미리 체크/취소 확인. slot을 주면 그 슬롯 행 바로 아래에서만 보인다."""
    c = ss.get("slot_confirm")
    if c and c["mid"] == m["id"] and c["slot"] in m["times"] and (slot is None or c["slot"] == slot):
        box(esc(DL.confirm_text(c["kind"], c["slot"])), "warn")
        y, n = st.columns(2)
        y.button("네, 취소할게요" if c["kind"] == "ask_cancel" else "네, 미리 체크할게요", key=f"cf_yes_{scope}_{m['id']}", type="primary",
                 on_click=resolve_slot_confirm, args=(True,), use_container_width=True)
        n.button("아니요", key=f"cf_no_{scope}_{m['id']}", on_click=resolve_slot_confirm, args=(False,), use_container_width=True)


def slot_controls(m, scope):
    """(호환·테스트용) 슬롯마다 '시간 · 상태 · 버튼' 한 줄. 버튼 key = slot_{scope}_{약id}_{slot}_{tver}."""
    now = now_min()
    for slot in m["times"]:
        taken = DL.is_taken(ss.dose_log, day_now(), m["id"], slot)
        status = DL.slot_status(taken, slot, now)
        at = slot_taken_time(m["id"], slot)
        c1, c2 = st.columns([3, 2], vertical_alignment="center")
        kind = {DL.TAKEN: "", DL.PENDING: "red" if DL.slot_minutes(slot) < now else "warn", DL.SCHEDULED: "gray"}[status]
        c1.markdown(f"**{slot}** " + chips([(DL.LABELS[status] + (f" · {at} 체크" if taken and at else ""), kind)]), unsafe_allow_html=True)
        c2.button("취소" if taken else "복용 체크", key=f"slot_{scope}_{m['id']}_{slot}_{m['tver']}",
                  icon=":material/undo:" if taken else ":material/check:", type="secondary" if taken or status == DL.SCHEDULED else "primary",
                  on_click=request_slot_click, args=(m["id"], slot), use_container_width=True)
    _slot_confirm_box(m, scope)


# =========================================================
# 복약 타임라인 (시간대별 카드)
# =========================================================
def timeline(meds, scope="tl"):
    """'아침 08:00' 같은 시간대 카드 안에 약별 행(이름 · 상태 배지 · 잔여 · 체크 버튼)을 둔다.
    버튼은 slot_controls와 같은 request_slot_click을 쓰므로 08:00을 눌러도 20:00에는 영향이 없다."""
    if not meds:
        return
    now = now_min()
    groups = {}
    for m in meds:
        for slot in m["times"]:
            groups.setdefault(slot, []).append(m)
    for slot in sorted(groups, key=DL.slot_minutes):
        ms = sorted(groups[slot], key=lambda x: x["name"])
        done = sum(DL.is_taken(ss.dose_log, day_now(), m["id"], slot) for m in ms)
        with st.container(key=f"card_tl_{slot.replace(':', '')}"):
            h1, h2 = st.columns([3, 1.2], vertical_alignment="center")
            h1.markdown(f'<div class="tl-head"><span class="tl-period">{period_of(slot)}</span><span class="tl-time">{esc(slot)}</span></div>',
                        unsafe_allow_html=True)
            h2.markdown(f"<div style='text-align:right'>{badge('모두 완료' if done == len(ms) else f'완료 {done}/{len(ms)}', 'done' if done == len(ms) else 'plan')}</div>",
                        unsafe_allow_html=True)
            for m in ms:
                b, status = slot_badge(m, slot, now)
                taken = status == DL.TAKEN
                left = remaining(m)
                c1, c2, c3 = st.columns([3.2, 2.2, 1.6], vertical_alignment="center")
                c1.markdown(f"<div class='tl-name'>{esc(m['name'])}</div><div class='muted'>{esc(short(m.get('usage') or m.get('category') or '', 34))}</div>",
                            unsafe_allow_html=True)
                c2.markdown(f"{b}<div class='muted {'left-low' if left <= 5 else ''}' style='margin-top:4px'>잔여 {left}알"
                            f"{' · 재구매 필요' if left <= 5 else ''}</div>", unsafe_allow_html=True)
                c3.button("취소" if taken else "복용 체크", key=f"slot_{scope}_{m['id']}_{slot}_{m['tver']}",
                          icon=":material/undo:" if taken else ":material/check:",
                          type="secondary" if taken or status == DL.SCHEDULED else "primary",
                          on_click=request_slot_click, args=(m["id"], slot), use_container_width=True)
                _slot_confirm_box(m, f"{scope}{slot.replace(':', '')}", slot)


# =========================================================
# 홈: 달성률 · 다음 복용 · 퀵 액션
# =========================================================
def take_group(slot, mids):
    """다음 복용 카드의 원클릭 '복용 완료'. 1시간 넘게 이르면 확인부터 받고, 쓰기는 set_slot 한 곳만 거친다."""
    if DL.slot_minutes(slot) - now_min() > DL.EARLY_MIN:
        ss.group_confirm = {"slot": slot, "mids": list(mids), "day": day_now()}
        return
    ss.group_confirm = None
    for mid in mids:
        set_slot(mid, slot, True)


def resolve_group(accept):
    c, ss.group_confirm = ss.get("group_confirm"), None
    if c and accept and c["day"] == day_now():
        for mid in c["mids"]:
            set_slot(mid, c["slot"], True)


def progress_card(done, total, points):
    with st.container(key="cardhero_progress"):
        pct = int(round(done / total * 100)) if total else 0
        st.markdown(f"<div class='eyebrow'>오늘의 복약 달성률</div><div class='big'>{pct}%</div>"
                    f"<div class='muted'>{done}/{total}회 복용 · 리워드 {points}P</div>", unsafe_allow_html=True)
        st.progress(done / total if total else 0.0)
        st.markdown(f"<div class='muted'>{'오늘 복용을 모두 마쳤어요 🎉' if total and done == total else '복용을 체크하면 10P씩 쌓여요.'}</div>",
                    unsafe_allow_html=True)


def next_dose_card(on_go):
    n = next_slot()
    with st.container(key="cardhero_next"):
        if not n:
            st.markdown("<div class='eyebrow'>다음 복용</div><div class='card-title'>등록된 약이 없어요</div>"
                        "<div class='muted'>약국 촬영이나 복약 탭에서 약을 등록해 주세요.</div>", unsafe_allow_html=True)
            st.button("약 등록하러 가기", type="primary", key="next_go_add", on_click=on_go, args=("촬영",), use_container_width=True)
            return
        slot = n["time"]
        pend = [m for m in ss.meds if slot in m["times"] and not DL.is_taken(ss.dose_log, day_now(), m["id"], slot)]
        if not pend:
            st.markdown("<div class='eyebrow'>다음 복용</div><div class='card-title'>오늘 남은 복용이 없어요</div>"
                        "<div class='muted'>내일 첫 복용 시간에 다시 알려 드릴게요.</div>", unsafe_allow_html=True)
            return
        gap = n["mins"] - now_min()
        state = badge("미복용 · " + fmt_gap(gap), "late") if gap < 0 else badge(fmt_gap(gap), "todo" if gap <= 10 else "plan")
        names = "".join(f"<div class='tl-name' style='margin-top:4px'>💊 {esc(m['name'])} "
                        f"<span class='muted'>· 잔여 {remaining(m)}알</span></div>" for m in pend)
        c1, c2 = st.columns([3, 2], vertical_alignment="center")
        c1.markdown(f"<div class='eyebrow'>다음 복용 · {period_of(slot)}</div><div class='row'><span class='big'>{esc(slot)}</span>{state}</div>{names}",
                    unsafe_allow_html=True)
        with c2:
            st.button("복용 완료", type="primary", icon=":material/check_circle:", key=f"next_take_{slot}",
                      on_click=take_group, args=(slot, [m["id"] for m in pend]), use_container_width=True)
            st.button("전체 일정", icon=":material/schedule:", key="next_go_med", on_click=on_go, args=("복약",), use_container_width=True)
        c = ss.get("group_confirm")
        if c and c["slot"] == slot:
            box(esc(DL.confirm_text("ask_early", slot)), "warn")
            y, no = st.columns(2)
            y.button("네, 미리 체크할게요", type="primary", key="grp_yes", on_click=resolve_group, args=(True,), use_container_width=True)
            no.button("아니요", key="grp_no", on_click=resolve_group, args=(False,), use_container_width=True)


QUICK_ACTIONS = [("📷", "약국 촬영 등록", "약 봉투·포장을 찍으면 성분과 중복을 확인해 등록해요.", "촬영"),
                 ("💬", "AI 주치의 상담", "\"귤 먹어도 돼?\" 같은 질문에 등록 약 기준으로 답해요.", "상담"),
                 ("📍", "약국 찾기", "영업 중·야간·휴일지킴이 약국과 최저가를 비교해요.", "약국")]


def quick_actions(on_go):
    for i, (col, (ico, title, desc, page)) in enumerate(zip(st.columns(3), QUICK_ACTIONS)):
        with col, st.container(key=f"card_qa_{i}"):
            st.markdown(f"<div style='font-size:1.6rem'>{ico}</div><div class='card-title'>{esc(title)}</div>"
                        f"<div class='muted' style='min-height:3em'>{esc(desc)}</div>", unsafe_allow_html=True)
            st.button("바로 가기", key=f"qa_{page}", on_click=on_go, args=(page,), use_container_width=True, icon=":material/arrow_forward:")


# =========================================================
# 음식 판정 · 음식 궁합 · 알레르기 배너
# =========================================================
LEVEL_KIND = {3: "danger", 2: "warn", 1: "ok", 0: "ok"}


def verdict_card(r, limit=3):
    body = "".join(f"<div>{rich(t)}</div>" for t in r["lines"][:limit])
    alg = f"<div><b>음식 알레르기: {esc(', '.join(a['name'] for a in r['allergy']))}</b> — 섭취하지 마세요.</div>" if r["allergy"] else ""
    tip = f'<div class="muted">팁: {esc(r["tips"][0])}</div>' if r["tips"] else ""
    box(f"<b>{r['emoji']} {esc(r['label'])} · {esc(r['verdict'])}</b>{alg}{body}{tip}", f"v{min(r['level'], 3)}")


def food_caution_card(r, title, limit=2):
    """알레르기 화면의 음주·카페인·자몽 카드: 판정 배지 → 근거 2줄 → 팁."""
    lv = min(r["level"], 3)
    alg = f"<div><b>🚫 음식 알레르기와 관련돼요</b></div>" if r["allergy"] else ""
    body = "".join(f"<div style='margin-top:6px'>{rich(t)}</div>" for t in r["lines"][:limit]) or "<div>등록 약과 알려진 주의 조합이 없어요.</div>"
    tip = f"<div class='muted' style='margin-top:8px'>💡 {esc(r['tips'][0])}</div>" if r["tips"] else ""
    card(f"<div class='row'><span class='card-title' style='margin:0'>{r['emoji']} {esc(title)}</span>"
         f"{badge(r['verdict'], {3: 'danger', 2: 'todo'}.get(lv, 'done'))}</div>{alg}{body}{tip}", LEVEL_KIND[lv])


def food_cards(meds):
    good_rows, avoid_rows, removed_all = [], [], []
    for m in meds:
        kept, removed = filter_foods(m.get("good_foods") or [])
        removed_all += removed
        good_rows.append(f"<div class='muted' style='margin-top:6px'>{esc(m['name'])}</div>" + chips([(f, "") for f in kept] or [("-", "gray")]))
        avoid_rows.append(f"<div class='muted' style='margin-top:6px'>{esc(m['name'])}</div>" + chips([(f, "warn") for f in m.get("avoid_foods") or []] or [("-", "gray")]))
    c1, c2 = st.columns(2)
    with c1:
        card("".join(good_rows) + (f"<div class='muted'>알레르기로 제외: {esc(', '.join(dict.fromkeys(removed_all)))}</div>" if removed_all else ""),
             "ok", "함께 먹으면 좋은 음식")
    with c2:
        card("".join(avoid_rows), "warn", "피하면 좋은 음식")


def allergy_banner(meds):
    if not ss.allergies:
        return
    conf = allergy_conflicts(meds)
    severe = any(is_severe(a) for a in ss.allergies)
    lines = "".join(f"<div>{esc(a)} ↔ {esc(m)}: {esc(n)}</div>" for a, m, n in conf)
    box("<b>알레르기 주의</b> · 새 약·음식 전 의사·약사에게 알리세요" +
        chips([(f"{a['name']} · {a.get('reaction') or '반응 미기재'}", "red" if is_severe(a) else "warn") for a in ss.allergies]) + lines +
        ("<div>심한 반응 이력이 있어요. 의심 증상 시 즉시 119.</div>" if severe else ""), "danger" if conf or severe else "warn")


def show_flash():
    for k in ("flash", "flash_ok"):
        if ss.get(k):
            (st.success if k == "flash_ok" else st.info)(ss.pop(k))


TIPS = [
    "물은 하루 8잔 이상, 규칙적인 복용이 건강을 지켜요!",
    "약은 매일 같은 시간에 드시면 복용 습관을 만들기 쉬워요.",
    "새 약이나 영양제를 시작하기 전에는 약사에게 먼저 확인하세요.",
    "자몽·귤처럼 약과 함께 먹으면 상호작용이 생길 수 있는 음식이 있어요.",
]


def tip_card(text):
    box(f"<b>💡 오늘의 건강 팁</b><div>{esc(text)}</div>", "tip")


# ---------------- (호환) 이전 홈 표 ----------------
TODAY_COLS = [1.25, 2.4, 1.7, 1.75]


def today_table(meds, pick_pharm):
    """v5.0 홈 '오늘 복용' 표. v5.1에서는 timeline()을 쓰지만 외부 호출 호환을 위해 남겨 둔다."""
    if not meds:
        return
    now = now_min()
    slots = sorted(((m, t) for m in meds for t in m["times"]), key=lambda x: (DL.slot_minutes(x[1]), x[0]["name"]))
    with st.container(border=True, key="today_table"):
        for m, slot in slots:
            b, status = slot_badge(m, slot, now)
            taken = status == DL.TAKEN
            c1, c2, c3 = st.columns([1.3, 2.6, 1.6], vertical_alignment="center")
            c1.markdown(f"<b>{esc(slot)}</b><br>{b}", unsafe_allow_html=True)
            c2.markdown(f"<b>{esc(m['name'])}</b><br><span class='muted'>잔여 {remaining(m)}개</span>", unsafe_allow_html=True)
            c3.button("취소" if taken else "복용 체크", key=f"slot_home_{m['id']}_{slot}_{m['tver']}",
                      on_click=request_slot_click, args=(m["id"], slot), use_container_width=True)
    for m in meds:
        _slot_confirm_box(m, "home")
