#!/usr/bin/env bash
# Stan endpointu modeli: lista modeli Bielika (/v1/models) i Basala (/basal/v1/models).
#
#   ./scripts/models.sh
#
# Ustawienia z .env: MODELS_BASE_URL, LLM_API_KEY, BASAL_API_KEY.
set -euo pipefail
source "$(dirname "$0")/_models_env.sh"

show() {
  local label="$1" url="$2" key="${3:-}"
  local out code
  out="$(mktemp)"
  if [[ -n "$key" ]]; then
    code=$(curl -sS -m 30 -o "$out" -w '%{http_code}' -H "Authorization: Bearer $key" "$url" || true)
  else
    code=$(curl -sS -m 30 -o "$out" -w '%{http_code}' "$url" || true)
  fi
  echo "== $label  ($url)  HTTP $code"
  if [[ "$code" == "200" ]]; then
    "$PY" - "$out" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
for m in d.get("data") or d.get("models") or []:
    print("  ", m.get("id") or m.get("name"), "-", m.get("description") or m.get("owned_by") or "")
PY
  else
    head -c 300 "$out"; echo
  fi
  rm -f "$out"
}

show "Bielik (OpenAI)" "$MODELS_BASE_URL/v1/models" "${LLM_API_KEY:-}"
show "Basal" "$MODELS_BASE_URL/basal/v1/models" "${BASAL_API_KEY:-}"
