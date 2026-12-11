"""임무 엔진 공용 부분과 데모 엔진.

BaseEngine: 임무 접수(백그라운드 실행), 사무실 이벤트 발행 도우미.
DemoEngine: 비용 없이 미리 짜인 시나리오를 재생합니다(화면 확인용).
실제 엔진은 cli_engine.py (Claude Code CLI 로그인 사용).
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path

from .bus import OfficeBus
from .config import AGENCIES, CHIEF_NAME, OUTPUTS_DIR

TOOL_LABELS = {
    "web_search": "🔎 웹 검색 중",
    "web_fetch": "🌐 자료 읽는 중",
    "write": "📝 문서 작성 중",
    "edit": "✏️ 문서 수정 중",
    "read": "📖 자료 검토 중",
    "glob": "🗂️ 파일 찾는 중",
    "grep": "🔍 내용 찾는 중",
    "bash": "⚙️ 코드 실행 중",
}


def display_name(key: str | None, fallback: str = "") -> str:
    if key == "chief":
        return CHIEF_NAME
    if key in AGENCIES:
        return AGENCIES[key]["name"]
    return fallback or "직원"


def text_of(content) -> str:
    """이벤트 content(블록 리스트 또는 문자열)에서 글자만 뽑습니다."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        text = getattr(block, "text", None)
        if text is None and isinstance(block, dict):
            text = block.get("text")
        if text:
            parts.append(text)
    return "\n".join(parts)


def short(text: str, n: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def mission_folder(text: str) -> Path:
    slug = re.sub(r"[^\w가-힣]+", "_", text)[:30].strip("_") or "임무"
    folder = OUTPUTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class BaseEngine:
    def __init__(self, bus: OfficeBus):
        self.bus = bus
        self._busy = threading.Lock()

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def submit(self, text: str) -> bool:
        """임무를 백그라운드로 시작합니다. 이미 진행 중이면 False."""
        if not self._busy.acquire(blocking=False):
            return False

        def work():
            try:
                self.run_mission(text)
            except Exception as exc:  # 화면과 터미널에 오류를 알립니다
                self.bus.publish("error", text=f"임무 실행 중 오류: {exc}")
            finally:
                self.bus.publish("idle")
                self._busy.release()

        threading.Thread(target=work, daemon=True).start()
        return True

    def reset(self) -> None:
        pass

    def run_mission(self, text: str) -> None:
        raise NotImplementedError

    def _emit_tool(self, who: str | None, tool: str, fallback_name: str = "") -> None:
        label = TOOL_LABELS.get(tool, f"🛠️ {tool}")
        self.bus.publish("tool", who=who, who_name=display_name(who, fallback_name), tool=tool, label=label)

    def _publish_done(self, folder: Path, saved: list[Path]) -> None:
        self.bus.publish("done", folder=str(folder), count=len(saved), files=[
            {"name": p.relative_to(folder).as_posix(), "url": "/outputs/" + p.relative_to(OUTPUTS_DIR).as_posix()}
            for p in saved])


class DemoEngine(BaseEngine):
    """API 호출 없이 사무실 화면을 시연합니다."""

    def __init__(self, bus: OfficeBus, speed: float = 1.0):
        super().__init__(bus)
        self.speed = speed

    def reset(self) -> None:
        self.bus.publish("info", text="(데모) 새 세션")

    def _wait(self, sec: float) -> None:
        time.sleep(sec / self.speed)

    def run_mission(self, text: str) -> None:
        p = self.bus.publish
        p("mission", text=text)
        self._wait(3)
        p("chief_say", text="대표님, 임무 접수했습니다. 리서치팀이 사례·일정을 조사하고, 기획팀이 기획안을, 마케팅팀이 홍보 문구를 만들겠습니다.")
        self._wait(2)
        p("assign", to="research", to_name="리서치 에이전시", text="최근 2년 지역 농산물 축제 사례와 방문객·예산 규모 조사")
        self._wait(1.5)
        p("working", who="research", who_name="리서치 에이전시")
        self._wait(1)
        self._emit_tool("research", "web_search")
        p("cost", amount="0.21")
        self._wait(3)
        self._emit_tool("research", "web_fetch")
        p("workflow", state="시작", run="wrun_demo", name="지역 축제 8곳 병렬 조사")
        for i in range(1, 5):
            p("helper_spawn", thread=f"demo_helper_{i}", name=f"조사원{i}", who="research")
            self._wait(0.4)
        self._wait(5)
        p("workflow", state="종료(completed)", run="wrun_demo", name="")
        self._emit_tool("research", "write")
        self._wait(2.5)
        p("report", **{"from": "research"}, from_name="리서치 에이전시", text="사례 8건 조사 완료 → 01_축제사례조사.md")
        self._wait(3)
        p("assign", to="planning", to_name="기획전략 에이전시", text="조사 결과를 반영해 행사 기획안(일정·예산표 포함) 작성")
        self._wait(1)
        p("assign", to="marketing", to_name="마케팅 에이전시", text="축제 홍보 문구: 인스타그램 3안, 현수막 2안, 보도자료 1건")
        self._wait(1)
        p("assign", to="dev", to_name="개발 에이전시", text="축제 참가 신청 랜딩페이지(모바일) 제작")
        self._wait(1.5)
        p("working", who="planning", who_name="기획전략 에이전시")
        p("working", who="marketing", who_name="마케팅 에이전시")
        p("working", who="dev", who_name="개발 에이전시")
        p("cost", amount="0.84")
        self._wait(2)
        self._emit_tool("planning", "read")
        self._emit_tool("marketing", "web_search")
        self._emit_tool("dev", "bash")
        self._wait(7)
        self._emit_tool("planning", "write")
        self._emit_tool("marketing", "write")
        self._emit_tool("dev", "write")
        self._wait(7)
        p("report", **{"from": "marketing"}, from_name="마케팅 에이전시", text="홍보 문구 시안 완료 → 03_홍보문구.md")
        self._wait(2.5)
        p("report", **{"from": "dev"}, from_name="개발 에이전시", text="신청 페이지 완료 → 04_참가신청페이지.html")
        self._wait(2.5)
        p("report", **{"from": "planning"}, from_name="기획전략 에이전시", text="기획안 완료 → 02_행사기획안.md")
        p("cost", amount="1.47")
        self._wait(3)
        self._emit_tool("chief", "write")
        self._wait(2.5)
        p("chief_say", text="대표님, 보고드립니다.\n· 한 줄 요약: 축제 기획안·홍보문구·신청페이지 준비 완료\n· 확인 필요: 행사장 대관 가능 날짜, 예산 상한")
        folder = mission_folder("데모_" + text)
        samples = {
            "00_비서실장_종합보고.md": "# 종합 보고 (데모)\n\n실제 실행에서는 비서실장이 쓴 보고서가 여기에 저장됩니다.\n",
            "02_행사기획안.md": "# 행사 기획안 (데모 예시)\n\n| 항목 | 금액 |\n|---|---|\n| 무대·음향 | 0원 (데모) |\n",
        }
        saved = []
        for name, body in samples.items():
            path = folder / name
            path.write_text(body, encoding="utf-8")
            saved.append(path)
        self._wait(1)
        self._publish_done(folder, saved)
