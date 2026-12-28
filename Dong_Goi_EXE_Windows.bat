@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [Smile Media Studio] Bat dau dong goi ban Windows...
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
".venv\Scripts\python.exe" build_exe.py --clean
echo.
echo [HOAN TAT] Kiem tra thu muc dist\ de lay SmileMediaStudio-Windows-x64-Setup.exe va Portable ZIP!
pause
