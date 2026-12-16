"""가상 사무실 웹 서버: 사무실 화면, 실시간 이벤트(SSE), 임무 접수 API."""

import asyncio
import hmac
import json
import time
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .bus import OfficeBus
from .config import AGENCIES, CHIEF_NAME, COMPANY_NAME, OUTPUTS_DIR, STATIC_DIR


class Mission(BaseModel):
    text: str


COOKIE = "localhub_key"

LOGIN_PAGE = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>로컬허브 로그인</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f1ea;
font-family:"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",system-ui,sans-serif;color:#2b2a27}
form{background:#fffdf8;border:1px solid #e2ddd1;border-radius:16px;padding:28px;width:min(320px,88vw);text-align:center}
.logo{width:48px;height:48px;border-radius:12px;background:#2f6f5e;color:#fff;display:grid;place-items:center;
font-weight:800;margin:0 auto 12px}input{width:100%;box-sizing:border-box;font-size:20px;padding:12px;border-radius:10px;
border:1px solid #e2ddd1;text-align:center;letter-spacing:4px;margin:14px 0}button{width:100%;font-size:17px;padding:12px;
border:0;border-radius:10px;background:#2f6f5e;color:#fff;font-weight:600}p{color:#b3261e;font-size:14px;margin:0}</style>
</head><body><form method="post" action="/login"><div class="logo">LH</div><h2 style="margin:0">로컬허브 사무실</h2>
<input name="key" type="password" autocomplete="current-password" placeholder="비밀번호" autofocus>
<button>입장</button>__ERROR__</form></body></html>"""


def create_app(bus: OfficeBus, engine, mode: str, password: str | None = None) -> FastAPI:
    app = FastAPI(title=f"{COMPANY_NAME} 사무실")

    def authorized(request: Request) -> bool:
        if not password:
            return True
        return hmac.compare_digest(request.cookies.get(COOKIE, ""), password)

    @app.middleware("http")
    async def require_password(request: Request, call_next):
        # 핸드폰 등 다른 기기에서 접속할 때는 비밀번호를 확인합니다.
        if authorized(request) or request.url.path == "/login":
            return await call_next(request)
        if request.url.path == "/":
            return HTMLResponse(LOGIN_PAGE.replace("__ERROR__", ""))
        return JSONResponse({"ok": False, "error": "로그인이 필요합니다."}, status_code=401)

    # 비밀번호 자동 대입 막기: 접속 주소(IP)마다 5번 틀리면 15분 잠금,
    # 전체로 1시간에 30번 틀리면 1시간 동안 로그인을 모두 막습니다.
    fails: dict[str, list[float]] = {}
    all_fails: list[float] = []

    def client_ip(request: Request) -> str:
        return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")

    def locked(ip: str, now: float) -> bool:
        fails[ip] = [t for t in fails.get(ip, []) if now - t < 15 * 60]
        all_fails[:] = [t for t in all_fails if now - t < 60 * 60]
        return len(fails[ip]) >= 5 or len(all_fails) >= 30

    def check_login(request: Request, key: str):
        now = time.time()
        ip = client_ip(request)
        if locked(ip, now):
            return HTMLResponse(LOGIN_PAGE.replace(
                "__ERROR__", "<p>비밀번호를 여러 번 틀려 잠시 잠겼습니다. 15분~1시간 뒤 다시 시도하세요.</p>"), status_code=429)
        if password and key and hmac.compare_digest(key, password):
            fails.pop(ip, None)
            resp = RedirectResponse("/", status_code=303)
            https = request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
            resp.set_cookie(COOKIE, password, max_age=60 * 60 * 24 * 30, httponly=True, samesite="strict", secure=https)
            return resp
        fails.setdefault(ip, []).append(now)
        all_fails.append(now)
        return HTMLResponse(LOGIN_PAGE.replace("__ERROR__", "<p>비밀번호가 맞지 않습니다.</p>"), status_code=401)

    @app.get("/login")
    def login_get(request: Request, key: str = ""):
        return check_login(request, key)

    @app.post("/login")
    async def login_post(request: Request):
        body = (await request.body())[:4096].decode("utf-8", "ignore")
        return check_login(request, parse_qs(body).get("key", [""])[0])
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
