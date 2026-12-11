@echo off
cd /d "%~dp0"
where py >nul 2>nul || (echo Necesitas instalar Python desde https://www.python.org/downloads/ ^(marca "Add Python to PATH"^) & pause & exit /b)
if not exist .env (copy .env.example .env >nul & echo Se creo el archivo .env: abrelo con el Bloc de notas, pega tu token y el ID del canal, y vuelve a abrir este archivo. & notepad .env & pause & exit /b)
if not exist .venv py -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
python bot.py
pause
