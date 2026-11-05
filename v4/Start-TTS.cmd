@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0runtime\python-env\Scripts\pythonw.exe" (
  echo The dedicated TTS runtime is missing. See README-TTS.md.
  pause
  exit /b 1
)
start "" "%~dp0runtime\python-env\Scripts\pythonw.exe" "%~dp0tts_studio.py" --warmup
