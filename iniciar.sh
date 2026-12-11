#!/usr/bin/env bash
# Enciende el bot en Mac o Linux. La primera vez prepara todo solo.
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "No encontre Python. Instalalo desde https://www.python.org/downloads/ y vuelve a intentarlo."
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "Preparando el bot por primera vez (tarda un momento)..."
  python3 -m venv .venv || exit 1
fi

.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt || exit 1
exec .venv/bin/python bot.py
