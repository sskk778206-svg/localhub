@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 로컬허브 AI 본사를 https://ai.localhub.co.kr 로 엽니다.
echo 두 개의 창(사무실, 터널)을 모두 켜 두세요. 닫으면 접속이 끊깁니다.
start "로컬허브 터널 - 닫지 마세요" cloudflared tunnel run --url http://127.0.0.1:8765 localhub-ai
python run.py --web
pause
