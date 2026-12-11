@echo off
cd /d "%~dp0"
title Bot Solo Arte

where py >nul 2>nul
if errorlevel 1 goto sinpython

rem Cada vez que se abre, baja la ultima version del bot (si no hay internet, usa la que ya tiene)
call :actualizar

if not exist .env goto pedirtoken
findstr /c:"pega_aqui_el_token" .env >nul
if not errorlevel 1 goto pedirtoken
goto arrancar

:pedirtoken
cls
echo.
echo  ==================================================================
echo    PRIMERA VEZ: pega aqui el TOKEN de tu bot y presiona Enter.
echo.
echo    1. En el Developer Portal pulsa "Reset Token" y luego "Copy".
echo    2. Haz CLIC DERECHO dentro de esta ventana (o Ctrl+V) para pegar.
echo    3. Presiona Enter.
echo  ==================================================================
echo.
set "TOKEN="
set /p "TOKEN=Token: "
if "%TOKEN%"=="" goto sintoken
findstr /v /b /c:"DISCORD_TOKEN=" .env.example > .env
>>.env echo DISCORD_TOKEN=%TOKEN%
set "TOKEN="
cls
echo.
echo  Guardado. (Si algun dia necesitas cambiarlo, borra el archivo .env)
echo.

:arrancar
if not exist .venv (
  echo  Instalando lo necesario. La primera vez tarda uno o dos minutos...
  py -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q --disable-pip-version-check -r requirements.txt
rem yt-dlp se actualiza cada vez (las paginas de video cambian seguido); deno lo necesita YouTube
pip install -q --disable-pip-version-check -U "yt-dlp[default,deno,curl-cffi]" || pip install -q --disable-pip-version-check -U "yt-dlp[default]"
echo.
echo  Iniciando el bot... (deja esta ventana abierta mientras quieras que funcione)
echo.
python bot.py
echo.
pause
exit /b

:actualizar
echo  Buscando la ultima version del bot...
set "BASE=https://raw.githubusercontent.com/protorodrick/Pokemon/claude/discord-art-channel-images-perluq/discord-art-bot"
curl.exe -fsSL --max-time 60 -o bot.py.nuevo "%BASE%/bot.py" 2>nul || goto sinactualizar
curl.exe -fsSL --max-time 60 -o requirements.txt.nuevo "%BASE%/requirements.txt" 2>nul || goto sinactualizar
curl.exe -fsSL --max-time 60 -o .env.example.nuevo "%BASE%/.env.example" 2>nul || goto sinactualizar
py -c "import ast,sys; ast.parse(open(sys.argv[1],encoding='utf-8').read())" bot.py.nuevo >nul 2>nul || goto sinactualizar
move /y bot.py.nuevo bot.py >nul
move /y requirements.txt.nuevo requirements.txt >nul
move /y .env.example.nuevo .env.example >nul
echo  Listo: tienes la ultima version del bot.
echo.
exit /b

:sinactualizar
del /q *.nuevo 2>nul
echo  (No se pudo buscar actualizaciones; se usa la version que ya tienes.)
echo.
exit /b

:sinpython
echo.
echo  Necesitas instalar Python. Se abrira la pagina de descarga.
echo  IMPORTANTE: en el instalador marca la casilla "Add Python to PATH".
echo  Cuando termine, vuelve a abrir iniciar.bat
start https://www.python.org/downloads/
pause
exit /b

:sintoken
echo.
echo  No se pego nada. Cierra esta ventana y vuelve a abrir iniciar.bat
pause
exit /b
