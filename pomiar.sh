#!/usr/bin/env bash
# Pomiary jakości i szybkie sprawdzenie, czy wszystko działa (README 8, 13).
#
#   ./pomiar.sh                 pomoc
#   ./pomiar.sh testy           testy jednostkowe i lint, bez modeli (ok. 10 s)
#   ./pomiar.sh modele          czy Bielik i Basal odpowiadają
#   ./pomiar.sh plik X.pdf      jeden plik: typ, wynikowy JSON i skąd wzięła się każda wartość
#   ./pomiar.sh szybki          F1 na 5 sprawach z dev, sama ekstrakcja (ok. 5 min)
#   ./pomiar.sh skany           F1 na 30 prawdziwych skanach od UZP (ok. 10 min)
#   ./pomiar.sh dev             F1 na 40 sprawach dev, sama ekstrakcja (ok. 30 min)
#   ./pomiar.sh holdout         F1 na 20 sprawach holdout z klasyfikacją, jak u organizatora
#   ./pomiar.sh wszystko        testy + skany + holdout
#   ./pomiar.sh dane            pobiera najnowsze dane organizatora
#   ./pomiar.sh wyniki          lista zapisanych pomiarów i ich F1
#
# Wyniki: reports/<data>_<nazwa>.json (liczby) i reports/runs/<data>_<nazwa>/ (log, wejście,
# wyniki JSON i ślady do obejrzenia).
set -euo pipefail
cd "$(dirname "$0")"

DATA=data/hacknation-2026
DATA_REPO=https://github.com/Urzad-Zamowien-Publicznych/hacknation-2026.git
PY=.venv/bin/python
bold() { printf '\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33m%s\033[0m\n' "$*" >&2; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; }

need_venv() {
  if [[ ! -x "$PY" ]]; then
    bold "Tworzę .venv i instaluję zależności (jednorazowo)…"
    "${PYTHON:-python3}" -m venv .venv
    "$PY" -m pip install -q --upgrade pip
    "$PY" -m pip install -q -r requirements-dev.txt
  fi
}

need_env() {
  [[ -f .env ]] || warn "Brak .env: modele przez API nie zadziałają (skopiuj .env.example i uzupełnij)."
}

need_data() {
  [[ -d "$DATA/dane" ]] || fail "Brak danych organizatora w $DATA. Uruchom: ./pomiar.sh dane"
}

run_eval() {
  local name="$1"; shift
  need_venv; need_env; need_data
  local stamp dir
  stamp="$(date +%Y-%m-%d_%H%M)"
  dir="reports/runs/${stamp}_${name}"
  mkdir -p "$dir"
  bold "Pomiar „${name}”: $*"
  echo "commit $(git rev-parse --short HEAD 2>/dev/null || echo '?'), log: $dir/log.txt"
  SECONDS=0
  "$PY" -m eval.run "$@" --keep "$dir/praca" --report "reports/${stamp}_${name}.json" --errors 30 \
    2>&1 | tee "$dir/log.txt"
  echo
  bold "Podsumowanie „${name}” ($((SECONDS / 60)) min $((SECONDS % 60)) s):"
  sed -n '/^== /,/^pola z/p' "$dir/log.txt" | sed '$d'
  echo "Szczegóły: $dir/log.txt   wyniki JSON i ślady: $dir/praca/"
}

cmd_testy() {
  need_venv
  bold "Testy jednostkowe"
  "$PY" -m pytest -q
  bold "Lint i format"
  .venv/bin/ruff check . && .venv/bin/ruff format --check . | tail -1
  bold "Walidacja configu"
  "$PY" -m odwolania2json.registry | head -1
}

cmd_plik() {
  local file="${1:-}"
  [[ -n "$file" && -f "$file" ]] || fail "Podaj plik: ./pomiar.sh plik ścieżka/do/pliku.pdf"
  need_venv; need_env
  local tmp
  tmp="$(mktemp -d)"
  mkdir -p "$tmp/input/sprawa"
  cp "$file" "$tmp/input/sprawa/"
  bold "Przetwarzam $(basename "$file")…"
  "$PY" -m odwolania2json --input "$tmp/input" --output "$tmp/output" --trace "$tmp/traces"
  local out trace
  out="$(find "$tmp/output" -name '*.json' | head -1)"
  trace="$(find "$tmp/traces" -name '*.trace.json' | head -1)"
  bold "Wynikowy JSON:"
  cat "$out"
  bold "Skąd wartości (metoda, odrzuceni kandydaci):"
  "$PY" - "$trace" <<'PY'
import json, sys
t = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"strony: {len(t['pages'])}, źródła: {sorted({p['source'] for p in t['pages']})}, flagi: {t['flags']}")
c = t.get("classification") or {}
print(f"typ: {c.get('type')} (metoda {c.get('method')}, pewność {c.get('confidence')})")
for f in t["fields"]:
    ch = f["chosen"]
    how = f"{ch['method']}" if ch else "—"
    rej = [f"{r['method']}: {r['raw']!r} ({'; '.join(r['notes'])})" for r in f["rejected"] if r and r["raw"]]
    print(f"  {f['path']:<45} {str(f['value'])[:60]:<60} [{how}]")
    for r in rej:
        print(f"      odrzucone {r[:120]}")
PY
  echo "Pliki robocze: $tmp"
}

cmd_dane() {
  if [[ -d "$DATA/.git" ]]; then
    bold "Aktualizuję $DATA"
    git -C "$DATA" pull --ff-only
  else
    bold "Pobieram dane organizatora do $DATA"
    mkdir -p "$(dirname "$DATA")"
    git clone "$DATA_REPO" "$DATA"
  fi
  git -C "$DATA" log -1 --format='dane: %h %ci %s'
}

cmd_wyniki() {
  need_venv
  "$PY" - <<'PY'
import json
from pathlib import Path
rows = sorted(Path("reports").glob("*.json"))
if not rows:
    print("Brak zapisanych pomiarów (reports/*.json).")
for p in rows:
    r = json.loads(p.read_text("utf-8"))
    cls = r.get("classification") or [0, 0]
    print(f"{p.stem:<32} F1 ścisłe {r['f1_strict']:.4f}  UZP-like {r['f1_uzp']:.4f}  "
          f"plików {r['files']:<4} klasyfikacja {cls[0]}/{cls[1]}{'  (oracle)' if r.get('oracle') else ''}")
PY
}

case "${1:-}" in
  testy) cmd_testy ;;
  modele) need_env; ./scripts/models.sh ;;
  plik) shift; cmd_plik "${1:-}" ;;
  szybki) run_eval szybki --split dev --oracle --limit 5 ;;
  skany) run_eval skany --split skany --oracle ;;
  dev) run_eval dev --split dev --oracle ;;
  holdout) run_eval holdout --split holdout ;;
  wszystko) cmd_testy && run_eval skany --split skany --oracle && run_eval holdout --split holdout ;;
  dane) cmd_dane ;;
  wyniki) cmd_wyniki ;;
  ""|-h|--help|pomoc) usage ;;
  *) warn "Nieznane polecenie: $1"; usage; exit 1 ;;
esac
