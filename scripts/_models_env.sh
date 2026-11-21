#!/usr/bin/env bash
# Wspólne ustawienia skryptów modeli (bielik.sh, basal.sh, models.sh). Nie uruchamiać samodzielnie.
# Czyta .env z katalogu repo (plik jest w .gitignore, wzór w .env.example).
# Zmienne ustawione w powłoce mają pierwszeństwo: LLM_API_KEY=inny ./scripts/bielik.sh

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ "$line" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
    key="${BASH_REMATCH[1]}"
    [[ -n "${!key+x}" ]] || export "$key=${BASH_REMATCH[2]}"
  done < "$ROOT/.env"
fi

: "${MODELS_BASE_URL:?ustaw MODELS_BASE_URL w .env, np. http://<host>:<port>}"
MODELS_BASE_URL="${MODELS_BASE_URL%/}"
BASAL_URL="${BASAL_BASE_URL:-$MODELS_BASE_URL/basal}"
BASAL_URL="${BASAL_URL%/}"
BIELIK_MODEL="${BIELIK_MODEL:-SpeakLeash/bielik-4.5b-v3.0-instruct:Q8_0}"
TIMEOUT_S="${TIMEOUT_S:-300}"

PY="${PYTHON:-$(command -v python3 || command -v python || true)}"
if [[ -z "$PY" ]]; then
  echo "brak python3 (potrzebny do budowania i czytania JSON-a)" >&2
  exit 1
fi

# post_json URL PLIK_Z_ODPOWIEDZIĄ [nagłówki curl...] < ciało JSON
# Wypisuje kod HTTP. Ciało odpowiedzi trafia do pliku.
post_json() {
  local url="$1" out="$2"
  shift 2
  curl -sS -m "$TIMEOUT_S" -o "$out" -w '%{http_code}' \
    -H 'Content-Type: application/json' "$@" --data-binary @- "$url"
}
