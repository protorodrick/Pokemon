@echo off
cd /d "%~dp0"
title Actualizar bot Solo Arte
echo.
echo  Descargando la ultima version del bot (tu token y ajustes se conservan)...
echo.
set "BASE=https://raw.githubusercontent.com/protorodrick/Pokemon/claude/discord-art-channel-images-perluq/discord-art-bot"
for %%F in (bot.py segundo_plano.py requirements.txt .env.example iniciar.bat detener.bat preparar_servidor.bat servidor.bat) do (
  curl.exe -fsSL -o "%%F.nuevo" "%BASE%/%%F" || goto fallo
)
for %%F in (bot.py segundo_plano.py requirements.txt .env.example iniciar.bat detener.bat preparar_servidor.bat servidor.bat) do move /y "%%F.nuevo" "%%F" >nul
echo  Actualizado. Encendiendo el bot...
echo.
call iniciar.bat
exit /b

:fallo
del /q *.nuevo 2>nul
echo.
echo  No se pudo descargar la actualizacion. Revisa tu internet e intentalo de nuevo.
pause
exit /b
