"""OCR 글자 → 약품 후보 매칭. Streamlit 비의존. 카탈로그(dict 목록)를 인자로 받는다.

점수(0~100, 합산 후 100에서 자름)
- 제품명 일치(정규화 후 포함): 100 / 제품명 앞부분 일치(예: '타이레놀'): 85
- 별칭 일치: 90 / 글자 유사도(오탈자 허용, 0.75 이상): 최대 70
- 성분 포함: 성분 하나당 25점(최대 50)
- 각인·색·모양 힌트 일치: 항목당 15점
25점 미만은 버리고, 점수 순으로 limit개만 돌려준다. 결과는 '후보'이며 확정이 아니다.
"""
import difflib
import re

from drug_aliases import ALIASES

NOISE = ("밀리그람", "밀리그램", "mcg", "mg", "내복액", "연질캡슐", "캡슐", "서방정", "시럽", "정")
SALT_SUFFIX = re.compile(r"(염산염|말레산염|무수물|수화물|나트륨|칼슘|브롬화수소산염|베실산염)$")
MIN_SCORE = 25
FUZZY_MIN = 0.75


def norm(s):
    s = str(s or "").lower()
    for w in sorted(NOISE, key=len, reverse=True):
        s = s.replace(w.lower(), "")
    return re.sub(r"[\s()\[\]·\-_/,.:+*]", "", s)


def base_name(name):
    """'타이레놀정500mg' → '타이레놀'. 용량이 시작되기 전까지가 제품 앞부분."""
    return re.split(r"\d", norm(name))[0]


def ingredient_keys(text):
    out = []
    for part in re.split(r"[,/+·]", re.sub(r"\(.*?\)", "", str(text or ""))):
        part = re.sub(r"\s*등.*$", "", part).strip()
        if not part or "미제공" in part or "확인" in part:
            continue
        key = SALT_SUFFIX.sub("", norm(part))
        if len(key) >= 2 and key not in out:
            out.append(key)
    return out


def _tokens(text):
    return [t for t in (norm(x) for x in re.findall(r"[가-힣A-Za-z0-9]+", str(text or ""))) if len(t) >= 2]


def level_of(score):
    return "높음" if score >= 80 else "보통" if score >= 50 else "낮음"


def score_candidates(ocr_text, catalog, ocr_hints=None, limit=5, aliases=ALIASES):
    text = norm(ocr_text)
    if not text:
        return []
    tokens = _tokens(ocr_text)
    nums = set(re.findall(r"\d+", str(ocr_text or "")))
    hints = {k: norm(v) for k, v in (ocr_hints or {}).items() if v}
    out = []
    for item in catalog:
        name = item.get("name", "")
        if not name:
            continue
        full, base = norm(name), base_name(name)
        api_q = norm(item.get("api_query") or "")
        info = aliases.get(name, {})
        reasons, name_score, ingr_score, hint_score = [], 0, 0, 0

        if (full and full in text) or (api_q and api_q in text):
            name_score, reasons = 100, ["제품명 일치"]
        elif len(base) >= 2 and base in text:
            name_score, reasons = 85, [f"제품명 '{base}' 일치"]
        else:
            alias = next((a for a in info.get("aliases", []) if len(norm(a)) >= 2 and norm(a) in text), None)
            if alias:
                name_score, reasons = 90, [f"별칭 '{alias}' 일치"]
            elif len(base) >= 3:
                ratio = max((difflib.SequenceMatcher(None, t, base).ratio() for t in tokens), default=0.0)
                if ratio >= FUZZY_MIN:
                    name_score, reasons = round(70 * ratio), [f"글자 유사도 {ratio:.2f} (오탈자 가능)"]

        hit = [k for k in ingredient_keys(item.get("ingredients", "")) if k in text]
        if hit:
            ingr_score = min(50, 25 * len(hit))
            reasons.append("성분 " + ", ".join(f"'{h}'" for h in hit[:3]) + " 포함")

        for field, label in (("imprint", "각인"), ("color", "색"), ("shape", "모양")):
            want = norm(info.get(field, ""))
            if want and hints.get(field) and (want in hints[field] or hints[field] in want):
                hint_score += 15
                reasons.append(f"{label} 힌트 일치")

        strength = [d for d in re.findall(r"\d+", name) if len(d) >= 2]  # 용량 숫자(500, 10 등). 한 자리(8시간 등)는 제외
        dose_score = 0
        if name_score and strength and any(d in nums for d in strength):
            dose_score = 10
            reasons.append(f"용량 {strength[0]} 일치")

        total = min(100, name_score + ingr_score + hint_score + dose_score)
        if total < MIN_SCORE:
            continue
        level = level_of(total)
        if name_score < 85 and level == "높음":  # 정확한 제품명이 없으면(오탈자·별칭) '높음'까지 주지 않는다
            level = "보통"
        out.append({"name": name, "score": total, "level": level, "reasons": reasons, "item": item,
                    "name_score": name_score})
    # 동점(상한 100)이면 제품명이 더 정확하게 맞은 쪽을 앞에 둔다
    out.sort(key=lambda c: (-c["score"], -c["name_score"], c["name"]))
    return out[:limit]


def make_manual_entry(name):
    """카탈로그에 없는 약을 직접 추가할 때 쓰는 최소 항목. 효능·주의 정보는 비워 두고 라벨 확인을 안내한다."""
    return {"name": (name or "").strip(), "company": "직접 입력", "category": "기타 의약품",
            "ingredients": "성분 정보 미제공 - 제품 라벨·허가정보 확인 필요", "effect": "", "usage": "",
            "atpn_warn": "", "caution": "", "intrc": "", "side_effects": "", "deposit": "", "tags": [],
            "good_foods": [], "avoid_foods": [], "drowsy": False, "caffeine": False, "image": "", "item_seq": "",
            "source": "직접 입력", "price": (3000, 8000), "default_times": ["08:00"]}
