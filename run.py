"""로컬허브 사무실 열기.

    python run.py              # Claude Code CLI 로그인으로 실행
    python run.py --demo       # 비용 없이 화면만 시연
    python run.py --budget 5   # 임무 세션 비용 상한 $5
    python run.py --phone      # 핸드폰 등 다른 기기에서도 접속 (비밀번호 자동 생성)

브라우저에서 사무실 화면이 열리고, 화면이나 터미널에서 비서실장에게 임무를 줄 수 있습니다.
"""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import uvicorn

from localhub.bus import OfficeBus
from localhub.config import DEFAULT_BUDGET_USD
from localhub.engine import DemoEngine
from localhub.office_server import create_app

def tailscale_ip() -> str | None:
    """이 컴퓨터의 테일스케일 주소(100.x.x.x)를 찾습니다. 없으면 None."""
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.strip()
        if out:
            return out.splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            first, second = (int(x) for x in ip.split(".")[:2])
            if first == 100 and 64 <= second <= 127:  # 테일스케일 주소 범위
                return ip
    except (OSError, ValueError):
        pass
    return None


PASSWORD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".localhub_password")


def saved_password() -> str:
    """처음 한 번 6자리 비밀번호를 만들어 저장하고, 다음부터는 같은 비밀번호를 씁니다."""
    if os.path.exists(PASSWORD_FILE):
        with open(PASSWORD_FILE, encoding="utf-8") as f:
            value = f.read().strip()
        if value:
            return value
    value = f"{secrets.randbelow(10**6):06d}"
    with open(PASSWORD_FILE, "w", encoding="utf-8") as f:
        f.write(value)
    return value


WEB_PASSWORD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".localhub_password_web")


def saved_web_password() -> str:
    """인터넷 주소(ai.localhub.co.kr)용 비밀번호. 영문·숫자 12자리로 길게 만들어 따로 저장합니다."""
    if os.path.exists(WEB_PASSWORD_FILE):
        with open(WEB_PASSWORD_FILE, encoding="utf-8") as f:
            value = f.read().strip()
        if len(value) >= 12:
            return value
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    value = "".join(secrets.choice(alphabet) for _ in range(12))
    with open(WEB_PASSWORD_FILE, "w", encoding="utf-8") as f:
        f.write(value)
    return value


SAMPLE_MISSION = "다음 달 지역 농산물 축제 행사 기획안과 홍보 문구, 참가 신청 페이지를 만들어줘"


def main() -> None:
    ap = argparse.ArgumentParser(description="로컬허브 가상 사무실")
    ap.add_argument("--demo", action="store_true", help="비용 없이 미리 짜인 시나리오로 화면 시연")
    ap.add_argument("--demo-auto", action="store_true", help="데모 모드에서 샘플 임무를 자동으로 시작")
    ap.add_argument("--budget", type=float, default=DEFAULT_BUDGET_USD, help="세션 비용 상한(달러), 기본 10")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    ap.add_argument("--phone", action="store_true",
                    help="핸드폰 등 다른 기기(테일스케일)에서도 접속 가능하게 열기. 비밀번호가 필요해짐")
    ap.add_argument("--password", default=os.environ.get("LOCALHUB_PASSWORD"),
                    help="--phone 접속 비밀번호 (없으면 6자리 숫자를 만들어 .localhub_password 에 저장)")
    ap.add_argument("--web", action="store_true",
                    help="인터넷 주소(Cloudflare 터널, ai.localhub.co.kr)로 접속받기. 12자리 비밀번호 필요")
    args = ap.parse_args()

    password = None
    host = "127.0.0.1"  # 기본: 이 컴퓨터에서만 접속
    if args.web:
        # 터널은 이 컴퓨터 안에서 접속하므로 127.0.0.1에만 열고, 긴 비밀번호를 겁니다.
        password = args.password if args.password and len(args.password) >= 12 else saved_web_password()
    elif args.phone:
        host = "0.0.0.0"
        password = args.password or saved_password()

    bus = OfficeBus()
    if args.demo or args.demo_auto:
        engine, mode = DemoEngine(bus), "demo"
    else:
        from localhub.cli_engine import CliEngine
        engine, mode = CliEngine(bus, budget_usd=args.budget), "cli"

    app = create_app(bus, engine, mode, password=password)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=args.port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()

    url = f"http://127.0.0.1:{args.port}"
    print(f"🏢 로컬허브 사무실이 열렸습니다: {url}  ({'데모' if mode == 'demo' else 'Claude Code CLI'} 모드)")
    if args.web:
        print("\n🌐 인터넷 주소로 접속하기 (터널 창도 켜져 있어야 합니다)")
        print("   주소: https://ai.localhub.co.kr")
        print(f"   비밀번호: {password}")
        print("   비밀번호를 5번 틀리면 15분 동안 잠깁니다.\n")
        if not args.no_browser:
            threading.Timer(1.0, lambda: webbrowser.open(f"{url}/login?key={password}")).start()
    elif args.phone:
        ts = tailscale_ip()
        print("\n📱 핸드폰에서 접속하기")
        if ts:
            print(f"   핸드폰 브라우저 주소: http://{ts}:{args.port}")
        else:
            print(f"   테일스케일 주소를 찾지 못했습니다. 테일스케일 앱에서 이 컴퓨터의 100.x.x.x 주소를 확인해")
            print(f"   핸드폰 브라우저에 http://100.x.x.x:{args.port} 처럼 입력하세요.")
        print(f"   비밀번호: {password}")
        print("   (핸드폰에도 테일스케일 앱이 켜져 있어야 합니다)\n")
        if not args.no_browser:  # 이 컴퓨터 브라우저는 비밀번호를 자동으로 넣어 엽니다
            threading.Timer(1.0, lambda: webbrowser.open(f"{url}/login?key={password}")).start()
    elif not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    if args.demo_auto:
        time.sleep(2)
        engine.submit(SAMPLE_MISSION)

    try:
        if sys.stdin.isatty():
            print("터미널에서도 임무를 입력할 수 있습니다. ('새세션' = 새로 시작, Ctrl+C = 종료)")
            while True:
                text = input("\n임무> ").strip()
                if not text:
                    continue
                if text in ("새세션", "/new"):
                    engine.reset() if not engine.busy else print("진행 중인 임무가 끝난 뒤에 가능합니다.")
                elif not engine.submit(text):
                    print("비서실장이 다른 임무를 처리 중입니다. 끝나면 다시 지시해 주세요.")
        else:
            while True:
                time.sleep(3600)
    except (KeyboardInterrupt, EOFError):
        print("\n사무실을 닫습니다. 수고하셨습니다!")


if __name__ == "__main__":
    main()
