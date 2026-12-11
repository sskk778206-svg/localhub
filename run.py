"""로컬허브 사무실 열기.

    python run.py              # Claude Code CLI 로그인으로 실행
    python run.py --demo       # 비용 없이 화면만 시연
    python run.py --budget 5   # 임무 세션 비용 상한 $5

브라우저에서 사무실 화면이 열리고, 화면이나 터미널에서 비서실장에게 임무를 줄 수 있습니다.
"""

import argparse
import sys
import threading
import time
import webbrowser

import uvicorn

from localhub.bus import OfficeBus
from localhub.config import DEFAULT_BUDGET_USD
from localhub.engine import DemoEngine
from localhub.office_server import create_app

SAMPLE_MISSION = "다음 달 지역 농산물 축제 행사 기획안과 홍보 문구, 참가 신청 페이지를 만들어줘"


def main() -> None:
    ap = argparse.ArgumentParser(description="로컬허브 가상 사무실")
    ap.add_argument("--demo", action="store_true", help="비용 없이 미리 짜인 시나리오로 화면 시연")
    ap.add_argument("--demo-auto", action="store_true", help="데모 모드에서 샘플 임무를 자동으로 시작")
    ap.add_argument("--budget", type=float, default=DEFAULT_BUDGET_USD, help="세션 비용 상한(달러), 기본 10")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    args = ap.parse_args()

    bus = OfficeBus()
    if args.demo or args.demo_auto:
        engine, mode = DemoEngine(bus), "demo"
    else:
        from localhub.cli_engine import CliEngine
        engine, mode = CliEngine(bus, budget_usd=args.budget), "cli"

    app = create_app(bus, engine, mode)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()

    url = f"http://127.0.0.1:{args.port}"
    print(f"🏢 로컬허브 사무실이 열렸습니다: {url}  ({'데모' if mode == 'demo' else 'Claude Code CLI'} 모드)")
    if not args.no_browser:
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
