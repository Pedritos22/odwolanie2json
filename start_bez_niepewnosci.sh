#!/usr/bin/env bash
# Jak start.sh, ale bez oznaczania niepewności typu dokumentu (README 13).
#   ./start_bez_niepewnosci.sh               # input/ → output/, ślady w traces/
#   ./start_bez_niepewnosci.sh --no-api      # bez modeli przez API
exec "$(dirname "$0")/start.sh" --no-uncertainty "$@"
