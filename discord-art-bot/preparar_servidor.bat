@echo off
cd /d "%~dp0"
title Preparar el servidor del bot Solo Arte
if not exist .venv\Scripts\python.exe (
  echo.
  echo  Primero abre iniciar.bat al menos una vez.
  pause
  exit /b
)
rem Primero, la ultima version (si no hay internet, se usa la que ya tiene)
set "BASE=https://raw.githubusercontent.com/protorodrick/Pokemon/claude/discord-art-channel-images-perluq/discord-art-bot"
curl.exe -fsSL --max-time 60 -o segundo_plano.py.nuevo "%BASE%/segundo_plano.py" 2>nul && .venv\Scripts\python.exe -c "import ast; ast.parse(open('segundo_plano.py.nuevo', encoding='utf-8').read())" >nul 2>nul && move /y segundo_plano.py.nuevo segundo_plano.py >nul
del /q segundo_plano.py.nuevo 2>nul
echo.
echo  Esto COPIA el comando que prepara tu cuenta de Oracle (con tu token y tus
echo  ajustes) y abre la pagina de Oracle. El bot sigue funcionando en esta laptop.
echo  Despues sigue los pasos que aparecen abajo.
echo.
.venv\Scripts\python.exe segundo_plano.py --preparar-servidor
pause
