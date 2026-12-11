"""가상 사무실 웹 서버: 사무실 화면, 실시간 이벤트(SSE), 임무 접수 API."""

import asyncio
import json

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .bus import OfficeBus
from .config import AGENCIES, CHIEF_NAME, COMPANY_NAME, OUTPUTS_DIR, STATIC_DIR


class Mission(BaseModel):
    text: str


def create_app(bus: OfficeBus, engine, mode: str) -> FastAPI:
    app = FastAPI(title=f"{COMPANY_NAME} 사무실")
    OUTPUTS_DIR.mkdir(exist_ok=True)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.mount("/outputs", StaticFiles(directory=OUTPUTS_DIR), name="outputs")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "office.html")

    @app.get("/api/info")
    def info():
        return {"company": COMPANY_NAME, "chief": CHIEF_NAME, "agencies": AGENCIES,
                "mode": mode, "busy": engine.busy}

    @app.get("/api/history")
    def history():
        return bus.since(0)

    @app.post("/api/mission")
    def mission(m: Mission):
        text = m.text.strip()
        if not text:
            return JSONResponse({"ok": False, "error": "임무 내용을 입력하세요."}, status_code=400)
        if not engine.submit(text):
            return JSONResponse({"ok": False, "error": "비서실장이 다른 임무를 처리 중입니다."}, status_code=409)
        return {"ok": True}

    @app.post("/api/new-session")
    def new_session():
        if engine.busy:
            return JSONResponse({"ok": False, "error": "진행 중인 임무가 끝난 뒤에 가능합니다."}, status_code=409)
        engine.reset()
        return {"ok": True}

    @app.get("/events")
    async def events(since: int = 0):
        async def gen():
            index = since
            while True:
                batch = bus.since(index)
                for ev in batch:
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                index += len(batch)
                if not batch:
                    yield ": ping\n\n"
                await asyncio.sleep(0.2 if batch else 1.0)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
