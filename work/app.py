"""로컬허브 워크 — 팀 소통·업무 공유·현장 관제 서버.

실행:  python work/app.py --port 8770
첫 접속 시 대표(관리자) 계정을 만드는 화면이 나옵니다.
외부 라이브러리는 AI 사무실과 같은 fastapi, uvicorn 만 사용합니다.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
FILES = DATA / "files"
BACKUP = DATA / "backup"
STATIC = ROOT / "static"
DB_PATH = DATA / "localhub_work.db"
KST = timezone(timedelta(hours=9))
COOKIE = "lhw_session"
MAX_UPLOAD = 30 * 1024 * 1024
APP_VERSION = "1.0.0"

DATA.mkdir(exist_ok=True)
FILES.mkdir(exist_ok=True)
BACKUP.mkdir(exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE, name TEXT, team TEXT, role TEXT,
  phone TEXT DEFAULT '', pw_hash TEXT, salt TEXT, active INTEGER DEFAULT 1, must_change INTEGER DEFAULT 1,
  loc_consent_at TEXT, created TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, created TEXT, expires REAL, ua TEXT);
CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY, kind TEXT, name TEXT, team TEXT, created_by INTEGER, created TEXT);
CREATE TABLE IF NOT EXISTS room_members(room_id INTEGER, user_id INTEGER, last_read INTEGER DEFAULT 0, PRIMARY KEY(room_id,user_id));
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, room_id INTEGER, user_id INTEGER, body TEXT, file_id INTEGER,
  created TEXT, deleted INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_msg_room ON messages(room_id, id);
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, name TEXT, mime TEXT, size INTEGER, path TEXT, user_id INTEGER, created TEXT);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT, body TEXT DEFAULT '', team TEXT, assignee_id INTEGER,
  creator_id INTEGER, due TEXT, status TEXT DEFAULT 'todo', priority TEXT DEFAULT 'normal', created TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS task_comments(id INTEGER PRIMARY KEY, task_id INTEGER, user_id INTEGER, body TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, title TEXT, start TEXT, end TEXT, allday INTEGER DEFAULT 0,
  team TEXT DEFAULT '', place TEXT DEFAULT '', memo TEXT DEFAULT '', owner_id INTEGER, created TEXT);
CREATE TABLE IF NOT EXISTS notices(id INTEGER PRIMARY KEY, title TEXT, body TEXT, must_read INTEGER DEFAULT 1, user_id INTEGER,
  file_id INTEGER, created TEXT);
CREATE TABLE IF NOT EXISTS notice_reads(notice_id INTEGER, user_id INTEGER, read_at TEXT, PRIMARY KEY(notice_id,user_id));
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, user_id INTEGER, body TEXT, file_id INTEGER, lat REAL, lng REAL, created TEXT);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY, kind TEXT, title TEXT, amount INTEGER, start TEXT, end TEXT,
  reason TEXT, file_id INTEGER, user_id INTEGER, status TEXT DEFAULT 'pending', decided_by INTEGER, decided_at TEXT,
  comment TEXT DEFAULT '', created TEXT);
CREATE TABLE IF NOT EXISTS attendance(id INTEGER PRIMARY KEY, user_id INTEGER, in_at TEXT, out_at TEXT, in_lat REAL, in_lng REAL,
  out_lat REAL, out_lng REAL, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS locations(id INTEGER PRIMARY KEY, user_id INTEGER, lat REAL, lng REAL, acc REAL, source TEXT, created TEXT);
CREATE INDEX IF NOT EXISTS ix_loc_user ON locations(user_id, id);
CREATE TABLE IF NOT EXISTS loc_views(id INTEGER PRIMARY KEY, viewer_id INTEGER, what TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS cctvs(id INTEGER PRIMARY KEY, name TEXT, lat REAL, lng REAL, url TEXT DEFAULT '', kind TEXT,
  source TEXT, region TEXT DEFAULT '', updated TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS notify(id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT, text TEXT, link TEXT, created TEXT,
  read INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_notify_user ON notify(user_id, id);
"""

DEFAULT_SETTINGS = {
    "company": "로컬허브",
    "teams": json.dumps(["경영지원부", "운영팀"], ensure_ascii=False),
    "work_start": "07:00",
    "work_end": "20:00",
    "loc_keep_days": "30",
    "loc_interval_sec": "120",
    "kakao_js_key": "",
    "its_api_key": "",
    "map_center": "38.1063,127.7082",  # 화천군청
    "cctv_bbox": "127.30,37.85,128.10,38.35",  # 화천·춘천 일대 (경도min,위도min,경도max,위도max)
}

_lock = threading.RLock()


def now() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def db():
    with _lock:
        con = sqlite3.connect(DB_PATH, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def one(cur) -> dict | None:
    r = cur.fetchone()
    return dict(r) if r else None


def init_db():
    with db() as c:
        c.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        # 기본 방: 팀별 방, 전체방, 공지방
        if not c.execute("SELECT 1 FROM rooms LIMIT 1").fetchone():
            t = now()
            c.execute("INSERT INTO rooms(kind,name,team,created) VALUES('notice','📢 전체 공지','',?)", (t,))
            c.execute("INSERT INTO rooms(kind,name,team,created) VALUES('all','💬 전체방','',?)", (t,))
            for team in json.loads(DEFAULT_SETTINGS["teams"]):
                c.execute("INSERT INTO rooms(kind,name,team,created) VALUES('team',?,?,?)", (f"👥 {team}", team, t))


def setting(key: str) -> str:
    with db() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULT_SETTINGS.get(key, "")


def teams() -> list[str]:
    try:
        return json.loads(setting("teams"))
    except Exception:
        return []


# ---------- 비밀번호 / 세션 ----------
def hash_pw(pw: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return h, salt


def pw_ok(pw: str) -> str | None:
    if len(pw) < 8:
        return "비밀번호는 8자 이상이어야 합니다."
    if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
        return "비밀번호에 영문과 숫자를 모두 넣어 주세요."
    return None


fails: dict[str, list[float]] = {}
all_fails: list[float] = []


def client_ip(req: Request) -> str:
    return req.headers.get("cf-connecting-ip") or (req.client.host if req.client else "?")


def locked(key: str) -> bool:
    t = time.time()
    fails[key] = [x for x in fails.get(key, []) if t - x < 900]
    all_fails[:] = [x for x in all_fails if t - x < 3600]
    return len(fails[key]) >= 5 or len(all_fails) >= 40


def current_user(req: Request) -> dict | None:
    tok = req.cookies.get(COOKIE) or req.headers.get("x-lhw-token", "")
    if not tok:
        return None
    with db() as c:
        s = one(c.execute("SELECT * FROM sessions WHERE token=?", (tok,)))
        if not s or s["expires"] < time.time():
            return None
        u = one(c.execute("SELECT * FROM users WHERE id=? AND active=1", (s["user_id"],)))
        if u:
            c.execute("UPDATE users SET last_seen=? WHERE id=?", (now(), u["id"]))
    return u


def public_user(u: dict) -> dict:
    return {k: u[k] for k in ("id", "login", "name", "team", "role", "phone", "must_change", "loc_consent_at", "last_seen")}


def err(msg: str, code: int = 400):
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


def is_admin(u) -> bool:
    return u and u["role"] == "admin"


def is_leader(u) -> bool:
    return u and u["role"] in ("admin", "leader")


def add_notify(c, user_ids, kind: str, text: str, link: str = ""):
    t = now()
    for uid in set(user_ids):
        c.execute("INSERT INTO notify(user_id,kind,text,link,created) VALUES(?,?,?,?,?)", (uid, kind, text[:200], link, t))


def all_active_ids(c) -> list[int]:
    return [r["id"] for r in c.execute("SELECT id FROM users WHERE active=1")]


def room_member_ids(c, room: dict) -> list[int]:
    if room["kind"] in ("notice", "all"):
        return all_active_ids(c)
    if room["kind"] == "team":
        return [r["id"] for r in c.execute("SELECT id FROM users WHERE active=1 AND (team=? OR role='admin')", (room["team"],))]
    return [r["user_id"] for r in c.execute("SELECT user_id FROM room_members WHERE room_id=?", (room["id"],))]


def can_see_room(c, u, room) -> bool:
    return bool(room) and u["id"] in room_member_ids(c, room)


def in_work_hours() -> bool:
    t = datetime.now(KST).strftime("%H:%M")
    return setting("work_start") <= t <= setting("work_end")


# ---------- 앱 ----------
app = FastAPI(title="로컬허브 워크", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    return resp


async def body_json(req: Request) -> dict:
    try:
        raw = await req.body()
        return json.loads(raw[:200_000] or b"{}")
    except Exception:
        return {}


def set_session(resp: Response, req: Request, uid: int):
    tok = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO sessions(token,user_id,created,expires,ua) VALUES(?,?,?,?,?)",
                  (tok, uid, now(), time.time() + 60 * 86400, req.headers.get("user-agent", "")[:200]))
    https = req.headers.get("x-forwarded-proto") == "https" or req.url.scheme == "https"
    resp.set_cookie(COOKIE, tok, max_age=60 * 86400, httponly=True, samesite="lax", secure=https)
    return tok


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def sw():
    return FileResponse(STATIC / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/static/{name}")
def static_file(name: str):
    p = (STATIC / name).resolve()
    if p.parent != STATIC.resolve() or not p.exists():
        return err("없음", 404)
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/download/app.apk")
def apk():
    p = STATIC / "localhub-work.apk"
    if not p.exists():
        return err("안드로이드 앱이 아직 준비되지 않았습니다.", 404)
    return FileResponse(p, media_type="application/vnd.android.package-archive", filename="localhub-work.apk")


@app.get("/api/status")
def status(req: Request):
    with db() as c:
        has_users = bool(c.execute("SELECT 1 FROM users LIMIT 1").fetchone())
    u = current_user(req)
    return {"ok": True, "setup_needed": not has_users, "user": public_user(u) if u else None,
            "teams": teams(), "company": setting("company"), "version": APP_VERSION}


@app.post("/api/setup")
async def setup(req: Request):
    d = await body_json(req)
    with db() as c:
        if c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return err("이미 설정이 끝났습니다.", 403)
    login = (d.get("login") or "").strip().lower()
    name = (d.get("name") or "").strip()
    pw = d.get("password") or ""
    if not re.fullmatch(r"[a-z0-9_.-]{3,30}", login) or not name:
        return err("아이디(영문 소문자·숫자 3자 이상)와 이름을 입력해 주세요.")
    if (m := pw_ok(pw)):
        return err(m)
    h, s = hash_pw(pw)
    with db() as c:
        cur = c.execute("INSERT INTO users(login,name,team,role,pw_hash,salt,must_change,created) VALUES(?,?,?,?,?,?,0,?)",
                        (login, name, "경영지원부", "admin", h, s, now()))
        uid = cur.lastrowid
    resp = JSONResponse({"ok": True})
    set_session(resp, req, uid)
    return resp


@app.post("/api/login")
async def login(req: Request):
    d = await body_json(req)
    login_id = (d.get("login") or "").strip().lower()
    key = client_ip(req) + "|" + login_id
    if locked(key):
        return err("로그인을 5번 틀려 15분간 잠겼습니다.", 429)
    with db() as c:
        u = one(c.execute("SELECT * FROM users WHERE login=? AND active=1", (login_id,)))
    if not u or not hmac.compare_digest(hash_pw(d.get("password") or "", u["salt"])[0], u["pw_hash"]):
        fails.setdefault(key, []).append(time.time())
        all_fails.append(time.time())
        return err("아이디 또는 비밀번호가 맞지 않습니다.", 401)
    fails.pop(key, None)
    resp = JSONResponse({"ok": True, "user": public_user(u)})
    tok = set_session(resp, req, u["id"])
    if d.get("want_token"):  # 안드로이드 앱의 위치 서비스용
        resp = JSONResponse({"ok": True, "user": public_user(u), "token": tok})
        https = req.headers.get("x-forwarded-proto") == "https" or req.url.scheme == "https"
        resp.set_cookie(COOKIE, tok, max_age=60 * 86400, httponly=True, samesite="lax", secure=https)
    return resp


@app.post("/api/logout")
def logout(req: Request):
    tok = req.cookies.get(COOKIE) or req.headers.get("x-lhw-token", "")
    with db() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (tok,))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


@app.middleware("http")
async def require_login(request: Request, call_next):
    p = request.url.path
    open_paths = ("/api/status", "/api/setup", "/api/login", "/api/logout")
    if p.startswith("/api/") and p not in open_paths:
        u = current_user(request)
        if not u:
            return err("로그인이 필요합니다.", 401)
        request.state.user = u
    elif p.startswith("/files/"):
        u = current_user(request)
        if not u:
            return err("로그인이 필요합니다.", 401)
        request.state.user = u
    return await call_next(request)


def U(req: Request) -> dict:
    return req.state.user


@app.post("/api/me/password")
async def change_pw(req: Request):
    u = U(req)
    d = await body_json(req)
    if not hmac.compare_digest(hash_pw(d.get("old") or "", u["salt"])[0], u["pw_hash"]):
        return err("현재 비밀번호가 맞지 않습니다.")
    if (m := pw_ok(d.get("new") or "")):
        return err(m)
    h, s = hash_pw(d["new"])
    with db() as c:
        c.execute("UPDATE users SET pw_hash=?, salt=?, must_change=0 WHERE id=?", (h, s, u["id"]))
    return {"ok": True}


@app.post("/api/me/consent")
async def consent(req: Request):
    d = await body_json(req)
    with db() as c:
        c.execute("UPDATE users SET loc_consent_at=? WHERE id=?", (now() if d.get("agree") else None, U(req)["id"]))
    return {"ok": True}


# ---------- 직원 관리 (관리자) ----------
@app.get("/api/users")
def users(req: Request):
    with db() as c:
        us = rows(c.execute("SELECT * FROM users ORDER BY active DESC, team, name"))
    return {"ok": True, "users": [public_user(x) | {"active": x["active"]} for x in us]}


@app.post("/api/users")
async def create_user(req: Request):
    if not is_admin(U(req)):
        return err("대표만 직원을 등록할 수 있습니다.", 403)
    d = await body_json(req)
    login_id = (d.get("login") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,30}", login_id) or not (d.get("name") or "").strip():
        return err("아이디(영문 소문자·숫자 3자 이상)와 이름을 입력해 주세요.")
    if d.get("team") not in teams():
        return err("팀을 골라 주세요.")
    role = d.get("role") if d.get("role") in ("admin", "leader", "staff") else "staff"
    temp = "lh" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
    h, s = hash_pw(temp)
    with db() as c:
        if c.execute("SELECT 1 FROM users WHERE login=?", (login_id,)).fetchone():
            return err("이미 있는 아이디입니다.")
        c.execute("INSERT INTO users(login,name,team,role,phone,pw_hash,salt,must_change,created) VALUES(?,?,?,?,?,?,?,1,?)",
                  (login_id, d["name"].strip(), d["team"], role, (d.get("phone") or "").strip(), h, s, now()))
    return {"ok": True, "temp_password": temp}


@app.post("/api/users/{uid}")
async def update_user(uid: int, req: Request):
    if not is_admin(U(req)):
        return err("대표만 바꿀 수 있습니다.", 403)
    d = await body_json(req)
    with db() as c:
        u = one(c.execute("SELECT * FROM users WHERE id=?", (uid,)))
        if not u:
            return err("없는 직원입니다.", 404)
        if d.get("reset_password"):
            temp = "lh" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
            h, s = hash_pw(temp)
            c.execute("UPDATE users SET pw_hash=?, salt=?, must_change=1 WHERE id=?", (h, s, uid))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            return {"ok": True, "temp_password": temp}
        team = d.get("team", u["team"])
        role = d.get("role", u["role"])
        if team not in teams() or role not in ("admin", "leader", "staff"):
            return err("팀 또는 권한이 올바르지 않습니다.")
        if uid == U(req)["id"] and role != "admin":
            return err("자기 자신의 대표 권한은 해제할 수 없습니다.")
        active = 1 if d.get("active", u["active"]) else 0
        c.execute("UPDATE users SET name=?, team=?, role=?, phone=?, active=? WHERE id=?",
                  (d.get("name", u["name"]), team, role, d.get("phone", u["phone"]), active, uid))
        if not active:
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    return {"ok": True}


# ---------- 파일 ----------
@app.post("/api/files")
async def upload(req: Request):
    name = urllib.parse.unquote(req.headers.get("x-filename", "file"))[:120]
    name = re.sub(r'[\\/:*?"<>|]', "_", name) or "file"
    raw = await req.body()
    if not raw:
        return err("빈 파일입니다.")
    if len(raw) > MAX_UPLOAD:
        return err("파일은 30MB까지 올릴 수 있습니다.")
    sub = datetime.now(KST).strftime("%Y%m")
    (FILES / sub).mkdir(exist_ok=True)
    stored = f"{sub}/{secrets.token_hex(8)}_{name}"
    (FILES / stored).write_bytes(raw)
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    with db() as c:
        cur = c.execute("INSERT INTO files(name,mime,size,path,user_id,created) VALUES(?,?,?,?,?,?)",
                        (name, mime, len(raw), stored, U(req)["id"], now()))
    return {"ok": True, "file": {"id": cur.lastrowid, "name": name, "mime": mime, "size": len(raw)}}


@app.get("/files/{fid}")
def get_file(fid: int, req: Request, dl: int = 0):
    with db() as c:
        f = one(c.execute("SELECT * FROM files WHERE id=?", (fid,)))
    if not f:
        return err("없는 파일입니다.", 404)
    p = (FILES / f["path"]).resolve()
    if FILES.resolve() not in p.parents or not p.exists():
        return err("없는 파일입니다.", 404)
    inline = f["mime"].startswith("image/") and not dl
    return FileResponse(p, media_type=f["mime"], filename=None if inline else f["name"])


def file_info(c, fid):
    if not fid:
        return None
    return one(c.execute("SELECT id,name,mime,size FROM files WHERE id=?", (fid,)))


# ---------- 대화 ----------
@app.get("/api/rooms")
def list_rooms(req: Request):
    u = U(req)
    out = []
    with db() as c:
        names = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM users")}
        for r in rows(c.execute("SELECT * FROM rooms ORDER BY id")):
            members = room_member_ids(c, r)
            if u["id"] not in members:
                continue
            lr = c.execute("SELECT last_read FROM room_members WHERE room_id=? AND user_id=?", (r["id"], u["id"])).fetchone()
            last_read = lr["last_read"] if lr else 0
            last = one(c.execute("SELECT id,body,file_id,created,user_id FROM messages WHERE room_id=? AND deleted=0 ORDER BY id DESC LIMIT 1", (r["id"],)))
            unread = c.execute("SELECT COUNT(*) n FROM messages WHERE room_id=? AND id>? AND user_id!=? AND deleted=0",
                               (r["id"], last_read, u["id"])).fetchone()["n"]
            title = r["name"]
            if r["kind"] == "dm":
                others = [names.get(m, "?") for m in members if m != u["id"]]
                title = ", ".join(others) or "나"
            out.append({"id": r["id"], "kind": r["kind"], "name": title, "team": r["team"], "members": len(members),
                        "unread": unread, "last": last and {"body": last["body"] or ("📎 파일" if last["file_id"] else ""),
                                                           "created": last["created"], "user": names.get(last["user_id"], "")}})
    out.sort(key=lambda x: (x["kind"] not in ("notice",), -(int(x["last"]["created"].replace("-", "").replace(":", "").replace(" ", "")) if x["last"] else 0)))
    return {"ok": True, "rooms": out}


@app.post("/api/rooms")
async def create_room(req: Request):
    u = U(req)
    d = await body_json(req)
    ids = sorted({int(x) for x in d.get("members", []) if str(x).isdigit()} | {u["id"]})
    if len(ids) < 2:
        return err("대화 상대를 골라 주세요.")
    with db() as c:
        if len(ids) == 2 and not d.get("name"):
            for r in rows(c.execute("SELECT id FROM rooms WHERE kind='dm'")):
                m = sorted(x["user_id"] for x in c.execute("SELECT user_id FROM room_members WHERE room_id=?", (r["id"],)))
                if m == ids:
                    return {"ok": True, "room_id": r["id"]}
            kind, name = "dm", ""
        else:
            kind, name = "group", (d.get("name") or "새 대화방")[:40]
        cur = c.execute("INSERT INTO rooms(kind,name,team,created_by,created) VALUES(?,?,?,?,?)", (kind, name, "", u["id"], now()))
        for m in ids:
            c.execute("INSERT OR IGNORE INTO room_members(room_id,user_id) VALUES(?,?)", (cur.lastrowid, m))
    return {"ok": True, "room_id": cur.lastrowid}


@app.get("/api/rooms/{rid}/messages")
def get_messages(rid: int, req: Request, after: int = 0, before: int = 0):
    u = U(req)
    with db() as c:
        room = one(c.execute("SELECT * FROM rooms WHERE id=?", (rid,)))
        if not can_see_room(c, u, room):
            return err("볼 수 없는 방입니다.", 403)
        if after:
            ms = rows(c.execute("SELECT * FROM messages WHERE room_id=? AND id>? ORDER BY id LIMIT 200", (rid, after)))
        else:
            q = "SELECT * FROM messages WHERE room_id=?" + (" AND id<?" if before else "") + " ORDER BY id DESC LIMIT 60"
            ms = rows(c.execute(q, (rid, before) if before else (rid,)))[::-1]
        members = room_member_ids(c, room)
        reads = {r["user_id"]: r["last_read"] for r in c.execute("SELECT user_id,last_read FROM room_members WHERE room_id=?", (rid,))}
        names = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM users")}
        for m in ms:
            m["file"] = file_info(c, m["file_id"])
            m["user_name"] = names.get(m["user_id"], "?")
            m["unread_count"] = sum(1 for x in members if x != m["user_id"] and reads.get(x, 0) < m["id"])
            if m["deleted"]:
                m["body"], m["file"] = "(삭제된 메시지)", None
        if ms:
            mx = max(m["id"] for m in ms)
            c.execute("INSERT INTO room_members(room_id,user_id,last_read) VALUES(?,?,?) "
                      "ON CONFLICT(room_id,user_id) DO UPDATE SET last_read=MAX(last_read,excluded.last_read)", (rid, u["id"], mx))
    return {"ok": True, "messages": ms, "room": {"id": room["id"], "kind": room["kind"], "name": room["name"],
            "can_post": room["kind"] != "notice" or is_leader(u), "member_ids": members}}


@app.post("/api/rooms/{rid}/messages")
async def post_message(rid: int, req: Request):
    u = U(req)
    d = await body_json(req)
    body = (d.get("body") or "").strip()[:5000]
    fid = d.get("file_id")
    if not body and not fid:
        return err("내용을 입력해 주세요.")
    with db() as c:
        room = one(c.execute("SELECT * FROM rooms WHERE id=?", (rid,)))
        if not can_see_room(c, u, room):
            return err("볼 수 없는 방입니다.", 403)
        if room["kind"] == "notice" and not is_leader(u):
            return err("공지방에는 대표·팀장만 글을 쓸 수 있습니다.", 403)
        cur = c.execute("INSERT INTO messages(room_id,user_id,body,file_id,created) VALUES(?,?,?,?,?)", (rid, u["id"], body, fid, now()))
        c.execute("INSERT INTO room_members(room_id,user_id,last_read) VALUES(?,?,?) ON CONFLICT(room_id,user_id) DO UPDATE SET last_read=excluded.last_read",
                  (rid, u["id"], cur.lastrowid))
        members = [m for m in room_member_ids(c, room) if m != u["id"]]
        mentioned = []
        for r in c.execute("SELECT id,name FROM users WHERE active=1"):
            if f"@{r['name']}" in body and r["id"] in members:
                mentioned.append(r["id"])
        title = room["name"] if room["kind"] != "dm" else u["name"]
        if mentioned:
            add_notify(c, mentioned, "mention", f"{u['name']}님이 회원님을 언급: {body[:60]}", f"room:{rid}")
        add_notify(c, [m for m in members if m not in mentioned], "chat", f"[{title}] {u['name']}: {body[:60] or '📎 파일'}", f"room:{rid}")
    return {"ok": True, "id": cur.lastrowid}


@app.delete("/api/messages/{mid}")
def delete_message(mid: int, req: Request):
    u = U(req)
    with db() as c:
        m = one(c.execute("SELECT * FROM messages WHERE id=?", (mid,)))
        if not m or (m["user_id"] != u["id"] and not is_admin(u)):
            return err("지울 수 없습니다.", 403)
        c.execute("UPDATE messages SET deleted=1 WHERE id=?", (mid,))
    return {"ok": True}


@app.get("/api/search")
def search(req: Request, q: str = ""):
    u = U(req)
    q = q.strip()
    if len(q) < 1:
        return {"ok": True, "messages": [], "tasks": [], "notices": []}
    like = f"%{q}%"
    with db() as c:
        names = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM users")}
        visible = [r["id"] for r in rows(c.execute("SELECT * FROM rooms")) if can_see_room(c, u, r)]
        ms = []
        if visible:
            ms = rows(c.execute(f"SELECT m.id,m.room_id,m.body,m.created,m.user_id,r.name room FROM messages m JOIN rooms r ON r.id=m.room_id "
                                f"WHERE m.deleted=0 AND m.body LIKE ? AND m.room_id IN ({','.join('?'*len(visible))}) ORDER BY m.id DESC LIMIT 50",
                                (like, *visible)))
        for m in ms:
            m["user_name"] = names.get(m["user_id"], "")
        ts = rows(c.execute("SELECT id,title,status,due FROM tasks WHERE title LIKE ? OR body LIKE ? ORDER BY id DESC LIMIT 30", (like, like)))
        ns = rows(c.execute("SELECT id,title,created FROM notices WHERE title LIKE ? OR body LIKE ? ORDER BY id DESC LIMIT 30", (like, like)))
    return {"ok": True, "messages": ms, "tasks": ts, "notices": ns}


# ---------- 알림 ----------
@app.get("/api/notify")
def get_notify(req: Request, after: int = 0):
    u = U(req)
    with db() as c:
        ns = rows(c.execute("SELECT * FROM notify WHERE user_id=? AND id>? ORDER BY id DESC LIMIT 50", (u["id"], after)))
        unread = c.execute("SELECT COUNT(*) n FROM notify WHERE user_id=? AND read=0", (u["id"],)).fetchone()["n"]
        chat_unread = 0
        for r in rows(c.execute("SELECT * FROM rooms")):
            if u["id"] in room_member_ids(c, r):
                lr = c.execute("SELECT last_read FROM room_members WHERE room_id=? AND user_id=?", (r["id"], u["id"])).fetchone()
                chat_unread += c.execute("SELECT COUNT(*) n FROM messages WHERE room_id=? AND id>? AND user_id!=? AND deleted=0",
                                         (r["id"], lr["last_read"] if lr else 0, u["id"])).fetchone()["n"]
        must = c.execute("SELECT COUNT(*) n FROM notices n WHERE must_read=1 AND NOT EXISTS (SELECT 1 FROM notice_reads r WHERE r.notice_id=n.id AND r.user_id=?)",
                         (u["id"],)).fetchone()["n"]
        pend = c.execute("SELECT COUNT(*) n FROM approvals WHERE status='pending'").fetchone()["n"] if is_admin(u) else 0
        mytasks = c.execute("SELECT COUNT(*) n FROM tasks WHERE assignee_id=? AND status!='done'", (u["id"],)).fetchone()["n"]
        att = one(c.execute("SELECT * FROM attendance WHERE user_id=? AND out_at IS NULL ORDER BY id DESC LIMIT 1", (u["id"],)))
    return {"ok": True, "items": ns, "unread": unread, "badges": {"chat": chat_unread, "notice": must, "approval": pend, "task": mytasks},
            "working": bool(att), "work_hours": in_work_hours(), "loc_interval_sec": int(setting("loc_interval_sec") or 120)}


@app.post("/api/notify/read")
async def read_notify(req: Request):
    d = await body_json(req)
    with db() as c:
        if d.get("all"):
            c.execute("UPDATE notify SET read=1 WHERE user_id=?", (U(req)["id"],))
        elif d.get("upto"):
            c.execute("UPDATE notify SET read=1 WHERE user_id=? AND id<=?", (U(req)["id"], int(d["upto"])))
    return {"ok": True}


# ---------- 업무 ----------
@app.get("/api/tasks")
def list_tasks(req: Request, team: str = "", mine: int = 0):
    u = U(req)
    q, a = "SELECT * FROM tasks WHERE 1=1", []
    if team:
        q += " AND team=?"
        a.append(team)
    if mine:
        q += " AND assignee_id=?"
        a.append(u["id"])
    q += " ORDER BY CASE status WHEN 'doing' THEN 0 WHEN 'todo' THEN 1 ELSE 2 END, COALESCE(due,'9999'), id DESC"
    with db() as c:
        ts = rows(c.execute(q, a))
        names = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM users")}
        cc = {r["task_id"]: r["n"] for r in c.execute("SELECT task_id, COUNT(*) n FROM task_comments GROUP BY task_id")}
    for t in ts:
        t["assignee"] = names.get(t["assignee_id"], "")
        t["creator"] = names.get(t["creator_id"], "")
        t["comments"] = cc.get(t["id"], 0)
    return {"ok": True, "tasks": ts}


@app.post("/api/tasks")
async def save_task(req: Request):
    u = U(req)
    d = await body_json(req)
    title = (d.get("title") or "").strip()[:200]
    if not title:
        return err("업무 제목을 입력해 주세요.")
    status = d.get("status") if d.get("status") in ("todo", "doing", "done") else "todo"
    prio = d.get("priority") if d.get("priority") in ("low", "normal", "high") else "normal"
    assignee = int(d["assignee_id"]) if str(d.get("assignee_id") or "").isdigit() else None
    with db() as c:
        if d.get("id"):
            old = one(c.execute("SELECT * FROM tasks WHERE id=?", (int(d["id"]),)))
            if not old:
                return err("없는 업무입니다.", 404)
            c.execute("UPDATE tasks SET title=?, body=?, team=?, assignee_id=?, due=?, status=?, priority=?, updated=? WHERE id=?",
                      (title, d.get("body", ""), d.get("team", ""), assignee, d.get("due") or None, status, prio, now(), old["id"]))
            if assignee and assignee != old["assignee_id"] and assignee != u["id"]:
                add_notify(c, [assignee], "task", f"{u['name']}님이 업무를 맡겼습니다: {title}", f"task:{old['id']}")
            if status != old["status"] and old["creator_id"] != u["id"]:
                label = {"todo": "할일", "doing": "진행중", "done": "완료"}[status]
                add_notify(c, [old["creator_id"]], "task", f"[{label}] {title} ({u['name']})", f"task:{old['id']}")
            tid = old["id"]
        else:
            cur = c.execute("INSERT INTO tasks(title,body,team,assignee_id,creator_id,due,status,priority,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (title, d.get("body", ""), d.get("team") or u["team"], assignee, u["id"], d.get("due") or None, status, prio, now(), now()))
            tid = cur.lastrowid
            if assignee and assignee != u["id"]:
                add_notify(c, [assignee], "task", f"{u['name']}님이 업무를 맡겼습니다: {title}", f"task:{tid}")
    return {"ok": True, "id": tid}


@app.delete("/api/tasks/{tid}")
def delete_task(tid: int, req: Request):
    u = U(req)
    with db() as c:
        t = one(c.execute("SELECT * FROM tasks WHERE id=?", (tid,)))
        if not t or (t["creator_id"] != u["id"] and not is_leader(u)):
            return err("만든 사람이나 팀장·대표만 지울 수 있습니다.", 403)
        c.execute("DELETE FROM tasks WHERE id=?", (tid,))
        c.execute("DELETE FROM task_comments WHERE task_id=?", (tid,))
    return {"ok": True}


@app.get("/api/tasks/{tid}/comments")
def task_comments(tid: int, req: Request):
    with db() as c:
        cs = rows(c.execute("SELECT tc.*, u.name user_name FROM task_comments tc LEFT JOIN users u ON u.id=tc.user_id WHERE task_id=? ORDER BY tc.id", (tid,)))
    return {"ok": True, "comments": cs}


@app.post("/api/tasks/{tid}/comments")
async def add_task_comment(tid: int, req: Request):
    u = U(req)
    d = await body_json(req)
    body = (d.get("body") or "").strip()[:2000]
    if not body:
        return err("내용을 입력해 주세요.")
    with db() as c:
        t = one(c.execute("SELECT * FROM tasks WHERE id=?", (tid,)))
        if not t:
            return err("없는 업무입니다.", 404)
        c.execute("INSERT INTO task_comments(task_id,user_id,body,created) VALUES(?,?,?,?)", (tid, u["id"], body, now()))
        targets = [x for x in (t["creator_id"], t["assignee_id"]) if x and x != u["id"]]
        add_notify(c, targets, "task", f"💬 {t['title']}: {u['name']} - {body[:50]}", f"task:{tid}")
    return {"ok": True}


# ---------- 일정 ----------
@app.get("/api/events")
def list_events(req: Request, start: str = "", end: str = ""):
    with db() as c:
        es = rows(c.execute("SELECT e.*, u.name owner FROM events e LEFT JOIN users u ON u.id=e.owner_id "
                            "WHERE (?='' OR end>=?) AND (?='' OR start<=?) ORDER BY start", (start, start, end, end)))
    return {"ok": True, "events": es}


@app.post("/api/events")
async def save_event(req: Request):
    u = U(req)
    d = await body_json(req)
    title = (d.get("title") or "").strip()[:200]
    start = d.get("start") or ""
    end = d.get("end") or start
    if not title or not re.match(r"\d{4}-\d{2}-\d{2}", start):
        return err("제목과 날짜를 입력해 주세요.")
    if end < start:
        end = start
    with db() as c:
        if d.get("id"):
            e = one(c.execute("SELECT * FROM events WHERE id=?", (int(d["id"]),)))
            if not e or (e["owner_id"] != u["id"] and not is_leader(u)):
                return err("만든 사람이나 팀장·대표만 고칠 수 있습니다.", 403)
            c.execute("UPDATE events SET title=?, start=?, end=?, allday=?, team=?, place=?, memo=? WHERE id=?",
                      (title, start, end, 1 if d.get("allday") else 0, d.get("team", ""), d.get("place", ""), d.get("memo", ""), e["id"]))
        else:
            c.execute("INSERT INTO events(title,start,end,allday,team,place,memo,owner_id,created) VALUES(?,?,?,?,?,?,?,?,?)",
                      (title, start, end, 1 if d.get("allday") else 0, d.get("team", ""), d.get("place", ""), d.get("memo", ""), u["id"], now()))
            targets = [r["id"] for r in c.execute("SELECT id FROM users WHERE active=1 AND (?='' OR team=?)", (d.get("team", ""), d.get("team", "")))]
            add_notify(c, [x for x in targets if x != u["id"]], "event", f"📅 새 일정: {start[:10]} {title}", "events")
    return {"ok": True}


@app.delete("/api/events/{eid}")
def delete_event(eid: int, req: Request):
    u = U(req)
    with db() as c:
        e = one(c.execute("SELECT * FROM events WHERE id=?", (eid,)))
        if not e or (e["owner_id"] != u["id"] and not is_leader(u)):
            return err("만든 사람이나 팀장·대표만 지울 수 있습니다.", 403)
        c.execute("DELETE FROM events WHERE id=?", (eid,))
    return {"ok": True}


# ---------- 공지 (필독 확인) ----------
@app.get("/api/notices")
def list_notices(req: Request):
    u = U(req)
    with db() as c:
        total = len(all_active_ids(c))
        ns = rows(c.execute("SELECT n.*, us.name author FROM notices n LEFT JOIN users us ON us.id=n.user_id ORDER BY n.id DESC LIMIT 100"))
        for n in ns:
            n["file"] = file_info(c, n["file_id"])
            n["read_count"] = c.execute("SELECT COUNT(*) n FROM notice_reads WHERE notice_id=?", (n["id"],)).fetchone()["n"]
            n["total"] = total
            n["i_read"] = bool(c.execute("SELECT 1 FROM notice_reads WHERE notice_id=? AND user_id=?", (n["id"], u["id"])).fetchone())
    return {"ok": True, "notices": ns, "can_post": is_leader(u)}


@app.post("/api/notices")
async def post_notice(req: Request):
    u = U(req)
    if not is_leader(u):
        return err("대표·팀장만 공지를 올릴 수 있습니다.", 403)
    d = await body_json(req)
    title = (d.get("title") or "").strip()[:200]
    if not title:
        return err("제목을 입력해 주세요.")
    with db() as c:
        cur = c.execute("INSERT INTO notices(title,body,must_read,user_id,file_id,created) VALUES(?,?,?,?,?,?)",
                        (title, d.get("body", "")[:20000], 1 if d.get("must_read", True) else 0, u["id"], d.get("file_id"), now()))
        c.execute("INSERT OR IGNORE INTO notice_reads(notice_id,user_id,read_at) VALUES(?,?,?)", (cur.lastrowid, u["id"], now()))
        add_notify(c, [x for x in all_active_ids(c) if x != u["id"]], "notice", f"📢 {'[필독] ' if d.get('must_read', True) else ''}{title}", f"notice:{cur.lastrowid}")
    return {"ok": True}


@app.post("/api/notices/{nid}/read")
def read_notice(nid: int, req: Request):
    with db() as c:
        c.execute("INSERT OR IGNORE INTO notice_reads(notice_id,user_id,read_at) VALUES(?,?,?)", (nid, U(req)["id"], now()))
    return {"ok": True}


@app.get("/api/notices/{nid}/reads")
def notice_reads(nid: int, req: Request):
    with db() as c:
        rs = rows(c.execute("SELECT u.id, u.name, u.team, r.read_at FROM users u LEFT JOIN notice_reads r ON r.user_id=u.id AND r.notice_id=? "
                            "WHERE u.active=1 ORDER BY r.read_at IS NULL DESC, u.team, u.name", (nid,)))
    return {"ok": True, "reads": rs}


@app.delete("/api/notices/{nid}")
def delete_notice(nid: int, req: Request):
    u = U(req)
    with db() as c:
        n = one(c.execute("SELECT * FROM notices WHERE id=?", (nid,)))
        if not n or (n["user_id"] != u["id"] and not is_admin(u)):
            return err("지울 수 없습니다.", 403)
        c.execute("DELETE FROM notices WHERE id=?", (nid,))
        c.execute("DELETE FROM notice_reads WHERE notice_id=?", (nid,))
    return {"ok": True}


# ---------- 현장 보고 ----------
@app.get("/api/reports")
def list_reports(req: Request):
    with db() as c:
        rs = rows(c.execute("SELECT r.*, u.name user_name, u.team FROM reports r LEFT JOIN users u ON u.id=r.user_id ORDER BY r.id DESC LIMIT 100"))
        for r in rs:
            r["file"] = file_info(c, r["file_id"])
    return {"ok": True, "reports": rs}


@app.post("/api/reports")
async def post_report(req: Request):
    u = U(req)
    d = await body_json(req)
    body = (d.get("body") or "").strip()[:5000]
    if not body and not d.get("file_id"):
        return err("내용이나 사진을 넣어 주세요.")
    lat, lng = d.get("lat"), d.get("lng")
    with db() as c:
        c.execute("INSERT INTO reports(user_id,body,file_id,lat,lng,created) VALUES(?,?,?,?,?,?)",
                  (u["id"], body, d.get("file_id"), lat if isinstance(lat, (int, float)) else None,
                   lng if isinstance(lng, (int, float)) else None, now()))
        leaders = [r["id"] for r in c.execute("SELECT id FROM users WHERE active=1 AND (role='admin' OR (role='leader' AND team=?))", (u["team"],))]
        add_notify(c, [x for x in leaders if x != u["id"]], "report", f"📸 현장보고 {u['name']}: {body[:50]}", "reports")
    return {"ok": True}


# ---------- 전자결재 ----------
@app.get("/api/approvals")
def list_approvals(req: Request):
    u = U(req)
    with db() as c:
        q = "SELECT a.*, us.name user_name, d.name decider FROM approvals a LEFT JOIN users us ON us.id=a.user_id LEFT JOIN users d ON d.id=a.decided_by"
        q += "" if is_admin(u) else " WHERE a.user_id=?"
        q += " ORDER BY a.status!='pending', a.id DESC LIMIT 200"
        rs = rows(c.execute(q, () if is_admin(u) else (u["id"],)))
        for r in rs:
            r["file"] = file_info(c, r["file_id"])
    return {"ok": True, "approvals": rs, "is_admin": is_admin(u)}


@app.post("/api/approvals")
async def request_approval(req: Request):
    u = U(req)
    d = await body_json(req)
    kind = d.get("kind") if d.get("kind") in ("expense", "leave", "etc") else "etc"
    title = (d.get("title") or "").strip()[:200]
    if not title:
        return err("제목을 입력해 주세요.")
    amount = int(d["amount"]) if str(d.get("amount") or "").isdigit() else None
    with db() as c:
        c.execute("INSERT INTO approvals(kind,title,amount,start,end,reason,file_id,user_id,created) VALUES(?,?,?,?,?,?,?,?,?)",
                  (kind, title, amount, d.get("start"), d.get("end"), d.get("reason", "")[:3000], d.get("file_id"), u["id"], now()))
        admins = [r["id"] for r in c.execute("SELECT id FROM users WHERE active=1 AND role='admin'")]
        label = {"expense": "지출", "leave": "휴가", "etc": "기타"}[kind]
        add_notify(c, [x for x in admins if x != u["id"]], "approval", f"📝 결재 요청({label}) {u['name']}: {title}", "approvals")
    return {"ok": True}


@app.post("/api/approvals/{aid}/decide")
async def decide(aid: int, req: Request):
    u = U(req)
    if not is_admin(u):
        return err("대표만 결재할 수 있습니다.", 403)
    d = await body_json(req)
    st = d.get("status")
    if st not in ("approved", "rejected"):
        return err("승인 또는 반려를 골라 주세요.")
    with db() as c:
        a = one(c.execute("SELECT * FROM approvals WHERE id=?", (aid,)))
        if not a or a["status"] != "pending":
            return err("이미 처리된 결재입니다.")
        c.execute("UPDATE approvals SET status=?, decided_by=?, decided_at=?, comment=? WHERE id=?",
                  (st, u["id"], now(), (d.get("comment") or "")[:1000], aid))
        add_notify(c, [a["user_id"]], "approval", f"{'✅ 승인' if st == 'approved' else '↩️ 반려'}: {a['title']}", "approvals")
    return {"ok": True}


# ---------- 출퇴근 / 위치 ----------
def check_loc(d):
    try:
        lat, lng = float(d.get("lat")), float(d.get("lng"))
        if 33 <= lat <= 39.5 and 124 <= lng <= 132:
            return lat, lng
    except Exception:
        pass
    return None, None


@app.post("/api/attendance/in")
async def check_in(req: Request):
    u = U(req)
    d = await body_json(req)
    if not u["loc_consent_at"]:
        return err("먼저 위치정보 수집·이용에 동의해 주세요.", 412)
    lat, lng = check_loc(d)
    with db() as c:
        if c.execute("SELECT 1 FROM attendance WHERE user_id=? AND out_at IS NULL", (u["id"],)).fetchone():
            return {"ok": True, "already": True}
        c.execute("INSERT INTO attendance(user_id,in_at,in_lat,in_lng) VALUES(?,?,?,?)", (u["id"], now(), lat, lng))
        if lat:
            c.execute("INSERT INTO locations(user_id,lat,lng,acc,source,created) VALUES(?,?,?,?,?,?)",
                      (u["id"], lat, lng, d.get("acc"), "checkin", now()))
    return {"ok": True}


@app.post("/api/attendance/out")
async def check_out(req: Request):
    u = U(req)
    d = await body_json(req)
    lat, lng = check_loc(d)
    with db() as c:
        c.execute("UPDATE attendance SET out_at=?, out_lat=?, out_lng=? WHERE user_id=? AND out_at IS NULL", (now(), lat, lng, u["id"]))
    return {"ok": True}


@app.get("/api/attendance")
def attendance(req: Request, day: str = ""):
    u = U(req)
    day = day or datetime.now(KST).strftime("%Y-%m-%d")
    with db() as c:
        q = "SELECT a.*, us.name, us.team FROM attendance a JOIN users us ON us.id=a.user_id WHERE substr(a.in_at,1,10)=?"
        a = [day]
        if not is_leader(u):
            q += " AND a.user_id=?"
            a.append(u["id"])
        elif u["role"] == "leader":
            q += " AND us.team=?"
            a.append(u["team"])
        rs = rows(c.execute(q + " ORDER BY a.in_at", a))
        mine = one(c.execute("SELECT * FROM attendance WHERE user_id=? AND out_at IS NULL ORDER BY id DESC LIMIT 1", (u["id"],)))
    return {"ok": True, "records": rs, "working": mine}


@app.post("/api/loc")
async def post_location(req: Request):
    """출근 중 + 근무시간 + 동의한 경우에만 저장합니다. 그 외에는 버립니다."""
    u = U(req)
    d = await body_json(req)
    lat, lng = check_loc(d)
    if lat is None:
        return err("위치 값이 올바르지 않습니다.")
    with db() as c:
        working = c.execute("SELECT 1 FROM attendance WHERE user_id=? AND out_at IS NULL", (u["id"],)).fetchone()
        if not u["loc_consent_at"] or not working or not in_work_hours():
            return {"ok": True, "stored": False, "stop": True, "reason": "출근 상태·근무시간이 아니어서 저장하지 않았습니다."}
        c.execute("INSERT INTO locations(user_id,lat,lng,acc,source,created) VALUES(?,?,?,?,?,?)",
                  (u["id"], lat, lng, d.get("acc"), (d.get("source") or "app")[:10], now()))
    return {"ok": True, "stored": True, "stop": False}


@app.get("/api/map/staff")
def map_staff(req: Request):
    u = U(req)
    if not is_leader(u):
        return err("대표·팀장만 직원 위치를 볼 수 있습니다.", 403)
    day = datetime.now(KST).strftime("%Y-%m-%d")
    out = []
    with db() as c:
        c.execute("INSERT INTO loc_views(viewer_id,what,created) VALUES(?,?,?)", (u["id"], "staff_map", now()))
        q = "SELECT a.user_id, us.name, us.team, a.in_at FROM attendance a JOIN users us ON us.id=a.user_id WHERE a.out_at IS NULL"
        args = []
        if u["role"] == "leader":
            q += " AND us.team=?"
            args.append(u["team"])
        for w in rows(c.execute(q, args)):
            pts = rows(c.execute("SELECT lat,lng,created FROM locations WHERE user_id=? AND substr(created,1,10)=? ORDER BY id", (w["user_id"], day)))
            w["last"] = pts[-1] if pts else None
            w["path"] = [[p["lat"], p["lng"]] for p in pts[-300:]]
            out.append(w)
    return {"ok": True, "staff": out}


@app.get("/api/map/views")
def map_views(req: Request):
    if not is_admin(U(req)):
        return err("대표만 볼 수 있습니다.", 403)
    with db() as c:
        vs = rows(c.execute("SELECT v.*, u.name FROM loc_views v LEFT JOIN users u ON u.id=v.viewer_id ORDER BY v.id DESC LIMIT 200"))
    return {"ok": True, "views": vs}


# ---------- CCTV ----------
_cctv_cache = {"t": 0.0}


def refresh_cctv(force=False) -> str:
    key = setting("its_api_key")
    if not key:
        return "ITS 인증키가 없습니다. 설정에서 넣어 주세요."
    if not force and time.time() - _cctv_cache["t"] < 600:
        return "ok"
    try:
        minx, miny, maxx, maxy = [s.strip() for s in setting("cctv_bbox").split(",")]
    except ValueError:
        return "CCTV 범위 설정이 올바르지 않습니다."
    found = []
    for road in ("its", "ex"):  # its=국도, ex=고속도로
        qs = urllib.parse.urlencode({"apiKey": key, "type": road, "cctvType": "1", "minX": minx, "maxX": maxx,
                                     "minY": miny, "maxY": maxy, "getType": "json"})
        try:
            with urllib.request.urlopen(f"https://openapi.its.go.kr:9443/cctvInfo?{qs}", timeout=20) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            items = (data.get("response") or {}).get("data") or []
            if isinstance(items, dict):
                items = [items]
            for it in items:
                try:
                    found.append((it.get("cctvname") or "CCTV", float(it["coordy"]), float(it["coordx"]),
                                  it.get("cctvurl") or "", "traffic", f"ITS-{road}"))
                except Exception:
                    continue
        except Exception as e:  # 네트워크·키 문제
            last_err = str(e)[:120]
            if not found:
                _cctv_cache["err"] = last_err
    if found:
        with db() as c:
            c.execute("DELETE FROM cctvs WHERE source LIKE 'ITS-%'")
            c.executemany("INSERT INTO cctvs(name,lat,lng,url,kind,source,updated) VALUES(?,?,?,?,?,?,?)",
                          [(*f, now()) for f in found])
        _cctv_cache["t"] = time.time()
        return "ok"
    return "CCTV 정보를 받지 못했습니다: " + _cctv_cache.get("err", "응답 없음")


@app.get("/api/cctv")
def cctv(req: Request, refresh: int = 0):
    msg = refresh_cctv(force=bool(refresh))
    with db() as c:
        cs = rows(c.execute("SELECT * FROM cctvs ORDER BY kind, name"))
    return {"ok": True, "cctvs": cs, "message": msg}


@app.post("/api/cctv")
async def add_cctv(req: Request):
    """회사 자체 CCTV나 방범 CCTV 위치를 직접 등록 (영상 주소는 선택)."""
    if not is_admin(U(req)):
        return err("대표만 등록할 수 있습니다.", 403)
    d = await body_json(req)
    lat, lng = check_loc(d)
    if lat is None or not (d.get("name") or "").strip():
        return err("이름과 위치를 입력해 주세요.")
    with db() as c:
        c.execute("INSERT INTO cctvs(name,lat,lng,url,kind,source,updated) VALUES(?,?,?,?,?,?,?)",
                  (d["name"].strip()[:60], lat, lng, (d.get("url") or "").strip()[:500], d.get("kind") or "company", "manual", now()))
    return {"ok": True}


@app.delete("/api/cctv/{cid}")
def del_cctv(cid: int, req: Request):
    if not is_admin(U(req)):
        return err("대표만 지울 수 있습니다.", 403)
    with db() as c:
        c.execute("DELETE FROM cctvs WHERE id=? AND source='manual'", (cid,))
    return {"ok": True}


# ---------- 설정 ----------
PUBLIC_SETTINGS = ("company", "teams", "work_start", "work_end", "loc_keep_days", "loc_interval_sec", "kakao_js_key", "map_center", "cctv_bbox")


@app.get("/api/settings")
def get_settings(req: Request):
    u = U(req)
    with db() as c:
        s = {r["key"]: r["value"] for r in c.execute("SELECT * FROM settings")}
    out = {k: s.get(k, "") for k in PUBLIC_SETTINGS}
    if is_admin(u):
        out["its_api_key_set"] = bool(s.get("its_api_key"))
    return {"ok": True, "settings": out}


@app.post("/api/settings")
async def save_settings(req: Request):
    if not is_admin(U(req)):
        return err("대표만 바꿀 수 있습니다.", 403)
    d = await body_json(req)
    allowed = set(PUBLIC_SETTINGS) | {"its_api_key"}
    with db() as c:
        for k, v in d.items():
            if k not in allowed or v is None:
                continue
            v = str(v).strip()
            if k in ("work_start", "work_end") and not re.fullmatch(r"\d{2}:\d{2}", v):
                return err("근무시간은 07:00 형식으로 입력해 주세요.")
            if k == "teams":
                try:
                    lst = [t.strip() for t in json.loads(v) if t.strip()]
                except Exception:
                    lst = [t.strip() for t in v.split(",") if t.strip()]
                v = json.dumps(lst, ensure_ascii=False)
                for t in lst:
                    if not c.execute("SELECT 1 FROM rooms WHERE kind='team' AND team=?", (t,)).fetchone():
                        c.execute("INSERT INTO rooms(kind,name,team,created) VALUES('team',?,?,?)", (f"👥 {t}", t, now()))
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    if "its_api_key" in d:
        _cctv_cache["t"] = 0
    return {"ok": True}


# ---------- 유지보수 (위치 자동삭제, 백업) ----------
def maintenance_loop():
    last_backup = ""
    while True:
        try:
            keep = int(setting("loc_keep_days") or 30)
            cutoff = (datetime.now(KST) - timedelta(days=keep)).strftime("%Y-%m-%d %H:%M:%S")
            with db() as c:
                c.execute("DELETE FROM locations WHERE created<?", (cutoff,))
                c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
                c.execute("DELETE FROM notify WHERE created<?", ((datetime.now(KST) - timedelta(days=60)).strftime("%Y-%m-%d"),))
            today = datetime.now(KST).strftime("%Y%m%d")
            if today != last_backup:
                with _lock:
                    src = sqlite3.connect(DB_PATH)
                    dst = sqlite3.connect(BACKUP / f"localhub_work_{today}.db")
                    src.backup(dst)
                    dst.close()
                    src.close()
                for old in sorted(BACKUP.glob("localhub_work_*.db"))[:-14]:
                    old.unlink(missing_ok=True)
                last_backup = today
        except Exception as e:
            print("maintenance error:", e)
        time.sleep(3600)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    init_db()
    threading.Thread(target=maintenance_loop, daemon=True).start()
    import uvicorn
    print(f"로컬허브 워크 실행: http://{a.host}:{a.port}")
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning", proxy_headers=True, forwarded_allow_ips="127.0.0.1")


if __name__ == "__main__":
    main()
