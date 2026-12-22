@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo Please install Python 3.12 from python.org with the Windows launcher.
    pause
    exit /b 1
  )
)
if not exist ".venv\.voice-switcher-ready" (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    pause
    exit /b 1
  )
  type nul > ".venv\.voice-switcher-ready"
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
