#!/usr/bin/env bash
# Basal (model decyzyjny, WP2) przez POST $BASAL_BASE_URL/v1/systemone
# (bez BASAL_BASE_URL: $MODELS_BASE_URL/basal/v1/systemone).
# Zwraca dla każdego pytania wybraną opcję i skalibrowane prawdopodobieństwa.
#
#   ./scripts/basal.sh                            # przykład: rodzaj dokumentu (choice) i pełnomocnik (noul)
#   ./scripts/basal.sh "Działając w imieniu ... wnoszę odwołanie ..."
#   ./scripts/basal.sh -f pismo.txt               # tekst z pliku
#   ./scripts/basal.sh -q pytania.json "tekst"    # własne pytania: obiekt "questions" API Basala
#   ./scripts/basal.sh -r "tekst"                 # surowa odpowiedź API
#
# Typy pytań: choice (criteria: {klucz: opis}), noul (tak/nie), score, multi, act, tool.
# W trybie Ollama na serwerze: najwyżej 20 opcji na pytanie.
# Ustawienia z .env: BASAL_BASE_URL albo MODELS_BASE_URL, BASAL_API_KEY (opcjonalny), TIMEOUT_S.
set -euo pipefail
source "$(dirname "$0")/_models_env.sh"

QUESTIONS='{
  "rodzaj": {"type": "choice", "instructions": "Jaki to rodzaj dokumentu?",
             "criteria": {"odwolanie": "Odwołanie do Prezesa Krajowej Izby Odwoławczej",
                          "pelnomocnictwo": "Pełnomocnictwo do reprezentowania",
                          "przelew": "Potwierdzenie przelewu bankowego",
                          "brak": "Żaden z powyższych"}},
  "pelnomocnik": {"type": "noul", "instructions": "Czy pismo wnosi pełnomocnik w imieniu strony?"}
}'
TEXT="Działając w imieniu wykonawcy, na podstawie załączonego pełnomocnictwa, wnoszę odwołanie od czynności Zamawiającego polegającej na odrzuceniu oferty."
RAW=0

while getopts "f:q:rh" opt; do
  case "$opt" in
    f) TEXT="$(cat "$OPTARG")" ;;
    q) QUESTIONS="$(cat "$OPTARG")" ;;
    r) RAW=1 ;;
    *) sed -n '2,14p' "$0"; exit 0 ;;
  esac
done
shift $((OPTIND - 1))
[[ $# -gt 0 ]] && TEXT="$*"

auth=()
[[ -n "${BASAL_API_KEY:-}" ]] && auth=(-H "Authorization: Bearer $BASAL_API_KEY")

out="$(mktemp)"
trap 'rm -f "$out"' EXIT

code=$(
  "$PY" - "$TEXT" "$QUESTIONS" <<'PY' |
import json, sys
text, questions = sys.argv[1:3]
print(json.dumps({"state": text, "questions": json.loads(questions), "lang": "pl"}, ensure_ascii=False))
PY
  post_json "$BASAL_URL/v1/systemone" "$out" ${auth[@]+"${auth[@]}"}
)

if [[ "$code" != "200" ]]; then
  echo "HTTP $code: $(head -c 500 "$out")" >&2
  exit 1
fi
if [[ "$RAW" == 1 ]]; then
  "$PY" -m json.tool --no-ensure-ascii "$out"
  exit 0
fi
"$PY" - "$out" <<'PY'
import json, sys
resp = json.load(open(sys.argv[1], encoding="utf-8"))
for name, a in resp["answers"].items():
    kind = a.get("type")
    picked = {"choice": a.get("choice"), "noul": a.get("noul"), "score": a.get("score"),
              "multi": a.get("selected"), "act": a.get("action"), "tool": a.get("tool")}.get(kind)
    conf = a.get("confidence", a.get("set_confidence"))
    shown = f"{picked:.3f}" if isinstance(picked, float) else picked
    head = f"{name} ({kind}): {shown}"
    if isinstance(conf, (int, float)):
        head += f"  pewność {conf:.3f}"
    print(head)
    probs = sorted((a.get("probabilities") or {}).items(), key=lambda kv: -kv[1])
    for key, p in probs:
        print(f"    {p:7.4f}  {key}")
usage = resp.get("usage", {})
print(f"# {resp.get('model')}  {usage.get('latency_ms', 0) / 1000:.1f} s  "
      f"tokeny wejścia: {usage.get('input_tokens')}", file=sys.stderr)
PY
