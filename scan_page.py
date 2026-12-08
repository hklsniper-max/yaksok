"""촬영 등록 화면 (v5.1) — 3단 가로 흐름
  [1단계] 사진 업로드 & 보정(보정 옵션 기본 접힘)  →  [2단계] AI 판독 & 성분/중복 분석  →  [3단계] 복용 시각·수량 설정 및 등록
모바일(640px 이하)에서는 Streamlit이 세 열을 위→아래로 쌓으므로 같은 순서로 읽힌다.

저장은 app.py의 register_form(엔트리, 키)에 맡긴다. 그래서 시간 슬롯·알림·중복 처리는 기존 한 곳에서만 일어난다.
위젯 key에는 값을 대입하지 않는다. 결과가 바뀌면 key에 버전 번호를 붙여 새 위젯을 만든다.
"""
import zlib

import streamlit as st

import config
import drug_match as M
import engine as E
import ui_components as U
import vision_ocr as V
from data import PROVIDERS
from utils import catalog, get_entry, make_med, resolve_key, ss


def _init():
    for k, v in {"scan_result": None, "scan_text": "", "scan2_ver": 0}.items():
        if k not in ss:
            ss[k] = v


def _set_result(res):
    ss.scan_result = res
    ss.scan_text = res.get("raw_text", "")
    ss.scan2_ver += 1  # 입력칸을 새로 그리도록 버전만 올린다(위젯 key 값은 직접 대입하지 않음)


def _vision_cfg():
    """AI 판독 설정. 동의(익명 처리) → 제공자 → 키 → 공용 키 한도 순으로 확인하고, 하나라도 빠지면 None(로컬 OCR로 폴백)."""
    if not ss.settings.get("consent"):
        return None
    pid, envs, _, _ = PROVIDERS.get(ss.settings["provider"], ("off", [], [], ""))
    if pid not in V.VISION_PROVIDERS:
        return None
    key, origin = resolve_key(envs, ss.settings.get(f"api_key_{pid}", ""))
    if not key:
        return None
    limit = config.shared_llm_limit()
    if origin == config.SERVER:
        if limit and ss.llm_shared_calls >= limit:
            return None
        ss.llm_shared_calls += 1
    model = ss.settings[f"model_{pid}"]
    if model == "직접 입력":
        model = ss.settings.get(f"custom_{pid}", "")
    return {"provider": pid, "api_key": key, "model": model}


def _sample_text(entry):
    return " ".join(x for x in (entry["name"], entry.get("company", ""), entry.get("ingredients", "")) if x)


def _analysis(entry):
    """2단계 분석 카드: 알레르기 충돌 → 새로 생기는 성분 중복·상호작용 → 졸음 안내. 3단계 등록 폼은 경고를 반복하지 않는다."""
    conf = E.allergy_conflicts([entry])
    new = [c for c in E.all_checks(ss.meds + [make_med(entry, entry["default_times"], 30, "", -1)]) if c not in E.all_checks(ss.meds)]
    for a, _, n in conf:
        U.card(f"<b>{U.esc(a)}</b><div>{U.esc(n)}</div>", "danger", "알레르기 확인 필요")
    for c in new:
        U.card(U.rich(c), "danger" if c.startswith("🔴") else "warn", "지금 복용 중인 약과 함께 주의")
    if not (conf or new):
        U.card("복용 중인 약과 겹치는 성분이나 알레르기 충돌이 없어요.", "ok", "성분·중복 분석")
    if entry.get("drowsy"):
        st.caption("🟠 졸음을 유발할 수 있는 약이에요. 운전이나 위험한 작업 전에 주의하세요.")


def _step1(names):
    """사진 입력: 촬영 · 업로드 · 샘플 · 글자 직접 입력. 보정 옵션은 기본 접힘."""
    U.step_header(1, "사진 업로드 & 보정", "약 봉투·포장·라벨")
    t_up, t_cam, t_sample, t_text = st.tabs(["업로드", "촬영", "샘플", "글자 입력"])
    upload = t_up.file_uploader("사진 업로드", type=["png", "jpg", "jpeg", "webp"], label_visibility="collapsed")
    shot = t_cam.camera_input("약 포장이나 봉투를 촬영하세요", label_visibility="collapsed")
    with t_sample:
        sample = st.selectbox("샘플 약품", names, key="scan_sample_pick")
        if st.button("샘플 라벨로 후보 찾기", key="scan_sample_run", use_container_width=True):
            _set_result(V.manual_result(_sample_text(get_entry(sample)), source="sample",
                                        message="샘플 약품의 라벨 정보로 찾은 결과예요."))
    with t_text:
        typed = st.text_area("라벨에 보이는 글자", key="scan_text_input", placeholder="예: 타이레놀 500 아세트아미노펜", height=90)
        if st.button("글자로 후보 찾기", key="scan_text_run", use_container_width=True):
            _set_result(V.manual_result(typed))

    img = shot or upload
    if img is None:
        st.caption("사진에 이름·주민등록번호·처방 정보가 보이면 자르거나 가린 뒤 올려 주세요. 사진 자체는 저장하지 않아요.")
        return
    raw = img.getvalue()
    st.image(raw, caption="원본 사진", use_container_width=True)
    with st.expander("사진 보정 옵션", icon=":material/tune:", expanded=False):
        side = st.select_slider("최대 해상도(px)", options=[1024, 1600, 2048], value=1600, key="scan_side")
        contrast = st.slider("대비", 1.0, 2.0, 1.4, 0.1, key="scan_contrast")
        c1, c2 = st.columns(2)
        sharp = c1.checkbox("선명하게", value=True, key="scan_sharp")
        gray = c2.checkbox("흑백으로", value=False, key="scan_gray")
    if st.button("글자 읽기 · 후보 찾기", type="primary", use_container_width=True, key="scan_run", icon=":material/document_scanner:"):
        try:
            proc = V.preprocess(raw, max_side=ss.get("scan_side", 1600), contrast=ss.get("scan_contrast", 1.4),
                                sharpen=ss.get("scan_sharp", True), grayscale=ss.get("scan_gray", False))
        except Exception:
            proc = None
            st.error("이미지를 열 수 없어요. JPG·PNG·WEBP 파일인지 확인해 주세요.")
        if proc is not None:
            with st.spinner("글자를 읽고 있어요…"):
                _set_result(V.read_image(proc, vision=_vision_cfg(), allow_local=True))


def _step2(items, names):
    """판독 결과 확인 → 후보 선택 → 상세 정보 + 성분·중복 분석. 고른 엔트리(또는 None)를 돌려준다."""
    res = ss.scan_result
    U.step_header(2, "AI 판독 & 성분 분석", "후보 선택 · 상세 정보 · 중복 확인", active=bool(res or ss.scan_text))
    if res:
        (st.caption if res["ok"] else st.warning)(f"{V.SOURCE_LABEL.get(res['source'], '')} · {res['message']}" if res["ok"] else res["message"])
    text = st.text_area("읽은 글자 (틀리면 고쳐 주세요)", value=ss.scan_text, key=f"wg_scan_text_{ss.scan2_ver}", height=90,
                        placeholder="1단계에서 사진을 읽거나 샘플·글자 입력을 쓰면 여기에 채워져요.")
    if not text.strip():
        return None
    hints = {k: (res or {}).get(k, "") for k in ("imprint", "color", "shape")}
    cands = M.score_candidates(text, items, ocr_hints=hints)
    cand_map = {c["name"]: c for c in cands}
    options = (list(cand_map) + [n for n in names if n not in cand_map]) if cands else ["선택 안 함"] + names
    pick = st.selectbox(f"인식된 약품 · 후보 {len(cands)}개" if cands else "목록에서 직접 고르기", options, index=0,
                        key=f"wg_scan_pick_{ss.scan2_ver}",
                        format_func=lambda n: f"{n} · 신뢰도 {cand_map[n]['level']}" if n in cand_map else n)
    if pick == "선택 안 함":
        st.info("맞는 약을 찾지 못했어요. 목록에서 고르거나 아래 '목록에 없는 약 직접 추가'를 이용하세요.")
        return None
    if pick in cand_map:
        st.caption(f"일치 근거: {' · '.join(cand_map[pick]['reasons'])}")
    entry = get_entry(pick)
    U.drug_info_card(entry)
    U.entry_details(entry, "상호작용·부작용 등 전체 정보")
    _analysis(entry)
    return entry


def _step3(entry, register_form):
    U.step_header(3, "복용 시각·수량 설정", "확인 후 복약 목록에 등록", active=entry is not None)
    if entry is None:
        U.card("2단계에서 약을 고르면 복용 시각과 수량을 정해 등록할 수 있어요.", "flat")
        return
    with st.container(key="card_scan_reg"):
        st.markdown(f"<div class='card-title'>{U.esc(entry['name'])}</div><div class='muted'>기본 복용 시각 "
                    f"{' · '.join(entry['default_times'])}</div>", unsafe_allow_html=True)
        if any(m["name"] == entry["name"] for m in ss.meds):
            st.warning("이미 복약 목록에 있는 약이에요. 같은 약을 두 번 등록하지 않도록 막았어요. "
                       "복용 시각이나 개수는 '복약' 화면에서 고쳐 주세요.")
            return
        register_form(entry, f"scan_{zlib.crc32(entry['name'].encode())}", checks=False)


def render(alerts, register_form):
    _init()
    U.page_header("약품 촬영 등록", "사진 → 판독·분석 → 등록, 세 단계로 끝나요")
    U.alert_banner(alerts)
    items, _ = catalog()
    names = [d["name"] for d in items]
    c1, c2, c3 = st.columns([1, 1.25, 1], gap="medium")
    with c1, st.container(key="card_step1"):
        _step1(names)
    with c2, st.container(key="card_step2"):
        entry = _step2(items, names)
    with c3, st.container(key="card_step3"):
        _step3(entry, register_form)

    with st.expander("목록에 없는 약 직접 추가", icon=":material/edit:"):
        mname = st.text_input("약 이름", key="wg_manual_name", placeholder="예: 우리집 비타민D").strip()
        if mname and mname in names:
            st.caption("목록에 있는 약이에요. 2단계에서 골라 주세요.")
        elif mname and any(m["name"] == mname for m in ss.meds):
            st.warning("이미 복약 목록에 있는 약이에요.")
        elif mname:
            st.caption("효능·주의 정보가 없어요. 제품 라벨을 보고 복용 시각과 개수를 직접 확인해 주세요.")
            register_form(M.make_manual_entry(mname), f"manual_{zlib.crc32(mname.encode())}")
