"""약국 화면 (v5.1): 위치·검색 바 → 필터(전체/영업중/야간약국/휴일지킴이약국) → 좌측 지도 · 우측 약국 카드.
- 가격·재고는 engine.pharmacy_rows(), 동일 성분 대체는 engine.substitutes() 그대로 사용한다.
- 지도는 folium + streamlit-folium이 설치돼 있으면 Folium, 없으면 st.map으로 자동 대체한다.
- 약국 좌표·영업시간은 시연용 샘플이다(실서비스는 공공데이터포털 '전국 약국 정보 조회 서비스'로 교체)."""
from datetime import time as dtime
from urllib.parse import quote

import streamlit as st

import engine as E
import ui_components as U
from utils import app_now, catalog, get_entry, price_txt, remaining, short, ss, won

try:  # 선택 의존성
    import folium
    from streamlit_folium import st_folium
except Exception:  # 미설치·호환 문제 시 st.map으로 대체
    folium = None

LOCATIONS = {"서울 강남구 역삼동": (37.5007, 127.0365), "서울 마포구 서교동": (37.5533, 126.9220),
             "서울 종로구 종로1가": (37.5704, 126.9831), "부산 해운대구 우동": (35.1631, 129.1635)}

# 이름: (위도 오프셋, 경도 오프셋, {요일 구분: (여는 시각, 닫는 시각) | None}, 야간, 휴일지킴이)
#   요일 구분: wk=평일, sat=토, sun=일·공휴일 / 닫는 시각이 여는 시각보다 이르면 자정을 넘겨 영업
META = {
    "온누리 봄약국": (0.0021, 0.0015, {"wk": ("09:00", "21:00"), "sat": ("09:00", "15:00"), "sun": None}, False, False),
    "건강한 하루 약국": (-0.0032, 0.0040, {"wk": ("08:30", "20:00"), "sat": ("09:00", "14:00"), "sun": None}, False, False),
    "우리동네 중앙약국": (0.0049, -0.0036, {"wk": ("09:00", "19:00"), "sat": None, "sun": None}, False, False),
    "새벽빛 심야약국": (-0.0055, -0.0048, {"wk": ("18:00", "02:00"), "sat": ("18:00", "02:00"), "sun": ("18:00", "02:00")}, True, False),
    "늘푸른 휴일지킴이약국": (0.0068, 0.0061, {"wk": ("10:00", "19:00"), "sat": ("10:00", "22:00"), "sun": ("10:00", "22:00")}, False, True),
}
FILTERS = ["전체", "영업중", "야간약국", "휴일지킴이약국"]


def _t(s):
    h, m = map(int, s.split(":"))
    return dtime(h, m)


def _today_hours(meta, now):
    return meta[2]["sun" if now.weekday() == 6 else "sat" if now.weekday() == 5 else "wk"]


def is_open(meta, now):
    """오늘 영업시간 기준 영업 여부. 자정을 넘기는 영업(18:00~02:00)은 전날 시간표의 새벽 부분도 확인한다."""
    t = now.time()
    hrs = _today_hours(meta, now)
    if hrs:
        o, c = _t(hrs[0]), _t(hrs[1])
        if (o <= t < c) if o < c else (t >= o):
            return True
    prev = meta[2]["sun" if now.weekday() == 0 else "sat" if now.weekday() == 6 else "wk"]  # 전날 구분(월요일의 전날=일요일)
    if prev:
        o, c = _t(prev[0]), _t(prev[1])
        if c < o and t < c:
            return True
    return False


def hours_text(meta, now):
    hrs = _today_hours(meta, now)
    if not hrs:
        return "오늘 휴무"
    return f"{hrs[0]}~{'익일 ' if _t(hrs[1]) < _t(hrs[0]) else ''}{hrs[1]}"


def _rows(info, loc, kw, flt):
    lat0, lon0 = LOCATIONS[loc]
    now = app_now()
    out = []
    for i, (name, dist, price, phone, stock) in enumerate(E.pharmacy_rows(info)):
        meta = META.get(name, (0, 0, {"wk": ("09:00", "18:00"), "sat": None, "sun": None}, False, False))
        r = {"name": name, "dist": dist, "price": price, "phone": phone, "stock": stock, "cheapest": i == 0,
             "lat": lat0 + meta[0], "lon": lon0 + meta[1], "open": is_open(meta, now), "hours": hours_text(meta, now),
             "night": meta[3], "holiday": meta[4]}
        if kw and kw not in name:
            continue
        if (flt == "영업중" and not r["open"]) or (flt == "야간약국" and not r["night"]) or (flt == "휴일지킴이약국" and not r["holiday"]):
            continue
        out.append(r)
    return out


def _map(rows, loc):
    lat0, lon0 = LOCATIONS[loc]
    if folium is None:
        st.map([{"lat": r["lat"], "lon": r["lon"]} for r in rows] or [{"lat": lat0, "lon": lon0}], zoom=14, height=460)
        st.caption("Folium이 없어 기본 지도로 보여 드려요. pip install folium streamlit-folium")
        return
    m = folium.Map(location=[lat0, lon0], zoom_start=15, control_scale=True)
    folium.CircleMarker([lat0, lon0], radius=7, color="#2563EB", fill=True, fill_opacity=1, tooltip="현재 위치").add_to(m)
    for r in rows:
        color = "green" if r["open"] else "gray"
        folium.Marker([r["lat"], r["lon"]], tooltip=f"{r['name']} · {'영업중' if r['open'] else '영업 종료'}",
                      popup=f"{r['name']}<br>{r['hours']}<br>예상 {won(r['price'])}",
                      icon=folium.Icon(color=color, icon="plus", prefix="fa")).add_to(m)
    st_folium(m, height=460, use_container_width=True, returned_objects=[], key=f"ph_map_{loc}")


def _card(i, r):
    badges = [U.badge("영업중", "done") if r["open"] else U.badge("영업 종료", "plan")]
    badges += [U.badge("최저가", "solid")] if r["cheapest"] else []
    badges += [U.badge("야간", "info")] if r["night"] else []
    badges += [U.badge("휴일지킴이", "todo")] if r["holiday"] else []
    with st.container(key=f"card_ph_{i}"):
        st.markdown(f"<div class='row'><span class='tl-name'>{U.esc(r['name'])}</span>{''.join(badges)}</div>"
                    f"<div class='muted' style='margin-top:4px'>📍 {U.esc(r['dist'])} · 🕘 {U.esc(r['hours'])}</div>"
                    f"<div class='muted'>예상 {won(r['price'])} · {U.esc(r['stock'])}</div>", unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        c1.link_button("길찾기", f"https://map.kakao.com/link/to/{quote(r['name'])},{r['lat']:.6f},{r['lon']:.6f}",
                       icon=":material/directions:", use_container_width=True)
        c2.link_button("전화", f"tel:{r['phone'].replace('-', '')}", icon=":material/call:", use_container_width=True)


def render(alerts):
    U.page_header("주변 약국", "영업 상태 · 거리 · 최저가 · 동일 성분 대체 (샘플 데이터)")
    U.alert_banner(alerts)
    low = [m["name"] for m in ss.meds if remaining(m) <= 5]
    if low:
        U.box("재구매 필요(잔여 5개 이하): " + U.esc(", ".join(low)), "warn")

    # 위치 변경 · 검색 바
    reg = [m["name"] for m in ss.meds]
    opts = list(dict.fromkeys(reg + [d["name"] for d in catalog()[0]]))
    if ss.pharm_med not in opts:
        ss.pharm_med = opts[0]
    with st.container(key="card_ph_search"):
        c1, c2, c3 = st.columns([1.2, 1.2, 1.4], vertical_alignment="bottom")
        loc = c1.selectbox("위치", list(LOCATIONS), key="ph_loc", help="시연용 기준 위치예요.")
        kw = c2.text_input("약국 이름 검색", key="ph_kw", placeholder="예: 심야").strip()
        pkey = f"wg_pharm_{ss.pharm_ver}"
        sel = c3.selectbox("가격 비교할 약품", opts, index=opts.index(ss.pharm_med), key=pkey,
                           format_func=lambda n: ("★ " if n in reg else "") + n, on_change=lambda: ss.update(pharm_med=ss[pkey]))
        flt = st.segmented_control("필터", FILTERS, key="ph_filter", default="전체", label_visibility="collapsed") or "전체"
    info = next((m for m in ss.meds if m["name"] == sel), None) or get_entry(sel)
    rows = _rows(info, loc, kw, flt)

    left, right = st.columns([1.25, 1], gap="medium")
    with left:
        _map(rows, loc)
        st.caption(f"{sel} · 성분 {short(info['ingredients'], 40)} · 예상 {price_txt(info['price'])}")
    with right:
        st.markdown(f"<div class='sec' style='margin-top:0'><b>약국 {len(rows)}곳</b><span>{U.esc(flt)} · 가격 낮은 순</span></div>",
                    unsafe_allow_html=True)
        if not rows:
            U.card("조건에 맞는 약국이 없어요. 필터나 검색어를 바꿔 보세요.", "flat")
        for i, r in enumerate(rows):
            _card(i, r)

    same, similar = E.substitutes(info)
    with st.expander(f"동일 성분·대체 후보 {len(same) + len(similar)}개", icon=":material/swap_horiz:"):
        st.markdown("\n".join(f"- {'[같은 성분] ' if d in same else ''}{d['name']} — {short(d['ingredients'], 36)} ({price_txt(d['price'])})"
                              + (" ⚠ 알레르기 주의" if E.allergy_conflicts([d]) else "") for d in same + similar) or "후보가 없어요.")
        st.caption("성분이 같아도 함량·제형이 다르고 중복 복용이 될 수 있어요. 대체는 약사에게 확인하세요.")
