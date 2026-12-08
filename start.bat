@echo off
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
    echo No Python found. Install Python 3.10+ and tick "Add to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PY% -m venv .venv || (echo venv creation failed & pause & exit /b 1)
)

".venv\Scripts\python.exe" -c "import aiogram, aiosqlite, PIL, aiohttp" 2>nul
if errorlevel 1 (
    echo Installing requirements...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo pip install failed & pause & exit /b 1)
)

".venv\Scripts\python.exe" -m bot
pause
