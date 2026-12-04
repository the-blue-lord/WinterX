@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Create it with: py -m venv .venv
    pause
    exit /b 1
)

if not exist ".env" (
    echo .env file not found. Add your Discord and MariaDB settings first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" bot.py
set "BOT_EXIT_CODE=%ERRORLEVEL%"

echo.
if not "%BOT_EXIT_CODE%"=="0" (
    echo The bot stopped with exit code %BOT_EXIT_CODE%.
)
pause
exit /b %BOT_EXIT_CODE%
