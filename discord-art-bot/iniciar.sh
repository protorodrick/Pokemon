#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -f .env ]; then cp .env.example .env; echo "Se creó .env: ábrelo, pon tu token y el ID del canal, y vuelve a ejecutar."; exit 1; fi
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
exec python bot.py
