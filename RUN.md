# DOCładny: uruchomienie (VM oceny)

Z katalogu `/opt/solution`:

```bash
sudo bash start.sh
```

- Przetwarza wszystkie pliki z `input/` (rekurencyjnie, dowolna głębokość) i zapisuje wyniki do `output/`
  z tą samą strukturą katalogów: `input/a/x.pdf` → `output/a/x.json`.
- Nie wymaga interakcji i kończy się sama (kod 0, także gdy pojedynczy plik ma błąd).
- Dokument spoza obsługiwanych typów dostaje komunikat „NIE UDAŁO SIĘ DOPASOWAĆ TYPU” i plik `{}`.
- Status każdego pliku jest na stdout i w `traces/run_summary.json`; pliki z niepewnym typem w `traces/niepewne.json`.

## Środowisko (już zainstalowane)

- Python 3.13 w `/opt/solution/.tools` (przez `uv`), zależności w `/opt/solution/.venv`.
- OCR skanów działa lokalnie na CPU: Tesseract 5 z modelem `pol` (`.cache/tessdata/pol.traineddata`).
- Żadna usługa w tle nie jest potrzebna. Komenda działa tak samo po restarcie serwera.

## Usługi zewnętrzne (klucze w `/opt/solution/.env`)

| Model | Rola | Zmienne w `.env` |
|---|---|---|
| Bielik 4.5B v3.0 instruct Q8 (SpeakLeash, Apache-2.0) | ekstrakcja pól do JSON | `MODELS_BASE_URL`, `LLM_API_KEY` |
| Basal 2.0 mini, 1.5B | typ dokumentu i pola wyboru | `BASAL_BASE_URL`, `BASAL_API_KEY` |

Oba modele działają na naszym serwerze GPU (vast.ai) i są dostępne przez API.

Tryb bez modeli (gorszy wynik, ale pełna struktura JSON): `sudo bash start.sh --no-api`
