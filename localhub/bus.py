"""사무실 이벤트 버스: 엔진이 올린 이벤트를 터미널 로그와 브라우저(SSE)로 전달합니다."""

import threading
import time

TERMINAL_FORMAT = {
    "mission": "📥 대표 → 비서실장: {text}",
    "chief_say": "🧑‍💼 비서실장: {text}",
    "assign": "📋 비서실장 → {to_name}: {text}",
    "working": "⌨️  {who_name} 작업 시작",
    "tool": "   · {who_name}: {label}",
    "report": "✅ {from_name} → 비서실장: 보고 도착",
    "workflow": "🔀 워크플로 {state}: {name}",
    "helper_spawn": "   + 임시 인력 투입: {name}",
    "cost": "💰 누적 비용: ${amount}",
    "done": "🎉 임무 완료. 결과 파일 {count}개 → {folder}",
    "error": "⚠️  {text}",
    "info": "ℹ️  {text}",
}


class OfficeBus:
    def __init__(self, echo: bool = True):
        self._events: list[dict] = []
        self._lock = threading.Lock()
        self.echo = echo

    def publish(self, kind: str, **data) -> None:
        event = {"kind": kind, "ts": time.time(), **data}
        with self._lock:
            event["id"] = len(self._events)
            self._events.append(event)
        if self.echo and kind in TERMINAL_FORMAT:
            try:
                line = TERMINAL_FORMAT[kind].format_map(_Default(event))
            except Exception:
                line = f"[{kind}] {data}"
            print(line[:300], flush=True)

    def since(self, index: int) -> list[dict]:
        with self._lock:
            return self._events[index:]


class _Default(dict):
    def __missing__(self, key):
        return ""
