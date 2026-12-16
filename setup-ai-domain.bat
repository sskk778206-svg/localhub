@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  ai.localhub.co.kr 연결 준비 (처음 한 번만)
echo ============================================
echo.
echo [1/4] Cloudflare 터널 프로그램(cloudflared) 설치
where cloudflared >nul 2>nul
if errorlevel 1 (
  winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
  echo.
  echo 설치가 끝났습니다. 이 창을 닫고 setup-ai-domain.bat 을 한 번 더 실행하세요.
  pause
  exit /b
)
echo    이미 설치되어 있습니다.
echo.
echo [2/4] Cloudflare 로그인 - 브라우저가 열리면 localhub.co.kr 을 고르고 Authorize 를 누르세요.
cloudflared tunnel login
if errorlevel 1 goto fail
echo.
echo [3/4] 터널 만들기 (이름: localhub-ai)
cloudflared tunnel create localhub-ai
echo.
echo [4/4] ai.localhub.co.kr 주소를 터널에 연결
cloudflared tunnel route dns localhub-ai ai.localhub.co.kr
if errorlevel 1 goto fail
echo.
echo 완료! 이제 start-ai-web.bat 을 두 번 클릭하면 https://ai.localhub.co.kr 로 접속됩니다.
pause
exit /b

:fail
echo.
echo 문제가 생겼습니다. 이 창의 빨간/영문 메시지를 캡처해서 Claude에게 보여주세요.
pause
