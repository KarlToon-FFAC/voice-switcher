@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt "pyinstaller>=6.10,<7"
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m voice_switcher.icon
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name VoiceSwitcher --icon voice-switcher.ico --collect-all _sounddevice_data --hidden-import pystray._win32 main.py
if errorlevel 1 exit /b 1
echo Built dist\VoiceSwitcher.exe
