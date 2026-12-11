#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -f .env ] || grep -q pega_aqui_el_token .env; then
  echo "Pega el TOKEN de tu bot (botón 'Copy' en el Developer Portal) y presiona Enter:"
  read -r TOKEN
  [ -n "$TOKEN" ] || { echo "No se pegó nada."; exit 1; }
  grep -v '^DISCORD_TOKEN=' .env.example > .env
  echo "DISCORD_TOKEN=$TOKEN" >> .env
fi
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q --disable-pip-version-check -r requirements.txt
pip install -q --disable-pip-version-check -U "yt-dlp[default,deno,curl-cffi]" || pip install -q --disable-pip-version-check -U "yt-dlp[default]"
exec python bot.py
