# DOCładny

Nasze rozwiązanie zadania **Odwołania2JSON** (HackNation 2026, wyzwanie Urzędu Zamówień Publicznych).

DOCładny dostaje folder z plikami ze sprawy odwoławczej przed KIO (PDF-y, także skany) i dla każdego pliku:

1. **rozpoznaje, co to za dokument**: odwołanie, pełnomocnictwo, potwierdzenie przelewu albo „żaden z nich”,
2. **wyciąga z niego dane** (strony postępowania, numery KRS/NIP/REGON, numer ogłoszenia, daty, kwoty, rachunki…),
3. **zapisuje JSON** dokładnie w formacie organizatora: `input/sprawa/x.pdf` → `output/sprawa/x.json`.

Dokument spoza tych trzech typów dostaje komunikat „NIE UDAŁO SIĘ DOPASOWAĆ TYPU” i pusty JSON `{}`.
Nie zgadujemy: jeśli czegoś nie ma w dokumencie, pole ma wartość `null`.

## Uruchomienie

**Na serwerze oceny** (wszystko jest już zainstalowane, szczegóły w [`RUN.md`](RUN.md)):

```bash
cd /opt/solution
sudo bash start.sh
```

Komenda przetwarza wszystkie pliki z `input/` (z podfolderami), zapisuje wyniki w `output/` i sama się kończy.
Błąd w jednym pliku nie zatrzymuje reszty.

**Na własnym komputerze** (Python 3.13+):

```bash
cp .env.example .env      # adresy i klucze do modeli
./start.sh                # Windows: start.bat; za pierwszym razem tworzy .venv i instaluje zależności
./start.sh --no-api       # bez modeli językowych: gorszy wynik, ale pełna struktura JSON
```

## Jak to działa

Każdy plik przechodzi przez pięć kroków:

| Krok | Co się dzieje |
|---|---|
| 1. Odczyt | Bierzemy tekst z PDF-a strona po stronie. Strona, która jest skanem, idzie do OCR (Tesseract, lokalnie na CPU). Odwróconą stronę obracamy. |
| 2. Rozpoznanie typu | Model decyzyjny **Basal** wybiera typ dokumentu albo „żaden z powyższych” i podaje, jak bardzo jest pewny. Typ niepewny trafia na listę do sprawdzenia (`traces/niepewne.json`). |
| 3. Wyciąganie danych | Dla każdego pola mamy kilka źródeł: wzorce (regexy) dla numerów, dat i kwot, model językowy **Bielik** dla nazw, osób i list oraz Basal dla pól z zamkniętej listy (np. powód odwołania). |
| 4. Sprawdzenie | Każda wartość musi mieć poprawny format (np. NIP to 10 cyfr, data istnieje) i musi dać się znaleźć w tekście dokumentu. Model nie może więc „wymyślić” numeru. |
| 5. Zapis | JSON w kolejności kluczy ze schematu organizatora, a obok ślad (`traces/`), który mówi, skąd wzięła się każda wartość. |

### Modele

| Rola | Model | Wielkość | Gdzie działa |
|---|---|---|---|
| Typ dokumentu i pola wyboru | Basal 2.0 mini (model decyzyjny PL/EN) | 1.5B parametrów | nasz serwer GPU, przez API |
| Wyciąganie nazw, osób, list | Bielik 4.5B v3.0 instruct Q8 (SpeakLeash, Apache-2.0) | 4.5B parametrów | nasz serwer GPU, przez API |
| OCR skanów | Tesseract 5 z modelem języka polskiego | 19 MB | lokalnie, na CPU |

Wybraliśmy małe modele, bo w finale mniejszy model daje więcej punktów. Wszystkie są open source.

## Wyniki naszych testów

F1 liczone tak jak u organizatora (każde pole JSON-a osobno, ścisła zgodność wartości):

| Zbiór | Co zawiera | F1 |
|---|---|---|
| Dane treningowe organizatora | 40 + 20 spraw, PDF-y z tekstem | 0.999 |
| Skany od UZP | 30 prawdziwych skanów | 0.956 |
| Skany symulowane | sprawy z holdoutu po wydruku i OCR | 0.965 |
| Negatywy | 79 dokumentów spoza trzech typów | 79/79 rozpoznane jako „żaden” |
| **Ślepy test** | **179 prawdziwych plików z e-Zamówień, nigdy nieużytych do strojenia** | **0.861**¹ |
| OCR przez API (LightOnOCR na GPU) | skany czytane modelem LightOnOCR zamiast Tesseracta | 0.947² |

Na danych treningowych wynik jest prawie idealny, bo na nich stroiliśmy reguły. Najuczciwszą prognozą dla
ukrytego zbioru jest ślepy test: prawdziwe odwołania, pełnomocnictwa i przelewy pobrane przez nas z platformy
e-Zamówienia, opisane ręcznie, zanim program je zobaczył. Najczęstsze błędy to dane z dalszych stron dokumentu,
nietypowe układy dwukolumnowe i wybór pełnomocnika, gdy odwołującego reprezentuje kilka osób.

¹ Pomiar sprzed ostatniej tury poprawek na prawdziwych odwołaniach; wersji końcowej na tym zbiorze nie mierzyliśmy.

² **OCR przez API.** Chcieliśmy, żeby skany czytał model LightOnOCR (open source, LightOn) na naszym serwerze GPU,
przez API. W naszych testach dawał F1 **0.947**. Serwer GPU miał jednak problemy techniczne (odpowiedź od 38 do
282 s na stronę), więc w ocenianej wersji skany czyta lokalny Tesseract. Klient OCR przez API jest w kodzie
i włącza się ustawieniem `ocr.backend: endpoint` w `config/app.yaml`.

## Nowy typ dokumentu bez zmian w kodzie

Każdy typ dokumentu to jeden plik YAML w [`config/document_types/`](config/document_types/): opis dla modelu,
słowa kluczowe, lista pól i to, skąd brać ich wartości. Wystarczy dodać plik, żeby program zaczął rozpoznawać
nowy typ i budować dla niego JSON. Gotowy przykład (odpowiedź zamawiającego na odwołanie) jest w
[`examples/document_types/kontrodwolanie.yaml`](examples/document_types/kontrodwolanie.yaml).
Poprawność wszystkich plików konfiguracji sprawdza `python -m odwolania2json.registry`.

Typ można też dodać w GUI (przycisk „+ Dodaj typ dokumentu”), które zapisuje taki sam plik YAML.

## Przejrzystość

- **Ślad dla każdego pliku** (`traces/<ścieżka>/<nazwa>.trace.json`): typ i pewność modelu, a dla każdego pola
  wartość, metoda (wzorzec, Bielik, Basal), strona i fragment tekstu, z którego pochodzi.
- **Podsumowanie przebiegu** (`traces/run_summary.json`): status każdego pliku.
- **GUI** (opcjonalne, `python -m odwolania2json.gui`, Windows: `gui.bat`; potrzebuje dodatkowo pakietów
  `fastapi` i `uvicorn`): wgrywasz PDF albo folder i widzisz typ z pewnością oraz JSON. Folder pobierzesz jako ZIP.

## Co jest w repozytorium

```
config/            typy dokumentów, słowniki, wzorce i ustawienia (config/app.yaml)
src/odwolania2json/ kod: odczyt i OCR, rozpoznanie typu, wyciąganie danych, zapis
eval/              ewaluacja F1 i pobieranie publicznych odwołań do testów
scripts/           sprawdzanie modeli, instalacja na serwerze (vm_setup.sh)
tests/             testy jednostkowe (pytest)
input/, output/    wejście i wyniki
```

Pomiary uruchamia `./pomiar.sh` (np. `./pomiar.sh testy`, `./pomiar.sh skany`); wyniki trafiają do `reports/`.

## Więcej szczegółów

Pełna dokumentacja techniczna (decyzje projektowe, kontrakty między modułami, protokół ewaluacji, historia
wyników) jest w [`docs/dokumentacja-techniczna.md`](docs/dokumentacja-techniczna.md). Odwołania typu
„README 5.2” w komentarzach kodu dotyczą sekcji tego pliku.
