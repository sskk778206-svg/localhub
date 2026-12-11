"""Claude Code CLI 로그인으로 로컬허브를 운영하는 엔진 (기본).

Claude Agent SDK가 내 PC의 Claude Code(`claude`)를 실행하므로, CLI에 로그인한 계정
(Pro/Max 구독 등)으로 비서실장과 에이전시들이 일합니다. API 키가 필요 없습니다.
비서실장 = 메인 에이전트, 4개 에이전시 = 서브에이전트.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

from .bus import OfficeBus
from .config import (
    AGENCIES,
    AGENCY_CLI_MODEL,
    AGENCY_CLI_TOOLS,
    CHIEF_CLI_MODEL,
    CHIEF_CLI_TOOLS,
    agency_key_from_name,
)
from .engine import BaseEngine, display_name, mission_folder, short, text_of
from .prompts import AGENCY_PROMPTS, CHIEF_SYSTEM

SUBAGENT_TOOLS = ("Agent", "Task")  # 서브에이전트를 부르는 도구 이름 (CLI 버전에 따라 다름)
CLI_TOOL_NAMES = {
    "WebSearch": "web_search", "WebFetch": "web_fetch", "Write": "write", "Edit": "edit",
    "Read": "read", "Glob": "glob", "Grep": "grep", "Bash": "bash",
}
LOGIN_HELP = "Claude Code가 설치돼 있고 로그인돼 있는지 확인하세요. 터미널에서 `claude` 를 실행해 로그인할 수 있습니다."


class CliEngine(BaseEngine):
    def __init__(self, bus: OfficeBus, budget_usd: float):
        super().__init__(bus)
        self.budget_usd = budget_usd
        self.session_id: str | None = None
        self.folder: Path | None = None
        self._reset_tracking()
        if os.environ.get("ANTHROPIC_API_KEY"):
            print("⚠️  ANTHROPIC_API_KEY 가 설정돼 있어 Claude Code 구독 대신 API 요금으로 청구될 수 있습니다. "
                  "구독으로 쓰려면 이 환경 변수를 지우고 실행하세요.")

    def _reset_tracking(self) -> None:
        self.tasks: dict[str, str] = {}        # Agent tool_use_id -> 부서 key
        self.started: set[str] = set()         # 작업 시작을 알린 tool_use_id
        self.helpers: set[str] = set()         # 회의실 임시 인력으로 표시한 tool_use_id
        self.active: dict[str, int] = {k: 0 for k in AGENCIES}

    def reset(self) -> None:
        self.session_id = None
        self.folder = None
        self._reset_tracking()
        self.bus.publish("info", text="새 세션으로 시작합니다. 다음 임무부터 비서실장이 이전 대화를 잊습니다.")

    # ---------- 옵션 ----------
    def _options(self):
        from claude_agent_sdk import AgentDefinition, ClaudeAgentOptions, HookMatcher

        agents = {
            key: AgentDefinition(
                description=f"{AGENCIES[key]['name']}: {AGENCY_PROMPTS[key]['description']}",
                prompt=AGENCY_PROMPTS[key]["system"],
                tools=AGENCY_CLI_TOOLS[key],
                model=AGENCY_CLI_MODEL,
            )
            for key in AGENCIES
        }
        all_tools = sorted({t for tools in AGENCY_CLI_TOOLS.values() for t in tools} | set(CHIEF_CLI_TOOLS))
        agency_list = ", ".join(f"{k}({v['name']})" for k, v in AGENCIES.items())

        async def guard(hook_input, tool_use_id, context):
            # 비서실장(메인 스레드)은 직접 조사·코딩하지 않고 부서에 맡깁니다.
            if hook_input.get("agent_id"):
                return {}
            tool = hook_input.get("tool_name", "")
            if tool in SUBAGENT_TOOLS:
                kind = (hook_input.get("tool_input") or {}).get("subagent_type")
                if kind not in AGENCIES:
                    return _deny(f"로컬허브 부서에만 맡길 수 있습니다: {agency_list}")
                return {}
            if tool not in CHIEF_CLI_TOOLS:
                return _deny("비서실장은 이 도구를 직접 쓰지 않습니다. 알맞은 에이전시에 맡기세요.")
            return {}

        return ClaudeAgentOptions(
            system_prompt=CHIEF_SYSTEM,
            agents=agents,
            model=CHIEF_CLI_MODEL,
            effort="high",
            cwd=str(self.folder),
            tools=all_tools,
            allowed_tools=all_tools,          # 무인 실행: 목록의 도구는 매번 묻지 않음
            permission_mode="acceptEdits",    # 임무 폴더 안 파일 작성·수정 자동 허용
            max_budget_usd=self.budget_usd,
            resume=self.session_id,
            hooks={"PreToolUse": [HookMatcher(hooks=[guard])]},
        )

    # ---------- 실행 ----------
    def run_mission(self, text: str) -> None:
        asyncio.run(self._run(text))

    async def _run(self, text: str) -> None:
        from claude_agent_sdk import CLIConnectionError, CLINotFoundError, ProcessError, query

        if self.folder is None:
            self.folder = mission_folder(text)
        started_at = time.time()
        self.bus.publish("mission", text=text)
        try:
            async for msg in query(prompt=text, options=self._options()):
                self._handle(msg)
        except CLINotFoundError:
            self.bus.publish("error", text="Claude Code(claude 명령어)를 찾을 수 없습니다. " + LOGIN_HELP)
            return
        except (CLIConnectionError, ProcessError) as exc:
            self.bus.publish("error", text=f"Claude Code 실행 오류: {exc}. " + LOGIN_HELP)
            return
        self._publish_files(started_at)

    # ---------- SDK 메시지 → 사무실 이벤트 ----------
    def _handle(self, msg) -> None:
        kind = type(msg).__name__
        parent = getattr(msg, "parent_tool_use_id", None)

        if kind == "AssistantMessage":
            if parent:  # 에이전시(서브에이전트)의 메시지
                who = self.tasks.get(parent)
                if who and parent not in self.started:
                    self.started.add(parent)
                    self.bus.publish("working", who=who, who_name=display_name(who), thread=parent)
                for block in msg.content:
                    if type(block).__name__ == "ToolUseBlock" and who:
                        self._emit_tool(who, CLI_TOOL_NAMES.get(block.name, block.name))
                return
            for block in msg.content:
                bname = type(block).__name__
                if bname == "TextBlock" and block.text.strip():
                    self.bus.publish("chief_say", text=block.text)
                elif bname == "ToolUseBlock":
                    if block.name in SUBAGENT_TOOLS:
                        self._assign(block)
                    else:
                        self._emit_tool("chief", CLI_TOOL_NAMES.get(block.name, block.name))

        elif kind == "UserMessage" and not parent:
            content = msg.content if isinstance(msg.content, list) else []
            for block in content:
                if type(block).__name__ == "ToolResultBlock" and block.tool_use_id in self.tasks:
                    self._report(block)

        elif kind in ("TaskStartedMessage", "TaskProgressMessage"):
            who = self.tasks.get(getattr(msg, "tool_use_id", None) or "")
            if who:
                if msg.tool_use_id not in self.started:
                    self.started.add(msg.tool_use_id)
                    self.bus.publish("working", who=who, who_name=display_name(who), thread=msg.tool_use_id)
                last = getattr(msg, "last_tool_name", None)
                if last:
                    self._emit_tool(who, CLI_TOOL_NAMES.get(last, last))

        elif kind == "ResultMessage":
            self.session_id = msg.session_id or self.session_id
            if msg.total_cost_usd is not None:
                self.bus.publish("cost", amount=f"{msg.total_cost_usd:.2f}")
            if msg.is_error:
                detail = "; ".join(str(e) for e in (msg.errors or [])) or (msg.result or msg.subtype)
                if msg.subtype == "error_max_budget_usd":
                    detail = "비용 상한(--budget)에 도달해 멈췄습니다."
                self.bus.publish("error", text=f"작업이 중단되었습니다: {short(str(detail), 200)}")

    def _assign(self, block) -> None:
        data = block.input or {}
        who = agency_key_from_name(data.get("subagent_type"))
        if not who:
            return
        self.tasks[block.id] = who
        brief = data.get("description") or data.get("prompt") or ""
        self.bus.publish("assign", to=who, to_name=display_name(who), text=short(brief, 80), full=data.get("prompt", ""))
        if self.active[who] > 0:  # 이미 일하는 부서에 추가 업무 → 회의실 임시 인력 투입
            self.helpers.add(block.id)
            self.bus.publish("helper_spawn", thread=block.id, name="지원 인력", who=who)
        self.active[who] += 1

    def _report(self, block) -> None:
        who = self.tasks[block.tool_use_id]
        self.active[who] = max(0, self.active[who] - 1)
        body = text_of(block.content) if not isinstance(block.content, str) else block.content
        if block.tool_use_id in self.helpers:
            self.bus.publish("helper_leave", thread=block.tool_use_id)
        if block.is_error:
            self.bus.publish("error", text=f"{display_name(who)} 작업 실패: {short(body or '', 120)}")
            return
        self.bus.publish("report", **{"from": who}, from_name=display_name(who),
                         text=short(body or "보고 완료", 80), full=body)

    def _publish_files(self, since: float) -> None:
        if not self.folder:
            return
        files = sorted(p for p in self.folder.rglob("*") if p.is_file() and not p.name.startswith("."))
        new = [p for p in files if p.stat().st_mtime >= since - 1]
        self._publish_done(self.folder, new)


def _deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny", "permissionDecisionReason": reason}}
