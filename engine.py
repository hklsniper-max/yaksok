"""분석·상담 엔진: 성분 중복·상호작용, 알레르기 매칭, 음식 질문 규칙, 규칙 기반/LLM 상담, 진료 준비, 병원 메모."""
import re
import time
import zlib

import requests
import streamlit as st

from data import (ALLERGEN_MATCH, COURSES, DISCLAIMER, EMERGENCY_NOTICE, EMERGENCY_WORDS, FOOD_ALLERGEN_WORDS, FOOD_RULES,
                  FOODS, LV_ICON, PHARMACIES, PROVIDERS, RED_FLAGS, SEVERE_WORDS, SYMPTOMS, SYSTEM_PROMPT, TAG_LABELS, VERDICT)
import config
from utils import app_now, catalog, nm, plain, remaining, resolve_key, short, ss, uniq


def has(m, *tags):
    return any(m.get("caffeine") if t == "caffeine" else t in m.get("tags", []) for t in tags)


def pick(meds, *tags):
    return [m for m in meds if has(m, *tags)]


def sedating(meds):
    return [m for m in meds if m.get("drowsy") or has(m, "antihistamine", "sedative")]


# ---------------- 성분 중복 · 상호작용 ----------------
def split_ingredients(text):
    out = []
    for raw in re.split(r"[,/+·]", re.sub(r"\(.*?\)", "", text or "")):
        disp = re.sub(r"\s*등.*$", "", raw).strip()
        key = re.sub(r"(염산염|말레산염|무수물|수화물|나트륨|브롬화수소산염|베실산염|칼슘)$", "", disp.replace(" ", ""))
        if key and "미제공" not in key:
            out.append((key or disp, disp))
    return out


def all_checks(meds):
    if len(meds) < 2:
        return []
    out, comp = [], {}
    for m in meds:
        for key, disp in split_ingredients(m["ingredients"]):
            comp.setdefault(key, (disp, []))[1].append(m["name"])
    reported = []
    for key, (disp, names) in comp.items():
        names = uniq(names)
        if len(names) >= 2:
            out.append(f"🔴 **{disp}** 성분이 {', '.join(names)}에 겹쳐 있어 과량이 될 수 있어요." +
                       (" 아세트아미노펜은 과량 시 간 손상 위험이 있어요." if "아세트아미노펜" in key else ""))
            reported.append(set(names))
    for tag in ["acetaminophen", "antihistamine", "nsaid", "decongestant", "caffeine", "iron"]:
        group = {m["name"] for m in pick(meds, tag)}
        if len(group) >= 2 and not any(len(r & group) >= 2 for r in reported):
            out.append(f"🟠 **{TAG_LABELS.get(tag, '카페인')}** 계열이 {', '.join(group)}에 겹쳐요.")
    mins, chel = pick(meds, "iron", "zinc", "calcium", "magnesium", "antacid"), pick(meds, "abx_chelate")
    pairs = [
        (len(mins) >= 2, f"🟠 **미네랄·제산제 흡수 경쟁** — {nm(mins)}은(는) 1~2시간 이상 나눠 먹는 방법이 흔히 안내돼요."),
        (chel and mins, f"🔴 **항생제 흡수 저하** — {nm(chel)}은(는) {nm(mins)}과(와) 결합해 효과가 줄 수 있어요. 간격을 처방 약사에게 확인하세요."),
        (pick(meds, "antibiotic") and pick(meds, "probiotic"), f"🟠 **항생제·유산균 간격** — {nm(pick(meds, 'probiotic'))}은(는) 항생제와 2시간 이상 간격이 흔히 안내돼요."),
        (pick(meds, "thyroid") and pick(meds, "calcium", "iron", "antacid"), f"🟠 **갑상선약 흡수 저하** — {nm(pick(meds, 'thyroid'))}은(는) 칼슘·철분·제산제와 4시간 정도 간격이 흔히 안내돼요."),
        (pick(meds, "warfarin") and pick(meds, "nsaid", "aspirin", "omega3", "ginseng"), f"🔴 **출혈 위험** — {nm(pick(meds, 'warfarin'))}과(와) {nm(pick(meds, 'nsaid', 'aspirin', 'omega3', 'ginseng'))} 병용은 처방 의료진에게 꼭 알리세요."),
        (pick(meds, "aspirin") and [m for m in pick(meds, "nsaid") if not has(m, "aspirin")], "🟠 **아스피린 + 소염진통제** — 효과 간섭·위장 출혈 위험이 있어 복용 순서를 의료진과 상의하세요."),
        (pick(meds, "enteric") and pick(meds, "antacid", "h2", "ppi"), f"🟠 **장용정 코팅** — {nm(pick(meds, 'enteric'))}은(는) 제산·위산억제제와 1시간 이상 간격을 두세요."),
        (len(sedating(meds)) >= 2, f"🟠 **졸음 중복** — {nm(sedating(meds))}이(가) 겹쳐 운전·위험한 작업 전 주의하세요."),
        (pick(meds, "caffeine") and pick(meds, "decongestant"), "🟠 **두근거림** — 카페인과 에페드린 계열이 겹쳐 두근거림·불면이 심해질 수 있어요."),
    ]
    return out + [msg for cond, msg in pairs if cond]


# ---------------- 알레르기 ----------------
def alg_token(name):
    return re.sub(r"(계열|계|항생제|알레르기|류)", "", re.sub(r"\(.*?\)", "", name.lower())).replace("·", " ").strip()


def allergy_conflicts(meds, algs=None):
    res = []
    for a in ss.allergies if algs is None else algs:
        an, tokens = a["name"].lower(), [t for t in alg_token(a["name"]).split() if len(t) >= 2]
        for m in meds:
            text = f"{m['name']} {m.get('ingredients', '')}".lower()
            note = next((msg for key, (kws, msg) in ALLERGEN_MATCH.items() if key in an and any(k in text for k in kws)), None)
            if not note and any(t in text for t in tokens):
                note = "등록한 알레르기와 같은 이름의 성분이 포함돼 있어요"
            if note:
                res.append((a["name"], m["name"], note))
    return uniq(res)


def food_allergy_hits(text):
    t, hits = (text or "").lower(), []
    for a in ss.allergies:
        words = [w for key, ws in FOOD_ALLERGEN_WORDS.items() if key in a["name"] for w in ws]
        if a.get("kind") in ("음식", "기타"):
            words += [w for w in alg_token(a["name"]).split() if len(w) >= 2]
        if any(w.lower() in t for w in words):
            hits.append(a)
    return hits


def filter_foods(foods):
    kept = [f for f in foods if not food_allergy_hits(f)]
    return kept, [f for f in foods if f not in kept]


def is_severe(a):
    return a.get("severity") == "심각" or any(w in (a.get("reaction") or "") for w in SEVERE_WORDS)


def alg_str(a):
    return f"{a['name']}({a.get('reaction') or '반응 미기재'}, {a.get('severity') or '-'})"


def allergy_notice():
    if not ss.allergies:
        return ""
    text = (f"🩹 **[알레르기 상담 안내]** 등록하신 알레르기({', '.join(alg_str(a) for a in ss.allergies)})가 있어요. "
            f"답변에 나온 약·성분·음식을 드시기 전에 **해당 알레르기를 의사·약사 또는 처방병원({ss.hospital['name']})에 반드시 알리고 상담하세요.**")
    if any(is_severe(a) for a in ss.allergies):
        text += " 심한 반응 이력이 있으니 의심 증상이 생기면 즉시 119에 연락하세요."
    return text + "".join(f"\n\n🔴 **{a}** ↔ {m}: {n}" for a, m, n in allergy_conflicts(ss.meds))


# ---------------- 음식 질문 엔진 ----------------
ALCOHOL_RE = re.compile(r"(?<![가-힣])술|술\s*(?:을|도|이|은|랑|하고)?\s*(?:마시|마셔|먹)|음주|알코올|맥주|소주|와인|막걸리|양주|위스키|하이볼")
FOOD_Q_RE = re.compile(r"([가-힣A-Za-z]{1,12})\s*(?:같이\s*|함께\s*)?(?:먹어도|마셔도|먹으면|마시면|먹을\s*수|마실\s*수)")
NOT_FOOD = {"약", "이거", "그거", "이약", "영양제", "같이", "지금", "오늘", "밥", "식후", "식전", "뭐"}


def match_rule(m, spec):
    return ((spec["caffeine"] and m.get("caffeine")) or (spec["drowsy"] and m.get("drowsy")) or has(m, *spec["tags"])
            or any(i in m.get("ingredients", "") for i in spec["ing"]))


def detect_foods(q):
    found = []
    for key, (_, _, _, kws, _, _) in FOODS.items():
        text = q.replace("광귤", "") if key == "citrus" else q
        pos = [text.find(k) for k in kws if k in text]
        if pos and (key != "alcohol" or ALCOHOL_RE.search(q)):
            found.append((min(pos), key))
    return [k for _, k in sorted(found)]


def unknown_food(q):
    m = FOOD_Q_RE.search(q)
    if not m:
        return None
    w = re.sub(r"(이랑|하고|을|를|은|는|도|랑|와|과)$", "", m.group(1)) or m.group(1)
    return None if w in NOT_FOOD or any(w in d["name"] for d in catalog()[0]) else w


def db_mention(m, words):
    for label, t in [("기피 음식", ", ".join(m.get("avoid_foods") or [])), ("상호작용", m.get("intrc", "")),
                     ("주의사항", m.get("caution", "")), ("경고", m.get("atpn_warn", ""))]:
        for w in words:
            i = t.find(w) if len(w) >= 2 else -1
            if i >= 0:
                return label, t[max(0, i - 25): i + 55].strip(" ,.")
    return None


def analyze_food(key, meds, q=""):
    label, emoji, props, kws, dbw, general = FOODS[key] if key in FOODS else (key, "🍽", [], [key], [key], "앱 음식 DB에 없는 항목이라 등록 약 문구와 알레르기만 확인했어요.")
    lines, tips, touched = [], [], set()
    for prop, spec, lv, title, msg, tip in FOOD_RULES:
        hit = [m for m in meds if prop in props and match_rule(m, spec)]
        if hit:
            lines.append((lv, f"{LV_ICON[lv]} **{title}** — " + msg.format(meds=nm(hit))))
            tips += [f"{tip} ({plain(hit)})"] if tip else []
            touched |= {m["id"] for m in hit}
    for m in meds:
        if m["id"] in touched:
            continue
        mention = db_mention(m, dbw + kws[:4])
        if mention:
            lines.append((2, f"🟠 **{m['name']}의 {mention[0]}** — “{mention[1]}…” 문구가 있어요. 시간 간격을 약사에게 확인하세요."))
            touched.add(m["id"])
    free = [m for m in meds if m["id"] not in touched]
    if free and (len(free) < len(meds) or key not in FOODS):
        lines.append((1, f"🟢 **{plain(free)}** — 이 음식과 알려진 주의 조합이 없어 따로 간격을 둘 필요는 없어요."))
    if key == "grapefruit" and not any(lv == 3 for lv, _ in lines):
        lines.append((1, "ℹ️ 등록 약 중 자몽과의 대표적 상호작용 성분(스타틴·일부 혈압약)은 없어요. 등록하지 않은 처방약이 있다면 확인하세요."))
    if "acidic" in props and any(w in q for w in ["속쓰림", "속이 쓰", "역류", "위염"]):
        lines.append((2, "🟠 **속쓰림이 있다고 하셨어요** — 산성 음식은 공복에 먹으면 증상을 키울 수 있어 식후 소량으로 드세요."))
    alg = food_allergy_hits(" ".join(kws) + " " + label)
    level = max([lv for lv, _ in lines] or [1])
    level = 3 if alg else max(level, 2) if key == "alcohol" else level
    lines.sort(key=lambda x: -x[0])
    return {"key": key, "label": label, "emoji": emoji, "general": general, "lines": [t for _, t in lines], "tips": uniq(tips)[:5],
            "level": level, "allergy": alg, "verdict": f"{LV_ICON.get(level, '🟢') if level >= 2 else '🟢'} {VERDICT[level]}"}


def food_results(q, meds):
    keys = detect_foods(q)
    if not keys and unknown_food(q):
        keys = [unknown_food(q)]
    return [analyze_food(k, meds, q) for k in keys]


def food_answer_md(r):
    out = [f"### {r['emoji']} {r['label']} — {r['verdict']}"]
    if r["allergy"]:
        out.append(f"🚫 **등록한 음식 알레르기와 관련돼요**: {', '.join(alg_str(a) for a in r['allergy'])} → 섭취하지 말고, "
                   "두드러기·호흡곤란·부종이 있으면 즉시 119 또는 응급실로 가세요.")
    out.append(f"📌 {r['general']}")
    out.append("**등록 약 기준 근거**\n\n" + "\n\n".join(r["lines"]) if r["lines"] else "🟢 등록 약 중 알려진 주의 조합은 발견되지 않았어요.")
    if r["tips"]:
        out.append("**⏱ 실천 팁**\n" + "\n".join(f"- {t}" for t in r["tips"]))
    return "\n\n".join(out)


# ---------------- 규칙 기반 상담 ----------------
TOPICS = {  # 주제: (키워드, 제목, 답변 함수)
    "driving": (["운전", "졸려", "졸음", "졸리"], "🚗 졸음·운전", lambda meds: [
        f"🟠 졸음 유발 약: {nm([m for m in meds if m.get('drowsy')])}. 졸리면 운전·기계 조작을 하지 마세요." if any(m.get("drowsy") for m in meds)
        else "🟢 등록 약 중 졸음 유발로 표시된 약은 없어요."]),
    "duplicate": (["중복", "겹치", "같은 성분", "병용"], "🔁 성분 중복·상호작용", lambda meds: all_checks(meds) or ["🟢 주의할 조합이 발견되지 않았어요."]),
    "allergy": (["알레르", "알러지"], "🩹 알레르기", lambda meds: [f"📋 등록: {', '.join(alg_str(a) for a in ss.allergies) or '없음'}"] +
                [f"🔴 **{a}** ↔ **{m}**: {n}" for a, m, n in allergy_conflicts(meds)] + ["대체 약은 성분·교차반응을 전문가가 검토해야 해요."]),
    "food_guide": (["궁합", "피해야 할 음식", "함께 먹으면 좋", "음식 추천"], "🍽 음식 궁합", lambda meds: [
        f"**{m['name']}** — 👍 {', '.join(filter_foods(m['good_foods'])[0]) or '-'} / ⚠️ {', '.join(m['avoid_foods']) or '-'}" for m in meds]),
    "schedule": (["시간표", "복용 시간", "몇 시", "언제 먹"], "⏰ 복용 시간표", lambda meds: [f"• {m['name']}: {', '.join(m['times'])}" for m in meds] +
                 all_checks(meds) + ["복용 시간 변경은 처방 지시·약사 확인이 우선이에요."]),
    "visit": (["진료", "물어볼", "질문 리스트"], "📝 진료 준비", lambda meds: ["아래 **진료 준비 도우미**에서 질문 리스트·대본을 만들 수 있어요."]),
}


def detect_symptoms(text):
    return [s for s, (kws, _, _) in SYMPTOMS.items() if any(k in (text or "") for k in kws)]


def safe_answer(question):
    meds, q = ss.meds, question.lower()
    foods, topics, syms = food_results(q, meds), [k for k, v in TOPICS.items() if any(w in q for w in v[0])], detect_symptoms(q)
    summary = " · ".join(m["name"] + "(" + short(m["ingredients"], 22) + ")" for m in meds) or "등록된 약 없음"
    parts = [f"📋 **등록 약 기준** — {summary}"] if foods or topics or syms else []
    parts += [food_answer_md(r) for r in foods]
    parts += [f"**{TOPICS[t][1]}**\n\n" + "\n\n".join(TOPICS[t][2](meds)) for t in topics]
    for s in syms:
        rel = pick(meds, *SYMPTOMS[s][1])
        parts.append(f"**🩺 {s}** — " + (f"{nm(rel)}과(와) 관련될 수 있어요. " if rel else "") +
                     "시작 시점·복용 약·지속 시간을 기록해 의사·약사와 상의하세요. 임의로 중단하지 마세요.")
    if not parts:
        parts.append("\"귤 먹어도 돼?\", \"약 먹고 커피 마셔도 돼?\", \"성분 중복 있어?\", \"속쓰림이 있어요\"처럼 물어보시면 "
                     "등록 약 성분·e약은요 정보 기준으로 안내해 드려요.")
    if syms or any(w in q for w in RED_FLAGS):
        parts.append("🚨 호흡곤란, 입술·혀·얼굴 부종, 의식 저하, 심한 흉통이 있으면 즉시 119 또는 응급실로 가세요.")
    parts += [x for x in [allergy_notice(), "※ 시연용 안내이며 진단·처방이 아닙니다. 복용 중단·변경·간격 조정은 의사·약사와 상의하세요."] if x]
    return "\n\n".join(parts)


# ---------------- LLM (Gemini / OpenAI) + 자동 폴백 ----------------
class LLMError(Exception):
    def __init__(self, msg, kind="error"):
        super().__init__(msg)
        self.kind = kind


PII = [(re.compile(r"\b\d{6}[-\s]?[1-4]\d{6}\b"), "[주민번호 제거]"), (re.compile(r"\b0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}\b"), "[전화번호 제거]"),
       (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[이메일 제거]")]


def mask_pii(text):
    n = 0
    for pat, rep in PII:
        text, k = pat.subn(rep, text)
        n += k
    return text, n > 0


def model_name(pid):
    s = ss.settings
    m = s.get(f"model_{pid}", "")
    return (s.get(f"custom_{pid}", "") if m == "직접 입력" else m).strip()


def llm_config():
    s = ss.settings
    pid, envs, _, _ = PROVIDERS[s["provider"]]
    key, origin = resolve_key(envs, s.get(f"api_key_{pid}", ""))  # 내 키(BYOK) > 공용 서버 키 > 없음
    limit = config.shared_llm_limit()
    model = model_name(pid) if pid != "off" else ""
    reason = ("AI 제공자가 꺼져 있어요." if pid == "off" else "개인정보 안내 확인이 필요해요." if not s["consent"]
              else "API 키가 없어요(공용 키 미설정)." if not key else "모델명을 입력해 주세요." if not model
              else f"공용 AI 무료 한도({limit}회)를 모두 썼어요. 내 API 키를 입력하면 계속 쓸 수 있어요."
              if origin == config.SERVER and limit and ss.llm_shared_calls >= limit
              else f"한도 초과로 {int(ss.llm_cooldown_until - time.time())}초 대기 중" if ss.llm_cooldown_until > time.time() else "")
    return (None, reason) if reason else ({"pid": pid, "model": model, "key": key, "origin": origin}, "")


def build_context(question="", meds=None):
    meds = ss.meds if meds is None else meds
    L = [f"[현재] {app_now():%Y-%m-%d %H:%M}", "[등록된 약·영양제]"] + (["- 없음"] if not meds else [])
    for i, m in enumerate(meds, 1):
        L.append(f"{i}. {m['name']} [{m['category']}·{m.get('company') or '-'}·{m.get('source')}] 성분: {m['ingredients']} | "
                 f"복용: {', '.join(t + ('(완료)' if d else '(미완료)') for t, d in zip(m['times'], m['done']))} | 잔여 {remaining(m)} | "
                 f"졸음 {'예' if m.get('drowsy') else '아니오'} | 카페인 {'예' if m.get('caffeine') else '아니오'} | "
                 f"좋은 음식: {', '.join(m['good_foods']) or '-'} | 기피: {', '.join(m['avoid_foods']) or '-'}")
        L += [f"   - {lab}: {short(m.get(k), 150) or '-'}" for k, lab in [("effect", "효능"), ("usage", "사용법"), ("atpn_warn", "경고"),
                                                                    ("caution", "주의사항"), ("intrc", "상호작용"), ("side_effects", "부작용")]]
    L.append("[성분 중복·상호작용] " + (" / ".join(re.sub(r"[*🔴🟠]", "", c) for c in all_checks(meds)) or "없음"))
    L.append("[알레르기] " + (", ".join(f"[{a['kind']}] {alg_str(a)}" for a in ss.allergies) or "없음"))
    L.append("[알레르기-약 충돌] " + (" / ".join(f"{a}↔{m}: {n}" for a, m, n in allergy_conflicts(meds)) or "없음"))
    for r in food_results(question.lower(), meds):
        L += [f"[앱 음식 규칙 분석: {r['label']}] 결론 {r['verdict']} / {r['general']}"] + [f"- {re.sub(r'[*]', '', t)}" for t in r["lines"]]
        L += [f"- 팁: {t}" for t in r["tips"]] + ([f"- 음식 알레르기 겹침: {', '.join(a['name'] for a in r['allergy'])}"] if r["allergy"] else [])
    for d in [d for d in catalog()[0] if len(d["name"].split("정")[0]) >= 3 and d["name"].split("정")[0] in question and d["name"] not in plain(meds)][:3]:
        L.append(f"[질문에 언급된 DB 약품] {d['name']} 성분 {d['ingredients']} / 상호작용 {short(d['intrc'], 120)} / 주의 {short(d['caution'], 100)}")
    L.append(f"[처방 병원] {ss.hospital['name']} (전화번호는 전달하지 않음)")
    return "\n".join(L)


def call_llm(cfg, system, messages):
    ss.llm_calls += 1
    if cfg.get("origin") == config.SERVER:
        ss.llm_shared_calls += 1  # 공용 키 사용량만 따로 센다(내 키는 한도 없음)
    if cfg["pid"] == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model'].replace('models/', '')}:generateContent"
        payload = {"systemInstruction": {"parts": [{"text": system}]}, "generationConfig": {"temperature": 0.3, "maxOutputTokens": 2048},
                   "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in messages]}
        headers = {"x-goog-api-key": cfg["key"]}
    else:
        url, headers = "https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {cfg['key']}"}
        payload = {"model": cfg["model"], "messages": [{"role": "system", "content": system}] + messages}
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=40)
    except requests.exceptions.RequestException:
        raise LLMError("AI 서버에 연결하지 못했어요.")
    if r.status_code == 429:
        ss.llm_cooldown_until = time.time() + 60
        raise LLMError("호출 한도를 초과했어요.")
    if r.status_code != 200:
        raise LLMError({401: "API 키 오류", 403: "API 키 권한 오류", 404: "모델명을 찾을 수 없어요"}.get(r.status_code, f"AI 오류(HTTP {r.status_code})"))
    try:
        data = r.json()
        text = ("".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
                if cfg["pid"] == "gemini" else data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        text = ""
    if not (text or "").strip():
        raise LLMError("AI가 빈 응답을 보냈어요.")
    return text.strip()


def answer(question):
    """LLM 시도 → 키 없음·오류·한도 초과 시 규칙 기반 폴백. 알레르기 안내는 어느 경로든 포함."""
    if any(w in question for w in EMERGENCY_WORDS):
        return EMERGENCY_NOTICE + safe_answer(question), "응급 안내 · 규칙 기반"
    cfg, reason = llm_config()
    if not cfg:
        return safe_answer(question), f"규칙 기반 · {reason}"
    try:
        hist = [{"role": m["role"], "content": m["content"][:1500]} for m in ss.chat_history[1:]][-6:]
        hist = hist[next((i for i, m in enumerate(hist) if m["role"] == "user"), len(hist)):]
        text = call_llm(cfg, SYSTEM_PROMPT + "\n\n[사용자 컨텍스트]\n" + build_context(question), hist + [{"role": "user", "content": question}])
        return "\n\n".join(x for x in [text, allergy_notice()] if x) + DISCLAIMER, f"{ss.settings['provider']} · {cfg['model']}"
    except LLMError as e:
        return f"⚠️ {e} 규칙 기반 답변으로 대신해요.\n\n" + safe_answer(question), "규칙 기반 폴백"


def handle_question(raw):
    q, masked = mask_pii((raw or "").strip())
    if q:
        with st.spinner("등록 약·e약은요 정보·알레르기를 확인하는 중..."):
            text, source = answer(q)
        ss.chat_history += [{"role": "user", "content": q},
                            {"role": "assistant", "content": ("🔒 개인정보로 보이는 부분은 가렸어요.\n\n" if masked else "") + text, "source": source}]


# ---------------- 진료 준비 ----------------
def visit_plan(symptoms, free_text, meds, onset, course):
    free_text = mask_pii(free_text or "")[0]
    qs, checks = [], []
    for s in symptoms:
        rel = pick(meds, *SYMPTOMS[s][1])
        qs.append(f"{plain(rel)}이(가) {s} 증상과 관련 있을 수 있나요?" if rel else f"복용 중인 약과 {s} 증상이 관련 있을 가능성이 있나요?")
        checks += SYMPTOMS[s][2]
    qs += [COURSES[course]] + [c.split("—")[0].replace("*", "").strip(" 🔴🟠") + " 조합은 어떻게 복용하면 되나요?" for c in all_checks(meds)[:2]]
    if ss.allergies:
        qs.insert(0, f"등록한 알레르기({', '.join(a['name'] for a in ss.allergies)})와 지금 약·새로 처방될 약 사이에 주의할 점이 있나요?")
        checks.append(f"알레르기({', '.join(alg_str(a) for a in ss.allergies)})와 처방·조제 약의 교차반응 확인 요청")
    qs += ["어떤 증상이 나타나면 바로 진료나 응급실을 이용해야 하나요?", "약 조정이 필요하면 선생님 판단에 따르겠습니다(임의로 중단하지 않을게요)."]
    checks += ["복용 중인 약·영양제 전체 목록 점검"]
    script = [f"안녕하세요. {onset} {'·'.join(symptoms) or '불편한'} 증상이 있어서 왔습니다.",
              "현재 복용 약은 " + ("; ".join(f"{m['name']}({m['ingredients']}) {'·'.join(m['times'])}" for m in meds) or "없습니다") + "."]
    if ss.allergies:
        script.append(f"알레르기는 {', '.join(alg_str(a) for a in ss.allergies)} 이력이 있으니 처방 전에 꼭 확인 부탁드립니다.")
    if free_text.strip():
        script.append(f"추가로 말씀드리면, \"{free_text.strip()}\"")
    plan = {"symptoms": symptoms, "questions": uniq(qs)[:10], "checks": uniq(checks)[:8], "script": "\n\n".join(script),
            "alert": "발진/가려움" in symptoms or any(w in free_text for w in RED_FLAGS), "source": "규칙 기반"}
    cfg, _ = llm_config()
    if cfg:
        try:
            text = call_llm(cfg, SYSTEM_PROMPT + "\n\n[사용자 컨텍스트]\n" + build_context(meds=meds), [{"role": "user", "content":
                            "아래 입력으로 진료 준비 자료를 만들어줘. 마커 줄 ===질문=== / ===확인검사=== / ===대본=== 을 그대로 쓰고, 질문 6~9개, "
                            "확인 항목 4~7개('~가 필요한지 문의' 형태), 1인칭 존댓말 대본 6~10문장(알레르기 포함).\n"
                            f"증상: {', '.join(symptoms) or '없음'} / 자유 입력: {free_text or '없음'} / 시작: {onset} / 경과: {course}"}])
            m = re.search(r"===\s*질문\s*===(.*?)===\s*확인검사\s*===(.*?)===\s*대본\s*===(.*)", text, re.S)
            items = [[re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", x).replace("**", "").strip() for x in g.splitlines() if x.strip()] for g in m.groups()[:2]]
            plan.update(questions=items[0][:10], checks=items[1][:8] + checks[-2:], script=m.group(3).strip(), source=f"{ss.settings['provider']} · {cfg['model']}")
        except (LLMError, AttributeError, TypeError):
            plan["source"] = "규칙 기반(AI 응답을 쓰지 못해 대체)"
    return plan


def plan_text(plan):
    return "\n".join([f"[진료 준비 요약] {app_now():%Y-%m-%d}", f"증상: {', '.join(plan['symptoms']) or '직접 입력'}", "", "■ 질문"] +
                     [f"{i}. {q}" for i, q in enumerate(plan["questions"], 1)] + ["", "■ 확인·검사 문의"] + [f"- {c}" for c in plan["checks"]] +
                     ["", "■ 의료진용 대본", plan["script"], "", "※ 시연용 참고 자료이며 진단·처방이 아닙니다."])


# ---------------- 병원 메모 · 약국 ----------------
def hospital_memo(include_meds=True):
    h = ss.hospital
    out = [f"[알레르기·복용약 전달 메모] {app_now():%Y-%m-%d}", f"수신: {h['name']} ({h['memo']})", "", "■ 알레르기 이력"]
    out += [f"- [{a['kind']}] {a['name']} / 반응: {a.get('reaction') or '미기재'} / 정도: {a.get('severity') or '-'}" +
            (f" / 메모: {a['memo']}" if a.get("memo") else "") for a in ss.allergies] or ["- 등록된 알레르기 없음"]
    if any(is_severe(a) for a in ss.allergies):
        out.append("  ※ 호흡곤란·부종 등 심한 반응 이력 있음 — 처방·조제 시 특별히 확인 부탁드립니다.")
    if include_meds:
        out += ["", "■ 복용 중인 약·영양제"] + ([f"- {m['name']} / 성분: {m['ingredients']} / 복용: {', '.join(m['times'])}" for m in ss.meds] or ["- 없음"])
        out += ["", "■ 앱 참고사항(판단은 의료진)"] + [f"- {a} ↔ {m}: {n}" for a, m, n in allergy_conflicts(ss.meds)] + \
               [f"- {re.sub(r'[*🔴🟠]', '', c).strip()}" for c in all_checks(ss.meds)]
    return "\n".join(out + ["", "■ 요청: 처방·조제 전 알레르기 이력과 교차반응을 확인해 주세요.", "※ 환자가 직접 입력한 시연용 자료입니다."])


def pharmacy_rows(entry):
    lo, hi = entry["price"]
    rows = [(name, dist, int(round((lo + (hi - lo) * f) / 100)) * 100, phone,
             ["재고 있음", "소량 남음", "전화 확인"][min(2, zlib.crc32((name + entry["name"]).encode()) % 10 // 4)])
            for name, dist, f, phone in PHARMACIES]
    return sorted(rows, key=lambda r: r[2])


def substitutes(entry):
    keys = {k for k, _ in split_ingredients(entry["ingredients"]) if k not in ("비타민",)}
    same = [d for d in catalog()[0] if d["name"] != entry["name"] and keys & {k for k, _ in split_ingredients(d["ingredients"])}]
    similar = [d for d in catalog()[0] if d["name"] != entry["name"] and d not in same and d["category"] == entry["category"]
               and set(d["tags"]) & set(entry["tags"])]
    return same[:5], similar[:4]
