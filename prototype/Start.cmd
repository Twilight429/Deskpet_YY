@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0..\v4\runtime\python-env\Scripts\pythonw.exe" (
  start "" "%~dp0..\v4\runtime\python-env\Scripts\pythonw.exe" "%~dp0pet_app.py"
  exit /b
)
set "PET_BUNDLED=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\pythonw.exe"
if exist "%~dp0..\.venv\Scripts\pythonw.exe" (
  start "" "%~dp0..\.venv\Scripts\pythonw.exe" "%~dp0pet_app.py"
  exit /b
)
if exist "%PET_BUNDLED%" (
  start "" "%PET_BUNDLED%" "%~dp0pet_app.py"
  exit /b
)
where pythonw.exe >nul 2>nul
if not errorlevel 1 (
  start "" pythonw.exe "%~dp0pet_app.py"
  exit /b
)
where pyw.exe >nul 2>nul
if not errorlevel 1 (
  start "" pyw.exe -3 "%~dp0pet_app.py"
  exit /b
)
echo Python 3.10+ with Tkinter is required. See README.md.
pause
