"""API 키 관리 — 환경변수(.env) · secrets.toml · 사용자 입력(BYOK)을 한 곳에서 처리한다. Streamlit 비의존.

우선순위(높음 → 낮음):
  1) 사용자가 직접 입력한 키(BYOK, 세션 메모리에만 존재)
  2) 서버 키: 환경변수 → .env → .streamlit/secrets.toml
  3) 없음 → 호출하는 쪽이 규칙 기반/내장 데이터로 폴백

원칙: 키 문자열은 화면·로그·캐시 파일·LLM 컨텍스트에 절대 내보내지 않는다. 이 모듈은 '출처(origin)'만 알려 준다.
"""
import os

_LOADED = False
USER, SERVER, NONE = "user", "server", ""
ORIGIN_LABEL = {USER: "내 키", SERVER: "공용(서버) 키", NONE: "키 없음"}


def _parse_dotenv(path):
    """python-dotenv가 없을 때 쓰는 최소 .env 파서(KEY=VALUE, # 주석, 따옴표 제거). 이미 있는 환경변수는 덮어쓰지 않는다."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'")
                if k and v and k not in os.environ:
                    os.environ[k] = v
    except OSError:
        pass


def load_env(base_dir=None):
    """프로세스당 한 번 .env를 읽는다(실제 환경변수가 .env보다 우선)."""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(base, ".env"), os.path.join(os.getcwd(), ".env")):
        if not os.path.exists(path):
            continue
        try:
            from dotenv import load_dotenv
            load_dotenv(path, override=False)
        except ImportError:
            _parse_dotenv(path)


def server_key(names, secrets_lookup=None):
    """서버 측 키(환경변수/.env → secrets.toml). secrets_lookup(name)은 Streamlit 쪽에서 넘겨 주는 선택 함수."""
    load_env()
    for name in names:
        val = (os.getenv(name) or "").strip()
        if not val and secrets_lookup:
            try:
                val = str(secrets_lookup(name) or "").strip()
            except Exception:
                val = ""
        if val:
            return val
    return ""


def resolve_key(names, byok="", secrets_lookup=None):
    """(키, 출처) 반환. 사용자 키(BYOK)가 있으면 항상 그것을 먼저 쓴다."""
    byok = (byok or "").strip()
    if byok:
        return byok, USER
    key = server_key(names, secrets_lookup)
    return (key, SERVER) if key else ("", NONE)


def int_env(name, default):
    load_env()
    try:
        return max(0, int(os.getenv(name, default)))
    except (TypeError, ValueError):
        return default


def shared_llm_limit():
    """공용(서버) LLM 키를 쓸 때 세션당 허용 호출 수. 0이면 무제한. 환경변수 SHARED_LLM_SESSION_LIMIT, 기본 15."""
    return int_env("SHARED_LLM_SESSION_LIMIT", 15)
