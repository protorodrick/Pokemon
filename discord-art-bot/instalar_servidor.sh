#!/bin/bash
# Instala el bot "Solo Arte" en un servidor Linux (Ubuntu o Debian) para que funcione siempre.
# Lo ejecuta el script que genera preparar_servidor.bat, al crear el servidor. Se puede volver a ejecutar
# sin problema (sudo bash instalar_servidor.sh): solo completa lo que falte y vuelve a encender el bot.
#   * El bot queda en /opt/solo-arte, con su propio usuario (soloarte), sin permisos de administrador.
#   * systemd lo enciende al prender el servidor y lo vuelve a abrir si se cierra.
#   * segundo_plano.py lo mantiene actualizado (el bot, yt-dlp y él mismo), igual que en la laptop.
#   * Lo que hace el bot queda en /opt/solo-arte/bot.log
set -u
CARPETA="${SOLO_ARTE_CARPETA:-/opt/solo-arte}"
BASE="${SOLO_ARTE_URL_BASE:-https://raw.githubusercontent.com/protorodrick/Pokemon/claude/discord-art-channel-images-perluq/discord-art-bot}"
USUARIO=soloarte
paso() { echo "$(date '+%F %T')  $*"; }

[ "$(id -u)" = 0 ] || { echo "Ejecútalo como administrador: sudo bash $0"; exit 1; }
command -v apt-get >/dev/null || { echo "Este instalador necesita Ubuntu o Debian."; exit 1; }
paso "Instalando el bot Solo Arte en $CARPETA ..."

# 1) Memoria de intercambio (swap) en servidores con poca memoria, para convertir videos sin problemas
if [ "$(awk '/MemTotal/ {print $2}' /proc/meminfo)" -lt 3000000 ] && [ -z "$(swapon --show 2>/dev/null)" ]; then
  paso "Agregando 2 GB de memoria de intercambio (swap)..."
  if fallocate -l 2G /swapfile 2>/dev/null && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile; then
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  else
    rm -f /swapfile; paso "(No se pudo agregar swap; no es necesario)"
  fi
fi

# 2) Python y ffmpeg (al recién crear el servidor, el sistema puede estar actualizándose: se espera)
export DEBIAN_FRONTEND=noninteractive
APT="apt-get -q -o DPkg::Lock::Timeout=900"
for intento in 1 2 3 4 5; do
  $APT update && $APT install -y python3 python3-venv ffmpeg curl ca-certificates && break
  paso "apt falló (intento $intento); reintento en 30 segundos..."; sleep 30
done
command -v python3 >/dev/null || { paso "ERROR: no se pudo instalar Python."; exit 1; }

# 3) Usuario propio del bot y sus archivos (después se actualizan solos)
id "$USUARIO" >/dev/null 2>&1 || useradd --system --home-dir "$CARPETA" --shell /usr/sbin/nologin "$USUARIO"
mkdir -p "$CARPETA" && cd "$CARPETA" || exit 1
for archivo in bot.py segundo_plano.py requirements.txt .env.example; do
  [ -s "$archivo" ] && continue
  curl -fsSL --retry 20 --retry-delay 10 -o "$archivo.nuevo" "$BASE/$archivo" && mv "$archivo.nuevo" "$archivo" \
    || { paso "ERROR: no pude descargar $archivo"; exit 1; }
done
if [ ! -s .env ] || grep -q pega_aqui_el_token .env; then
  [ -s .env ] || cp .env.example .env
  paso "AVISO: falta el token del bot en $CARPETA/.env (el bot no podrá conectarse hasta ponerlo)."
fi

# 4) Lo que usa el bot (discord.py, ffmpeg para GIFs y videos, yt-dlp y Deno para YouTube y otras páginas)
[ -x .venv/bin/python ] || python3 -m venv .venv || { paso "ERROR: no se pudo crear el entorno de Python."; exit 1; }
PIP=".venv/bin/python -m pip install -q --disable-pip-version-check"
$PIP -U pip
$PIP -r requirements.txt || { paso "ERROR: no se pudo instalar lo que necesita el bot."; exit 1; }
$PIP -U "yt-dlp[default,deno]" || $PIP -U "yt-dlp[default]"
chown -R "$USUARIO:$USUARIO" "$CARPETA"
chmod 600 .env

# 5) Servicio: se enciende al prender el servidor y se vuelve a abrir si se cierra
if [ -d /run/systemd/system ]; then
  cat > /etc/systemd/system/solo-arte.service <<SERVICIO
[Unit]
Description=Bot Solo Arte para Discord
Wants=network-online.target
After=network-online.target

[Service]
User=$USUARIO
WorkingDirectory=$CARPETA
ExecStart=$CARPETA/.venv/bin/python $CARPETA/segundo_plano.py --servicio
Restart=always
RestartSec=5
KillMode=mixed
TimeoutStopSec=150

[Install]
WantedBy=multi-user.target
SERVICIO
  systemctl daemon-reload
  systemctl enable solo-arte >/dev/null 2>&1
  systemctl restart solo-arte
  sleep 5
  if systemctl is-active --quiet solo-arte; then
    paso "Listo: el bot está funcionando y se encenderá solo cada vez que se prenda el servidor."
  else
    paso "ERROR: el servicio no arrancó. Detalles: journalctl -u solo-arte"; exit 1
  fi
else  # (sistemas sin systemd: se abre igual, pero no arrancará solo al reiniciar el servidor)
  pkill -u "$USUARIO" -f segundo_plano.py 2>/dev/null  # (se cierra en orden: puede tardar un poco)
  for _ in $(seq 150); do pgrep -u "$USUARIO" -f segundo_plano.py >/dev/null || break; sleep 1; done
  su -s /bin/sh "$USUARIO" -c "cd '$CARPETA' && nohup .venv/bin/python segundo_plano.py >/dev/null 2>&1 &"
  paso "Listo: el bot está funcionando (este sistema no tiene systemd: no arrancará solo al reiniciar)."
fi
