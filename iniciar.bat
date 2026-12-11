@echo off
rem Enciende el bot en Windows. La primera vez prepara todo solo.
cd /d "%~dp0"

set "PY="
where py >nul 2>nul
if %errorlevel%==0 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo No encontre Python.
  echo Instalalo desde https://www.python.org/downloads/
  echo y en el instalador marca la casilla "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Preparando el bot por primera vez, tarda un momento...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo No pude preparar Python. Reinstala Python desde python.org.
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo No pude instalar lo necesario. Revisa tu conexion a internet.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" bot.py
pause
