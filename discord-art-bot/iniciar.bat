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
goto preparar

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

:preparar
if exist .venv\Scripts\pythonw.exe goto encender
echo  Instalando lo necesario. La primera vez tarda unos minutos...
py -m venv .venv
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt
rem deno lo necesita YouTube (despues, yt-dlp se actualiza solo una vez al dia)
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -U "yt-dlp[default,deno]" || .venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -U "yt-dlp[default]"

:encender
rem El bot funciona en SEGUNDO PLANO: arranca solo al prender la PC y se vuelve a abrir si se cierra.
.venv\Scripts\python.exe segundo_plano.py --instalar
if errorlevel 3 exit /b
if errorlevel 1 goto error
rem Esta ventana solo muestra lo que hace el bot: cerrarla no lo apaga (para eso esta detener.bat).
.venv\Scripts\python.exe segundo_plano.py --ver
exit /b

:actualizar
echo  Buscando la ultima version del bot...
set "BASE=https://raw.githubusercontent.com/protorodrick/Pokemon/claude/discord-art-channel-images-perluq/discord-art-bot"
for %%F in (bot.py segundo_plano.py requirements.txt .env.example detener.bat preparar_servidor.bat servidor.bat) do (
  curl.exe -fsSL --max-time 60 -o "%%F.nuevo" "%BASE%/%%F" 2>nul || goto sinactualizar
)
py -c "import ast,sys; [ast.parse(open(f,encoding='utf-8').read()) for f in sys.argv[1:]]" bot.py.nuevo segundo_plano.py.nuevo >nul 2>nul || goto sinactualizar
for %%F in (bot.py segundo_plano.py requirements.txt .env.example detener.bat preparar_servidor.bat servidor.bat) do move /y "%%F.nuevo" "%%F" >nul
echo  Listo: tienes la ultima version del bot.
echo.
exit /b

:sinactualizar
del /q *.nuevo 2>nul
echo  (No se pudo buscar actualizaciones; se usa la version que ya tienes.)
echo.
if not exist segundo_plano.py goto sinarchivos
exit /b

:sinarchivos
echo  Falta el archivo segundo_plano.py y no se pudo descargar. Revisa tu internet
echo  y vuelve a abrir iniciar.bat
pause
exit

:error
echo.
echo  Algo salio mal al encender el bot. Borra la carpeta .venv y vuelve a abrir iniciar.bat
pause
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
