@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [Smile Media Studio] Khoi dong phien ban Windows...
if not exist ".venv\Scripts\python.exe" (
    echo [Smile Media Studio] Dang tao moi truong Python co lap .venv...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
start "" ".venv\Scripts\pythonw.exe" app.py
