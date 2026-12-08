"""약품 별칭·식별 힌트 사전 (시연용 소규모).

- 키 = 카탈로그의 제품명(내장 DB 이름과 같아야 연결됨).
- aliases: 포장·생활에서 흔히 쓰는 줄임 이름·브랜드명. 글자 매칭의 기준이다.
- imprint / color / shape: 알약 각인·색·모양 힌트. 확실하지 않으면 비워 둔다.
  실제 값은 e약은요 낱알 정보나 제품 라벨에서 채워야 하며, 여기서 추측해 넣지 않는다.

이 사전은 '후보 추천'용이다. 같은 약이라고 확정하지 않으며, 최종 확인은 사용자가 한다.
"""

ALIASES = {
    "타이레놀정500mg": {"aliases": ["타이레놀", "타이레놀500", "Tylenol"], "imprint": "", "color": "", "shape": ""},
    "타이레놀8시간이알서방정": {"aliases": ["타이레놀8시간", "타이레놀서방"], "imprint": "", "color": "", "shape": ""},
    "지르텍정10mg": {"aliases": ["지르텍", "Zyrtec"], "imprint": "", "color": "", "shape": ""},
    "판콜에이내복액": {"aliases": ["판콜", "판콜에이"], "imprint": "", "color": "", "shape": ""},
    "훼마틴에이연질캡슐": {"aliases": ["훼마틴"], "imprint": "", "color": "", "shape": ""},
    "마그밀정500mg": {"aliases": ["마그밀"], "imprint": "", "color": "", "shape": ""},
    "게보린정": {"aliases": ["게보린"], "imprint": "", "color": "", "shape": ""},
    "펜잘큐정": {"aliases": ["펜잘"], "imprint": "", "color": "", "shape": ""},
    "사리돈에이정": {"aliases": ["사리돈"], "imprint": "", "color": "", "shape": ""},
    "이지엔6애니연질캡슐": {"aliases": ["이지엔", "이지엔6"], "imprint": "", "color": "", "shape": ""},
}
