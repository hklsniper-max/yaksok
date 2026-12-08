"""촬영 이미지 → 글자·약품 정보 추출. Streamlit에 의존하지 않는 순수 모듈(단위 테스트 가능).

판독 우선순위
  1) Vision LLM: Gemini 또는 OpenAI 키가 있고, 사용자가 동의했을 때만 이미지를 보낸다.
  2) 로컬 OCR: pytesseract 패키지와 tesseract 실행 파일이 모두 있을 때.
  3) 둘 다 없음 → ok=False. 화면은 '글자 직접 입력'과 '샘플'로 폴백한다.

모든 공개 함수는 같은 모양의 결과 dict를 돌려준다:
  {"ok", "source", "message", "raw_text", "products", "ingredients", "imprint", "color", "shape"}
API 키는 결과·예외 메시지·로그 어디에도 넣지 않는다(Gemini 키는 URL이 아니라 헤더로 보낸다).
"""
import base64
import io
import json
import re
import shutil

import requests

SOURCE_LABEL = {"vision_llm": "AI 판독", "tesseract": "로컬 OCR", "manual": "직접 입력", "sample": "샘플", "none": "판독 불가"}
VISION_PROVIDERS = ("gemini", "openai")
DEFAULT_MODEL = {"gemini": "gemini-flash-lite-latest", "openai": "gpt-4o-mini"}
TIMEOUT = 30
MAX_RAW = 2000

VISION_PROMPT = (
    "당신은 한국 의약품·건강기능식품 포장을 읽는 도우미입니다. 첨부 사진에서 실제로 보이는 글자만 근거로, "
    "아래 키를 가진 JSON 객체 하나만 출력하세요. 설명·머리말·마크다운 코드블록은 넣지 마세요.\n"
    "키: raw_text(보이는 글자 전체, 줄바꿈은 공백), products(제품명 목록), ingredients(성분명 목록), "
    "imprint(알약 각인 글자, 없으면 \"\"), color(알약 색, 없으면 \"\"), shape(알약 모양, 없으면 \"\"), "
    "confidence(0~1 숫자).\n"
    "글자가 보이지 않으면 빈 값을 넣으세요. 추측으로 제품명을 지어내지 마세요. "
    "사람 이름·주민등록번호·전화번호·처방 정보는 결과에서 제외하세요."
)


class VisionError(Exception):
    """사용자에게 그대로 보여 줘도 안전한 메시지만 담는다(키 미포함)."""


def _result(ok, source, message, raw_text="", products=None, ingredients=None, imprint="", color="", shape=""):
    return {"ok": ok, "source": source, "message": message, "raw_text": (raw_text or "")[:MAX_RAW],
            "products": list(products or []), "ingredients": list(ingredients or []),
            "imprint": imprint or "", "color": color or "", "shape": shape or ""}


# ---------------- 이미지 전처리 ----------------
def preprocess(image_bytes, max_side=1600, contrast=1.4, sharpen=True, grayscale=False):
    """EXIF 회전 → 리사이즈 → 자동 대비 → 대비 배율 → 선명화. PNG 바이트를 돌려준다. PIL 필요."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
    img = img.convert("L" if grayscale else "RGB")
    w, h = img.size
    scale = min(1.0, float(max_side) / max(w, h, 1))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    img = ImageOps.autocontrast(img)
    if contrast and abs(float(contrast) - 1.0) > 1e-6:
        img = ImageEnhance.Contrast(img).enhance(float(contrast))
    if sharpen:
        img = img.filter(ImageFilter.SHARPEN)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------- Vision LLM ----------------
def parse_vision_json(text):
    """모델 응답에서 JSON 객체를 꺼낸다. 코드펜스·앞뒤 설명이 붙어 있어도 허용한다."""
    t = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text or "", flags=re.S).strip()
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        raise VisionError("AI 응답에서 JSON을 찾지 못했어요.")
    try:
        data = json.loads(m.group(0))
    except ValueError:
        raise VisionError("AI 응답 JSON을 해석하지 못했어요.")
    if not isinstance(data, dict):
        raise VisionError("AI 응답 형식이 예상과 달라요.")
    return data


def _strs(v, limit=30):
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    return [s for s in (str(x).strip() for x in v) if s][:limit]


def from_vision(data, provider):
    raw = str(data.get("raw_text") or "").strip()
    products, ingredients = _strs(data.get("products")), _strs(data.get("ingredients"))
    label = {"gemini": "Gemini", "openai": "OpenAI"}.get(provider, "AI")
    if not (raw or products or ingredients):
        return _result(False, "vision_llm", f"{label}가 글자를 찾지 못했어요. 사진을 밝고 가까이 찍어 보세요.")
    return _result(True, "vision_llm", f"{label}가 글자를 읽었어요. 아래에서 확인하고 고쳐 주세요.",
                   raw_text=raw or " ".join(products + ingredients), products=products, ingredients=ingredients,
                   imprint=str(data.get("imprint") or "").strip()[:30], color=str(data.get("color") or "").strip()[:20],
                   shape=str(data.get("shape") or "").strip()[:20])


def _b64_png(image_png):
    return base64.b64encode(image_png).decode("ascii")


def call_gemini(image_png, api_key, model):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": VISION_PROMPT},
                                    {"inline_data": {"mime_type": "image/png", "data": _b64_png(image_png)}}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    try:
        r = requests.post(url, headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                          json=body, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise VisionError(f"Gemini 연결 실패({type(e).__name__})")  # 예외 본문은 버린다(키가 섞일 수 있어서)
    if r.status_code != 200:
        raise VisionError(f"Gemini 응답 오류 HTTP {r.status_code}")
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise VisionError("Gemini 응답 형식이 예상과 달라요.")
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict))


def call_openai(image_png, api_key, model):
    body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": VISION_PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + _b64_png(image_png)}}]}]}
    try:
        r = requests.post("https://api.openai.com/v1/chat/completions",
                          headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                          json=body, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise VisionError(f"OpenAI 연결 실패({type(e).__name__})")
    if r.status_code != 200:
        raise VisionError(f"OpenAI 응답 오류 HTTP {r.status_code}")
    try:
        return r.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise VisionError("OpenAI 응답 형식이 예상과 달라요.")


def read_vision(image_png, provider, api_key, model=""):
    if provider not in VISION_PROVIDERS or not api_key:
        raise VisionError("AI 키가 없어요.")
    model = model or DEFAULT_MODEL[provider]
    text = call_gemini(image_png, api_key, model) if provider == "gemini" else call_openai(image_png, api_key, model)
    return from_vision(parse_vision_json(text), provider)


# ---------------- 로컬 OCR (tesseract) ----------------
def local_ocr_ready():
    if shutil.which("tesseract") is None:
        return False
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return True


def read_local(image_png, langs=("kor+eng", "eng")):
    import pytesseract
    from PIL import Image

    img = Image.open(io.BytesIO(image_png))
    last_error = ""
    for lang in langs:
        try:
            text = pytesseract.image_to_string(img, lang=lang)
            if text.strip():
                return text
        except Exception as e:  # 언어팩이 없으면 다음 언어로 한 번 더 시도
            last_error = type(e).__name__
    if last_error:
        raise VisionError(f"로컬 OCR 실패({last_error}). 한국어 언어팩(kor) 설치를 확인하세요.")
    return ""


# ---------------- 통합 진입점 ----------------
def _no_ocr_message(notes):
    base = "자동 판독을 쓸 수 없어요."
    if notes:
        base += " (" + " / ".join(notes) + ")"
    return base + " 아래 칸에 라벨의 글자를 직접 적으면 후보를 찾아 드려요."


def read_image(image_png, vision=None, allow_local=True):
    """vision = {"provider", "api_key", "model"} 또는 None(동의 없음·키 없음). 가능한 가장 나은 방법을 쓴다."""
    notes = []
    if vision:
        try:
            res = read_vision(image_png, vision.get("provider"), vision.get("api_key"), vision.get("model", ""))
            if res["ok"]:
                return res
            notes.append(res["message"])
        except VisionError as e:
            notes.append(str(e))
    if allow_local and local_ocr_ready():
        try:
            text = read_local(image_png)
            if text.strip():
                return _result(True, "tesseract", "로컬 OCR로 글자를 읽었어요. 틀린 글자는 직접 고쳐 주세요.", raw_text=text)
            notes.append("로컬 OCR이 글자를 찾지 못했어요.")
        except VisionError as e:
            notes.append(str(e))
    if not vision and not local_ocr_ready():
        notes.append("AI 키나 동의가 없고, 로컬 OCR도 설치돼 있지 않아요")
    return _result(False, "none", _no_ocr_message(notes))


def manual_result(text, source="manual", message=None):
    text = (text or "").strip()
    if not text:
        return _result(False, source, "글자를 입력해 주세요.")
    return _result(True, source, message or "입력한 글자로 후보를 찾아요. 틀린 부분이 있으면 고쳐 주세요.", raw_text=text)
