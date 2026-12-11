@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Installing LocalHub packages...
python -m pip install -r requirements.txt
echo.
echo Done. Double-click start-phone.bat to open the office.
pause
