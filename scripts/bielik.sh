#!/usr/bin/env bash
# Bielik (generatywny LLM, ADR-1) przez API zgodne z OpenAI: POST $MODELS_BASE_URL/v1/chat/completions.
# Odpowiedź wymuszona schematem JSON (response_format: json_schema).
#
#   ./scripts/bielik.sh                           # przykład: miejscowość, data, numer BZP
#   ./scripts/bielik.sh "Gdańsk, dnia 3 września 2026 r. ..."
#   ./scripts/bielik.sh -f pismo.txt              # tekst z pliku
#   ./scripts/bielik.sh -s schemat.json "tekst"   # własny schemat JSON odpowiedzi
#   ./scripts/bielik.sh -p "Prompt systemowy" "tekst"
#   ./scripts/bielik.sh -r "tekst"                # surowa odpowiedź API
#
# Ustawienia z .env: MODELS_BASE_URL, LLM_API_KEY (klucz do Bielika), BIELIK_MODEL, TIMEOUT_S.
set -euo pipefail
source "$(dirname "$0")/_models_env.sh"
: "${LLM_API_KEY:?ustaw LLM_API_KEY (klucz do Bielika) w .env}"

SYSTEM="Wyciągasz dane z pism. Daty w formacie YYYY-MM-DD. Jeśli informacji nie ma w tekście, wpisz null – nie zgaduj."
SCHEMA='{"type":"object","properties":{"miejscowosc":{"type":["string","null"]},"data":{"type":["string","null"]},"numer_bzp":{"type":["string","null"]}},"required":["miejscowosc","data","numer_bzp"]}'
TEXT="Gdańsk, dnia 3 września 2026 roku. Numer ogłoszenia o zamówieniu: 2026/BZP 00123456/01."
RAW=0

while getopts "f:s:p:rh" opt; do
  case "$opt" in
    f) TEXT="$(cat "$OPTARG")" ;;
    s) SCHEMA="$(cat "$OPTARG")" ;;
    p) SYSTEM="$OPTARG" ;;
    r) RAW=1 ;;
    *) sed -n '2,13p' "$0"; exit 0 ;;
  esac
done
shift $((OPTIND - 1))
[[ $# -gt 0 ]] && TEXT="$*"

out="$(mktemp)"
trap 'rm -f "$out"' EXIT

start=$(date +%s)
code=$(
  "$PY" - "$BIELIK_MODEL" "$SYSTEM" "$TEXT" "$SCHEMA" <<'PY' |
import json, sys
model, system, text, schema = sys.argv[1:5]
print(json.dumps({
    "model": model,
    "temperature": 0,
    "response_format": {"type": "json_schema",
                        "json_schema": {"name": "odpowiedz", "schema": json.loads(schema)}},
    "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
}, ensure_ascii=False))
PY
  post_json "$MODELS_BASE_URL/v1/chat/completions" "$out" -H "Authorization: Bearer $LLM_API_KEY"
)
elapsed=$(( $(date +%s) - start ))

if [[ "$code" != "200" ]]; then
  echo "HTTP $code: $(head -c 500 "$out")" >&2
  exit 1
fi
if [[ "$RAW" == 1 ]]; then
  "$PY" -m json.tool --no-ensure-ascii "$out"
  exit 0
fi
"$PY" - "$out" "$elapsed" <<'PY'
import json, sys
resp = json.load(open(sys.argv[1], encoding="utf-8"))
choice = resp["choices"][0]
content = choice["message"]["content"]
try:
    print(json.dumps(json.loads(content), ensure_ascii=False, indent=2))
except ValueError:
    print(content)
usage = resp.get("usage", {})
print(f"# {resp.get('model')}  {sys.argv[2]} s  tokeny: {usage.get('prompt_tokens')} + "
      f"{usage.get('completion_tokens')}  finish: {choice.get('finish_reason')}", file=sys.stderr)
PY
