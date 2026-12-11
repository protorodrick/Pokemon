@echo off
cd /d "%~dp0"
title Preparar el servidor del bot Solo Arte
if not exist .venv\Scripts\python.exe (
  echo.
  echo  Primero abre iniciar.bat al menos una vez.
  pause
  exit /b
)
echo.
echo  Esto APAGA el bot de esta laptop, COPIA el comando que crea tu servidor gratis
echo  (con tu token y tus ajustes) y abre la pagina de Oracle. Despues sigue los
echo  4 pasos que aparecen abajo.
echo.
.venv\Scripts\python.exe segundo_plano.py --preparar-servidor
pause
