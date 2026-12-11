@echo off
cd /d "%~dp0"
title Apagar bot Solo Arte
rem Apaga el bot que funciona en segundo plano y quita su inicio automatico.
rem Para volver a encenderlo, abre iniciar.bat
set "PY=py"
if exist .venv\Scripts\python.exe set "PY=.venv\Scripts\python.exe"
%PY% segundo_plano.py --detener
pause
