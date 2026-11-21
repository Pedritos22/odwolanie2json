# Selekcja dokumentów w sprawach odwoławczych z użyciem Basal

> **Status:** krok 1 – ewaluacja dokładności (accuracy).
> Ten dokument opisuje cel, architekturę i **przede wszystkim sposób mierzenia jakości**.
> Dopóki ewaluacja nie przejdzie kryteriów akceptacji (sekcja 7), żaden wynik systemu nie trafia dalej bez weryfikacji przez człowieka.

---

## 1. Problem

Dostajemy folder sprawy, np. 20 plików. W środku są:

- **dokument główny** (np. odwołanie do KIO, kontrodwołanie),
- **załączniki**, na które dokument główny się powołuje (pełnomocnictwo, dowód wniesienia wadium, potwierdzenie nadania…),
- **śmieci**: pliki, o których dokument główny nigdzie nie wspomina (inne postępowania, faktury, duplikaty, robocze wersje).

System ma:

1. rozpoznać, **który plik jest dokumentem głównym** i jakiego jest typu,
2. ustalić, **które typy załączników dokument główny wymienia**,
3. przypisać każdy plik do typu i **pominąć pliki, o których dokument główny nie wspomina**,
4. wszystko, czego nie jest pewny, **oddać człowiekowi**. System nigdy nie pomija niepewnego pliku po cichu.

Typy dokumentów, których szukamy, **definiuje deweloper w konfiguracji** (sekcja 4). Dodanie nowego typu nie wymaga zmiany kodu ani trenowania modelu.

## 2. Dlaczego Basal

[Basal](https://github.com/rkinas/basal) (Remigiusz Kinas) to polsko-angielski **model decyzyjny**, a nie generatywny:

- czyta *stan* (tekst dokumentu) i odpowiada na **typowane pytanie**: `choice` (wybór jednej opcji), `noul` (tak/nie), `score`, a w nowszych wersjach także `multi`, `act`, `tool`,
- **nie generuje tekstu**: odpowiedź zawsze należy do zbioru podanych opcji (brak halucynacji poza listą),
- zwraca **prawdopodobieństwo każdej opcji** i pewność, kalibrowane tak, żeby „0,9” znaczyło ~90% trafień; od wersji 2.2 można to dokalibrować na własnych danych (`basal-calibrate`),
- działa lokalnie (Apache-2.0), więc dokumenty nie wychodzą poza infrastrukturę.

Nasz problem to w całości **klasyfikacja i decyzje tak/nie**, czyli dokładnie to, do czego Basal służy. Basal **nie wyciąga wartości** (numerów, dat, nazw). Ekstrakcja pól (KRS, NIP, numer postępowania…) to osobny, późniejszy krok i nie jest przedmiotem tej ewaluacji.

### Znane ograniczenia Basal, które bierzemy pod uwagę

| Ograniczenie | Konsekwencja dla projektu |
|---|---|
| Wrażliwość na kolejność opcji (zmniejszona, ale nie zerowa przy ≥ 3 opcjach) | Ewaluacja obejmuje permutacje kolejności opcji (sekcja 6.5) |
| Ograniczona wiedza o świecie w małych modelach, brak wiedzy o przepisach po treningu | Każdy typ dokumentu ma **definicję w konfiguracji**; nie liczymy na to, że model „zna Pzp” |
| Słaba arytmetyka | Żadnych decyzji typu „czy termin zachowano” w tym kroku |
| Długie wejścia mogą przekroczyć pamięć; limit kontekstu zależy od sprzętu | Jawna polityka przycinania tekstu (sekcja 5.1) i osobny raport dla przyciętych plików |
| Modele `omni` (obrazy) są eksperymentalne | Na wejściu wyłącznie tekst; skany idą przez OCR |
| Zbiór typów pytań i limit liczby opcji zależą od wersji modelu | Wersja modelu jest przypięta w konfiguracji; `multi` używamy tylko, jeśli wybrana wersja go wspiera |

Zalecenia autora, które przyjmujemy: **walidować na własnych dokumentach** i **decyzje o poważnych skutkach dawać do przeglądu człowiekowi**.

## 3. Jak działa pipeline

```
folder sprawy
   │
   ▼
[1] Ingest ── ekstrakcja tekstu (pdftotext / OCR / docx), hash, metadane, flagi jakości
   │
   ▼
[2] Klasyfikacja typu każdego pliku ── Basal `choice`: wszystkie typy z konfiguracji + „inny dokument”
   │
   ▼
[3] Wybór dokumentu głównego ── dokładnie jeden plik o roli `main` z pewnością ≥ progu,
   │                            w przeciwnym razie cała sprawa → przegląd
   ▼
[4] Wzmianki ── dla każdego typu załącznika: Basal `noul` na tekście dokumentu głównego:
   │            „Czy dokument wymienia lub powołuje się na: <typ>?”
   ▼
[5] Decyzja per plik ── UWZGLĘDNIJ / POMIŃ / DO_PRZEGLĄDU
   │
   ▼
manifest.json + raport
```

### Reguły decyzji (krok 5)

| Sytuacja | Decyzja |
|---|---|
| Plik = dokument główny (pewność ≥ próg) | `UWZGLĘDNIJ` |
| Typ pliku ∈ typy wymienione w dokumencie głównym, obie pewności ≥ progów | `UWZGLĘDNIJ` |
| Typ = „inny dokument” **lub** typ nie jest wymieniony, pewności ≥ progów | `POMIŃ` |
| Którakolwiek pewność < progu, pusty / nieczytelny tekst, tekst przycięty w strefie ryzyka | `DO_PRZEGLĄDU` |
| Typ wymieniony w dokumencie głównym, ale brak pasującego pliku | raport: `BRAK_ZAŁĄCZNIKA` |
| Kilka plików tego samego typu | wszystkie `UWZGLĘDNIJ` + flaga `DUPLIKAT_TYPU` |

**Zasada nadrzędna:** błąd „pominięto potrzebny plik” jest gorszy niż „uwzględniono zbędny plik”, a ten jest gorszy niż „oddano do przeglądu”. Progi dobieramy pod tę hierarchię (sekcja 6.4).

### Wzmianka to nie tylko lista „Załączniki”

Przykładowe dokumenty pokazują, że wzmianki leżą też poza listą załączników:

- odwołanie, w którym lista „Załączniki” obejmuje tylko dowód wadium i potwierdzenie nadania, a w treści stoi *„w oparciu o załączone pełnomocnictwo”*,
- odwołanie z adnotacją na samym dole: *„Do odwołania dołączono potwierdzenie wniesienia wadium…”*.

Pytanie o wzmiankę zawsze dotyczy **całego** tekstu dokumentu głównego. Zbiór testowy celowo zawiera takie przypadki (sekcja 6.2).

## 4. Konfiguracja: jakich plików szukamy

Cała wiedza o domenie siedzi w `config/document_types.yaml`. Deweloper dodaje lub usuwa typy bez zmian w kodzie.

```yaml
model:
  name: Remek/basal-...          # przypięta, konkretna wersja; zmiana wersji = ponowna ewaluacja
  endpoint: http://localhost:8000/v1/systemone
  calibration: calib/2026-11.json  # opcjonalnie, wynik basal-calibrate na zbiorze kalibracyjnym

text:
  max_tokens: 6000                 # budżet na stan; dobierz do sprzętu
  truncation: head_tail            # NIGDY sam początek, patrz 5.1

thresholds:                        # ustalane na zbiorze kalibracyjnym, NIE na testowym
  file_type: 0.90
  main_document: 0.95
  mention: 0.90

other_option:
  id: inny
  label: "Inny dokument – żaden z powyższych"

document_types:
  - id: odwolanie
    role: main
    label: "Odwołanie do Prezesa KIO"
    description: >
      Pismo wykonawcy do Prezesa Krajowej Izby Odwoławczej zaskarżające czynność
      lub zaniechanie zamawiającego; zawiera zarzuty i żądania.
      Nie zawiera oświadczenia, że stanowi kontrodwołanie.

  - id: kontrodwolanie
    role: main
    label: "Kontrodwołanie"
    description: >
      Pismo o budowie odwołania, które zawiera wyraźne oświadczenie, że stanowi
      kontrodwołanie wobec odwołania innego wykonawcy. Oświadczenie może być
      wyłącznie w dopisku na końcu dokumentu.

  - id: pelnomocnictwo
    role: attachment
    label: "Pełnomocnictwo"
    description: >
      Dokument, w którym wykonawca umocowuje osobę (adwokata, radcę prawnego,
      pracownika) do działania w jego imieniu.
    mention_question: "pełnomocnictwo udzielone przedstawicielowi Odwołującego"

  - id: dowod_wadium
    role: attachment
    label: "Dowód wniesienia wadium"
    description: "Potwierdzenie przelewu, gwarancja lub inny dowód wniesienia wadium."
    mention_question: "dowód (potwierdzenie) wniesienia wadium"

  - id: potwierdzenie_nadania
    role: attachment
    label: "Potwierdzenie nadania / przekazania odwołania"
    description: "Dowód nadania pisma (pocztowy, ePUAP, e-mail) albo przekazania kopii zamawiającemu."
    mention_question: "dokument potwierdzający nadanie lub przekazanie odwołania"

  # … wyciąg z KRS, oświadczenie o niezaleganiu, dowód uiszczenia wpisu itd.
```

Zasady pisania definicji, bo od nich zależy accuracy:

- definicja ma **odróżniać typ od najbliższego sąsiada** (odwołanie ↔ kontrodwołanie, pełnomocnictwo ↔ wyciąg z KRS z reprezentacją),
- mówi, **gdzie** w dokumencie leży rozstrzygający sygnał, jeśli nie jest oczywiste (np. dopisek na końcu),
- **każda zmiana definicji to nowa wersja konfiguracji i ponowna ewaluacja**; wyniki raportujemy razem z hashem konfiguracji.

### Pytania wysyłane do Basal

Dla każdego pliku (krok 2), pytanie `choice`:

```
stan:   [nazwa pliku – opcjonalnie, patrz 6.5] + tekst pliku
pytanie: "Jakim dokumentem jest ten plik?"
opcje:  { odwolanie: "<label> – <description>", …, inny: "Inny dokument – żaden z powyższych" }
```

Dla dokumentu głównego i każdego typu załącznika (krok 4), pytanie `noul`:

```
stan:   tekst dokumentu głównego
pytanie: "Czy dokument wymienia jako załącznik lub w treści powołuje się na: <mention_question>?"
```

`noul` per typ zamiast jednego `multi`: każdy typ dostaje własne, niezależnie kalibrowane prawdopodobieństwo, a dodanie typu nie zmienia pozostałych pytań. `multi` testujemy jako wariant w ewaluacji (sekcja 6.5).

Cały kod, który zna format żądań i odpowiedzi Basal, siedzi w jednym module (`basal_client.py`). Dokładny format API i dostępne typy pytań bierzemy z repozytorium [rkinas/basal](https://github.com/rkinas/basal) dla przypiętej wersji modelu.

## 5. Wejście i wyjście

### 5.1 Tekst plików

- PDF z warstwą tekstową → `pdftotext -layout`; brak tekstu → OCR i flaga `OCR`.
- Pusty lub prawie pusty tekst (< N znaków) → `DO_PRZEGLĄDU`, bez pytania modelu.
- **Przycinanie:** jeśli tekst przekracza budżet, bierzemy **początek + koniec** (z markerem `[…pominięto…]`). Sam początek jest niedopuszczalny: rozstrzygający sygnał bywa na końcu (dopisek o kontrodwołaniu, adnotacja o wadium). Każdy przycięty plik ma flagę `PRZYCIĘTY` i osobny wiersz w raporcie ewaluacji.

### 5.2 Manifest wynikowy

```json
{
  "case_id": "2026-0412",
  "config_hash": "sha256:…",
  "model": "Remek/basal-…",
  "main_document": { "file": "pismo_final.pdf", "type": "kontrodwolanie", "p": 0.97 },
  "mentioned_types": {
    "pelnomocnictwo":        { "p": 0.98, "mentioned": true },
    "dowod_wadium":          { "p": 0.95, "mentioned": true },
    "potwierdzenie_nadania": { "p": 0.06, "mentioned": false }
  },
  "files": [
    { "file": "skan_001.pdf", "type": "pelnomocnictwo", "p_type": 0.96, "decision": "UWZGLĘDNIJ" },
    { "file": "faktura.pdf",  "type": "inny",           "p_type": 0.99, "decision": "POMIŃ" },
    { "file": "potw.pdf",     "type": "potwierdzenie_nadania", "p_type": 0.93,
      "decision": "POMIŃ", "reason": "typ niewymieniony w dokumencie głównym" },
    { "file": "zdj.jpg",      "type": null, "decision": "DO_PRZEGLĄDU", "flags": ["OCR", "PUSTY_TEKST"] }
  ],
  "missing": []
}
```

Każda decyzja ma prawdopodobieństwa i powód. To warunek analizy błędów.

## 6. Ewaluacja: najważniejsza część tego kroku

Cel: **zmierzyć, jak często system podejmuje złą decyzję o pliku**, przy jakim pokryciu (ile robi sam, a ile oddaje człowiekowi) i jak bardzo można ufać jego pewności.

### 6.1 Jednostka i etykiety

Jednostką jest **sprawa** (folder). Każda sprawa ma plik `labels.json` przygotowany ręcznie:

```json
{
  "case_id": "syn-0007",
  "main_document": "odwolanie_v2.pdf",
  "main_type": "kontrodwolanie",
  "mentioned_types": ["pelnomocnictwo", "dowod_wadium"],
  "files": {
    "odwolanie_v2.pdf": { "type": "kontrodwolanie",      "relevant": true },
    "pelnom.pdf":       { "type": "pelnomocnictwo",      "relevant": true },
    "wadium.pdf":       { "type": "dowod_wadium",        "relevant": true },
    "nadanie.pdf":      { "type": "potwierdzenie_nadania", "relevant": false },
    "faktura_03.pdf":   { "type": "inny",                "relevant": false }
  },
  "tags": ["wzmianka_poza_lista", "mylaca_nazwa_pliku"]
}
```

- Etykiety robi człowiek. Przy niejasnych przypadkach dwie osoby niezależnie; rozbieżności rozstrzygamy i zapisujemy w `labels_notes.md`.
- **Nie generujemy etykiet modelem**, którego jakość mierzymy, ani innym modelem bez weryfikacji.

### 6.2 Zbiór danych: co musi się w nim znaleźć

| Kategoria | Po co |
|---|---|
| Typowe sprawy (dokument główny + wymienione załączniki + śmieci) | Bazowa dokładność |
| **Odwołanie vs kontrodwołanie różniące się tylko dopiskiem na końcu** | Czy model czyta cały dokument |
| Wzmianka o załączniku **poza listą „Załączniki”** (w treści, w adnotacji) | Czy wykrywanie wzmianek nie ogranicza się do listy |
| Plik właściwego typu, ale **niewymieniony** (np. potwierdzenie nadania, o którym dokument milczy) | Najważniejszy test pomijania |
| Wymieniony załącznik, którego **nie ma w folderze** | Raport `BRAK_ZAŁĄCZNIKA` |
| **Mylące nazwy plików** (`odwolanie.pdf` z kontrodwołaniem, `skan_001.pdf`) | Model nie może polegać na nazwie |
| Wymieszana kolejność sekcji, przeredagowane sformułowania (warianty z generatora) | Odporność na zmianę struktury |
| Dokument główny z **innego postępowania** w tym samym folderze | Trudny dystraktor |
| Duplikaty, wersje robocze, dwa pliki tego samego typu | Reguły duplikatów |
| Skany (OCR), puste PDF-y, bardzo długie dokumenty (przycinanie) | Ścieżki `DO_PRZEGLĄDU` |
| Typy-sąsiedzi (pełnomocnictwo ↔ odpis KRS z reprezentacją) | Macierz pomyłek |
| **Dokumenty prawdziwe (zanonimizowane)**, nie tylko syntetyczne | Syntetyka z jednego generatora (LAPFormalDoc) zawyża wynik |

Każda sprawa dostaje `tags`, a wyniki raportujemy także **per tag**. Średnia ukrywa kategorie, w których system się sypie.

### 6.3 Podział danych

- `dev`: rozwój definicji i promptów (wolno patrzeć na błędy),
- `calib`: dobór progów i `basal-calibrate`,
- `test`: **zamrożony**; uruchamiany tylko do raportu końcowego, bez poprawiania definicji pod wynik.

Dzielimy **po sprawach**, nie po plikach, a dla danych syntetycznych także **po szablonie generatora**, żeby warianty tego samego dokumentu nie trafiły jednocześnie do `dev` i `test`.

### 6.4 Metryki

**Poziom pliku: typ (krok 2)**
- accuracy, macro-F1, recall per typ,
- macierz pomyłek (zwłaszcza odwołanie ↔ kontrodwołanie i typ ↔ `inny`).

**Poziom wzmianki (krok 4)**
- precision / recall per typ załącznika, osobno dla tagu `wzmianka_poza_lista`.

**Poziom decyzji: metryki krytyczne**
- **Fałszywe pominięcie (FS):** plik `relevant=true` dostał `POMIŃ`. **Cel: 0.**
- **Fałszywe uwzględnienie (FI):** plik `relevant=false` dostał `UWZGLĘDNIJ`.
- **Pokrycie:** odsetek plików rozstrzygniętych automatycznie (nie `DO_PRZEGLĄDU`).
- **Dokładność selektywna:** accuracy liczona tylko na plikach rozstrzygniętych automatycznie.

**Poziom sprawy**
- **% spraw w pełni poprawnych:** wszystkie decyzje w folderze dobre i dobrze wybrany dokument główny. To najsurowsza i najbardziej biznesowa metryka.
- % spraw, w których cokolwiek trafiło do przeglądu.

**Kalibracja**
- ECE i Brier dla `choice` i `noul`, wykres niezawodności (reliability diagram),
- krzywa ryzyko–pokrycie (błąd vs % automatycznych decyzji) przy zmianie progu.

**Dobór progów (na `calib`):** najniższy próg, przy którym FS = 0, a dokładność selektywna ≥ celu. Na `test` progi są już zamrożone.

**Przedziały ufności:** każda metryka z 95% CI (bootstrap po sprawach). Przy 0 błędach na *n* przypadkach górna granica błędu to ok. **3/n** (reguła trzech). Żeby rzetelnie twierdzić „FS < 1%”, potrzeba **≥ 300 plików relevant** w zbiorze testowym; analogicznie ≥ 300 przypadków dla każdej kategorii, o której chcemy wydać taki werdykt.

### 6.5 Testy odporności i warianty (ablacje)

| Test | Co mierzy |
|---|---|
| **Permutacje kolejności opcji** (min. 3 losowe na plik) | % zgodnych decyzji; rozjazd = sygnał niepewności |
| **Z nazwą pliku vs bez nazwy pliku w stanie** | Czy model nie oszukuje na nazwie |
| Warianty tego samego dokumentu (wymieszane sekcje, inne sformułowania) | Spójność decyzji między wariantami |
| Przycinanie `head_tail` vs `head` vs pełny tekst | Utrata sygnału z końca dokumentu |
| `noul` per typ vs jedno `multi` (jeśli wersja wspiera) | Wybór metody wykrywania wzmianek |
| `choice` jednoetapowo vs `choice` + weryfikacja `noul` dla wybranego typu | Czy druga kontrola obniża błąd |
| Rozmiary modelu (mini / 4.5B / max / ultra) | Accuracy vs koszt i opóźnienie |
| Z kalibracją `basal-calibrate` vs bez | Wpływ kalibracji na pokrycie przy FS = 0 |

### 6.6 Punkty odniesienia (baseline)

Bez porównania liczba „97%” nic nie mówi. Raportujemy na tym samym `test`:

1. **Reguły słownikowe** (nazwa pliku + słowa kluczowe): dolna granica,
2. **LLM ogólnego przeznaczenia** z tymi samymi definicjami typów i wyjściem JSON: punkt odniesienia jakości,
3. **Basal** w wybranej konfiguracji.

### 6.7 Raport

`reports/<data>_<config_hash>/` zawiera:

- `metrics.json`: wszystkie metryki z CI, per tag i per typ,
- `confusion_matrix.csv`,
- `errors.csv`: **każdy błąd** ze ścieżką pliku, oczekiwaną i otrzymaną decyzją oraz prawdopodobieństwami (FS na górze),
- `reliability.png`, `risk_coverage.png`,
- wersję modelu, hash konfiguracji, hash zbioru danych i commit, żeby każdy wynik był odtwarzalny.

## 7. Kryteria akceptacji kroku 1 (propozycja do zatwierdzenia)

Na zamrożonym zbiorze `test`, przy progach dobranych na `calib`:

| Kryterium | Próg |
|---|---|
| Fałszywe pominięcia (FS) | **0**, przy ≥ 300 plikach relevant |
| Dokładność selektywna decyzji | **≥ 99%** (dolna granica 95% CI) |
| Odwołanie ↔ kontrodwołanie (tag dopisek na końcu) | **≥ 99%** na rozstrzygniętych automatycznie |
| Recall wzmianek poza listą „Załączniki” | **≥ 99%** |
| Zgodność przy permutacji opcji | **≥ 98%** |
| Pokrycie | raportowane; wartość minimalną ustala biznes |
| Wynik vs baseline LLM | nie gorszy na metrykach krytycznych |

Niespełnienie któregokolwiek kryterium krytycznego oznacza poprawę definicji lub progów na `dev`/`calib` i **nowy, świeży zbiór testowy** (albo nowy podział). Kolejne „podglądanie” tego samego testu zawyża wynik.

## 8. Struktura repozytorium (planowana)

```
config/
  document_types.yaml        # typy, definicje, progi – jedyne miejsce wiedzy domenowej
src/
  ingest.py                  # ekstrakcja tekstu, OCR, przycinanie, flagi
  basal_client.py            # jedyny moduł znający API Basal
  classify.py                # krok 2 – typ pliku
  mentions.py                # krok 4 – wzmianki w dokumencie głównym
  decide.py                  # krok 5 – reguły decyzji, manifest
eval/
  data/{dev,calib,test}/<case_id>/{pliki…, labels.json}
  run_eval.py                # metryki, CI, ablacje, raport
  baselines/                 # reguły słownikowe, LLM
reports/
```

Planowane uruchomienie:

```bash
# przetworzenie jednej sprawy
python -m src.run --folder ./sprawa_2026_0412 --config config/document_types.yaml

# ewaluacja
python -m eval.run_eval --split calib --tune-thresholds
python -m eval.run_eval --split test  --frozen
```

## 9. Poza zakresem kroku 1

- ekstrakcja pól (KRS, NIP, daty, numery postępowań),
- klasyfikacja zaskarżonej czynności (`czynnosc_powod_id`) i ocena zachowania terminów,
- ocena merytoryczna zarzutów.

Te elementy wejdą po zaakceptowaniu kroku 1, z własną ewaluacją na tych samych zasadach.

## 10. Źródła

- Repozytorium Basal: https://github.com/rkinas/basal
- Karta modelu `basal-1.0-4.5B` (typy pytań, format wyjścia, ograniczenia, licencja): https://huggingface.co/Remek/basal-1.0-4.5B
- Basal 2.2, kalibracja na własnych danych, rodzina modeli: https://botmonster.com/ai/basal-2-2-decision-model-learns-from-your-own-data/
