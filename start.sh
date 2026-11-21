#!/usr/bin/env bash
# Uruchomienie: wszystkie pliki z input/ → JSON-y w output/ (README 13).
#   ./start.sh                      # domyślnie input/ → output/, ślady w traces/
#   ./start.sh --no-api             # bez modeli przez API (gorszy wynik, ale pełna struktura)
#   Domyślnie z oznaczaniem niepewności typu; bez niego: ./start_bez_niepewnosci.sh
# Pierwsze uruchomienie tworzy .venv i instaluje zależności z requirements.txt.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if [[ ! -d .venv ]]; then
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python -m odwolania2json --input input --output output --trace traces "$@"
