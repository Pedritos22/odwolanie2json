#!/usr/bin/env bash
# Jednorazowa instalacja na VM oceny (Ubuntu 24.04, katalog /opt/solution): Python 3.13 w .tools/,
# zależności w .venv/ i plik języka OCR w .cache/tessdata/. Po niej ocena niczego nie pobiera.
#   bash scripts/vm_setup.sh              # Python 3.13 z PATH albo instalacja przez uv do .tools/
#   PYTHON=/sciezka/python3.13 bash scripts/vm_setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
TOOLS="$ROOT/.tools"

PY="${PYTHON:-}"
if [[ -z "$PY" ]]; then
  if [[ ! -x "$TOOLS/bin/uv" ]]; then
    curl -LsSf https://astral.sh/uv/install.sh \
      | env UV_INSTALL_DIR="$TOOLS/bin" UV_NO_MODIFY_PATH=1 sh
  fi
  export UV_PYTHON_INSTALL_DIR="$TOOLS/python"
  "$TOOLS/bin/uv" python install 3.13
  PY="$("$TOOLS/bin/uv" python find --managed-python 3.13)"
fi
echo "Python: $PY ($("$PY" --version))"

rm -rf .venv
"$PY" -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt

# Plik języka Tesseracta: ta sama ścieżka, adres i suma SHA-256 co w config/app.yaml.
.venv/bin/python - <<'EOF'
from pathlib import Path

from odwolania2json.llm.ocr_tesseract import ensure_traineddata
from odwolania2json.registry import load

cfg, _ = load()
t = cfg.ocr.tesseract
print("OCR:", ensure_traineddata(Path(t.data_dir), t.lang, t.data_url, t.data_sha256))
EOF

# Uruchamia się jako root (sudo w RUN.md): katalogi robocze muszą być zapisywalne dla obu kont.
mkdir -p input output traces .cache/llm .cache/ocr
echo "Gotowe. Test: sudo bash start.sh"
