@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.10+ is needed: https://www.python.org/downloads/ & echo Or download the ready-made PartScout.exe from the Releases page. & pause & exit /b 1)
if not exist .venv (
  echo Creating virtual environment...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
python launcher.py %*
pause
