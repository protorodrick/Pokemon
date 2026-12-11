@echo off
cd /d "%~dp0"
title Servidor del bot Solo Arte
where ssh >nul 2>nul
if errorlevel 1 goto sinssh
if not exist servidor.key goto configurar
if not exist servidor_ip.txt goto configurar
goto conectar

:configurar
cls
echo.
echo  PRIMERA VEZ: conectar esta laptop con tu servidor.
echo.
echo  1. Copia la IP de tu servidor: la que te mando el bot por mensaje privado,
echo     o en Oracle Cloud: Menu - Compute - Instances - solo-arte - "Public IP address".
set "IP="
set /p "IP=     Pegala aqui y presiona Enter: "
if "%IP%"=="" goto configurar
if exist servidor.key goto guardarip
echo.
echo  2. Busca el archivo .key que se descargo al crear el servidor (en Descargas),
echo     ARRASTRALO a esta ventana y presiona Enter:
set "LLAVE="
set /p "LLAVE=     "
if not defined LLAVE goto sinllave
set "LLAVE=%LLAVE:"=%"
if not exist "%LLAVE%" goto sinllave
del /f /q servidor.key 2>nul
copy /y "%LLAVE%" servidor.key >nul
icacls servidor.key /inheritance:r /grant:r "%USERNAME%:R" >nul

:guardarip
>servidor_ip.txt echo %IP%

:conectar
set /p IP=<servidor_ip.txt
set "IP=%IP: =%"
set SSH=ssh -i servidor.key -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 ubuntu@%IP%

:menu
cls
echo.
echo  ===== Bot Solo Arte en tu servidor (%IP%) =====
echo.
echo   1. Ver lo ultimo que hizo el bot
echo   2. Enviar los ajustes (.env) de esta laptop al servidor
echo   3. Reiniciar el bot del servidor
echo   4. Apagar el bot del servidor (para volver a usar la laptop)
echo   5. Encender el bot del servidor (y apagar el de la laptop)
echo   6. Cambiar la IP del servidor
echo   7. Salir
echo.
set "OP="
set /p "OP=  Escribe un numero y presiona Enter: "
if "%OP%"=="1" goto ver
if "%OP%"=="2" goto ajustes
if "%OP%"=="3" goto reiniciar
if "%OP%"=="4" goto apagar
if "%OP%"=="5" goto encender
if "%OP%"=="6" goto cambiarip
if "%OP%"=="7" exit /b
goto menu

:cambiarip
del /q servidor_ip.txt 2>nul
goto configurar

:ver
%SSH% "echo; echo Estado del bot: $(systemctl is-active solo-arte); echo; sudo tail -n 60 /opt/solo-arte/bot.log"
pause
goto menu

:ajustes
if not exist .env goto menu
%SSH% "sudo tee /opt/solo-arte/.env >/dev/null && sudo chown soloarte: /opt/solo-arte/.env && sudo chmod 600 /opt/solo-arte/.env && echo Listo: el bot del servidor se reinicia solo con los ajustes nuevos." < .env
pause
goto menu

:reiniciar
%SSH% "sudo systemctl restart solo-arte && echo Listo: el bot del servidor se esta reiniciando."
pause
goto menu

:apagar
%SSH% "sudo systemctl disable --now solo-arte && echo Listo: el bot del servidor esta apagado."
if errorlevel 1 goto fallo
del /q servidor.flag 2>nul
echo  El bot vuelve a funcionar en esta laptop en unos segundos (si no, abre iniciar.bat).
pause
goto menu

:encender
%SSH% "sudo systemctl enable --now solo-arte && echo Listo: el bot del servidor esta encendido."
if errorlevel 1 goto fallo
type nul > servidor.flag
echo  El bot de esta laptop se apaga solo en unos segundos (para no publicar todo dos veces).
pause
goto menu

:fallo
echo.
echo  No se pudo conectar con el servidor. Revisa que este encendido en Oracle Cloud
echo  y que la IP sea la correcta (opcion 6).
pause
goto menu

:sinllave
echo.
echo  No encontre ese archivo. Intentalo otra vez.
pause
goto configurar

:sinssh
echo.
echo  Falta el programa "ssh" de Windows. Instalalo en: Configuracion - Sistema -
echo  Caracteristicas opcionales - Agregar una caracteristica - "Cliente OpenSSH".
pause
exit /b
