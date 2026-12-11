"""로컬허브 회사 설정: 회사 소개, 부서 목록, 모델과 예산 기본값."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS_DIR = ROOT / "outputs"
STATIC_DIR = Path(__file__).resolve().parent / "static"

COMPANY_NAME = "로컬허브"

COMPANY_PROFILE = """\
로컬허브(LocalHub)는 지역을 기반으로 하는 종합 서비스 회사입니다. 사업 분야는 다섯 가지입니다.
1. 전시기획·컨벤션(MICE): 박람회·전시회·학술대회·기업 회의 기획과 운영, 부스 디자인, 참가사 모집
2. 여행사업: 지역 관광상품, 단체·기업 연수 여행, 팸투어, 체험 프로그램 기획과 판매
3. 행사기획: 지역 축제, 기념식, 기업 행사, 공공기관 행사 기획·연출·운영
4. 조경업: 공원·녹지·정원 조경 설계와 시공, 유지관리, 공공 조경 입찰
5. 공공급식: 학교·공공기관·복지시설 급식 운영, 식단 기획, 위생·안전 관리, 지역 농산물 연계

고객은 지방자치단체·공공기관·학교·기업·지역 주민입니다. 공공 입찰(나라장터 등)과 지역 네트워크가 중요합니다.
모든 결과물은 한국어로, 대표가 바로 읽고 쓸 수 있는 실무 문서 형태로 작성합니다."""

# 부서 정의. key는 화면(사무실)과 코드에서 쓰는 고유 이름입니다.
AGENCIES = {
    "research": {"name": "리서치 에이전시", "emoji": "🔎"},
    "marketing": {"name": "마케팅 에이전시", "emoji": "📣"},
    "dev": {"name": "개발 에이전시", "emoji": "💻"},
    "planning": {"name": "기획전략 에이전시", "emoji": "🗂️"},
}
CHIEF_NAME = "비서실장"

# 세션 1개(임무 1건과 후속 지시)의 비용 상한, 달러 단위
DEFAULT_BUDGET_USD = 10.0

# ---- 모델과 도구 ----
# 'opus' / 'sonnet' 같은 별칭은 CLI가 로그인한 계정에서 쓸 수 있는 최신 모델로 바꿔 줍니다.
CHIEF_CLI_MODEL = "opus"
AGENCY_CLI_MODEL = "sonnet"
CHIEF_CLI_TOOLS = ["Agent", "Read", "Write", "Glob", "Grep"]
AGENCY_CLI_TOOLS = {
    "research": ["WebSearch", "WebFetch", "Read", "Write", "Glob", "Grep"],
    "marketing": ["WebSearch", "WebFetch", "Read", "Write", "Glob"],
    "dev": ["WebSearch", "WebFetch", "Read", "Write", "Edit", "Glob", "Grep", "Bash"],
    "planning": ["WebSearch", "WebFetch", "Read", "Write", "Glob", "Grep"],
}


def agency_key_from_name(name: str | None) -> str | None:
    """에이전트 이름으로 부서 key를 찾습니다. 비서실장이면 'chief'."""
    if not name:
        return None
    if CHIEF_NAME in name:
        return "chief"
    for key, info in AGENCIES.items():
        if name == key or info["name"] in name or name in info["name"]:
            return key
    return None
