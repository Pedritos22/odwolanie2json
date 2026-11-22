# DOCładny

**DOCładny** to nasz projekt na zadanie **Odwołania2JSON** (HackNation 2026, wyzwanie UZP); repozytorium nazywa się `odwolanie2json`, a pakiet Pythona `odwolania2json` (nazwa techniczna w kodzie i komendach).

Aplikacja, która bierze pliki PDF ze sprawy odwoławczej KIO, **rozpoznaje rodzaj każdego dokumentu** (odwołanie, pełnomocnictwo, potwierdzenie przelewu albo „nie nasz dokument”) i **wyciąga z niego dane do JSON** w schemacie organizatora.

Zadanie: [Urzad-Zamowien-Publicznych/hacknation-2026](https://github.com/Urzad-Zamowien-Publicznych/hacknation-2026) (hackathon HackNation 2026, wyzwanie UZP).

> **Status (2026-11-21):** pipeline działa end-to-end: ingest z lokalnym OCR, typ dokumentu i decyzje przez Basala, ekstrakcja przez Bielika, regexy z configu, normalizacja z kontrolą zakotwiczenia w tekście, CLI, `start.sh`/`start.bat` i ewaluacja F1 (`eval/run.py`). Uwzględnia FAQ v1.0, ustalenia z organizatorami z 2026-11-21 (sekcja 11.1) i dane z commita `84cc976`.
> Ten plik jest **jedynym źródłem prawdy** dla ludzi i agentów. Kto zmienia kontrakt, zmienia też ten plik (sekcja 10).

**Spis treści**
1. [Zadanie i ocena](#1-zadanie-i-ocena)
2. [Twarde wymagania](#2-twarde-wymagania-checklista)
3. [Co wiemy o danych](#3-co-wiemy-o-danych)
4. [Format wyjścia](#4-format-wyjścia)
5. [Architektura](#5-architektura)
6. [Konfiguracja typów dokumentów](#6-konfiguracja-typów-dokumentów)
7. [Kontrakty między modułami](#7-kontrakty-między-modułami)
8. [Ewaluacja](#8-ewaluacja)
9. [Pakiety pracy](#9-pakiety-pracy-dla-agentów)
10. [Zasady współpracy](#10-zasady-współpracy-agentów)
11. [Otwarte pytania i decyzje](#11-otwarte-pytania-i-decyzje)
12. [Struktura repozytorium](#12-struktura-repozytorium)
13. [Uruchomienie](#13-uruchomienie)
14. [Czego NIE robimy](#14-czego-nie-robimy-i-dlaczego)
15. [Źródła](#15-źródła)

---

## 1. Zadanie i ocena

Wejście: folder `input/` z podfolderami spraw (`input/case1/*.pdf`, …).
Wyjście: folder `output/` o **tej samej strukturze**, w którym **każdy rozpoznany plik ma JSON o tej samej nazwie** (`input/case1/x.pdf` → `output/case1/x.json`).

Dla każdego pliku:
1. rozpoznaj typ: `odwolanie` | `pelnomocnictwo` | `przelew` | **brak dopasowania** (dokument spoza tych klas, „negatyw”),
2. dla trzech klas wyciągnij dane zgodnie ze schematem z `oczekiwane-json/` i zapisz JSON **ściśle zgodny z formatem**,
3. dla negatywu zgłoś na etapie klasyfikacji **„nie udało się dopasować typu”** i zapisz **pusty JSON `{}`** o nazwie pliku (ustalenie z organizatorami, sekcja 11.1, Q1).

**Ocena:**

| Etap | Kryterium | Waga |
|---|---|---|
| Preselekcja | F1 na ukrytym zbiorze testowym | **100%** |
| Finał | F1 na ukrytym zbiorze testowym | 50% |
| Finał | „Moc” modelu LLM: **im mniejszy model (parametry), tym więcej punktów** | 1–20 pkt |
| Finał | Dodawanie nowych typów dokumentów i pól **przez konfigurację, bez zmian w kodzie** | 1–20 pkt |
| Finał | Dodatki (GUI, transparentność ekstrakcji…) | 1–10 pkt |

Wniosek dla priorytetów: **najpierw F1 ekstrakcji**, potem konfigurowalność, potem mały model, na końcu GUI.

## 2. Twarde wymagania (checklista)

Każdy merge do `main` musi zachowywać wszystkie poniższe punkty.

- [ ] **Python 3.13+**, zależności w `requirements.txt` (instalacja przez `pip install -r requirements.txt`).
- [ ] **Tylko open source**, w tym modele językowe **open-weight**, które da się też zainstalować lokalnie, bez opłat licencyjnych.
- [ ] Maszyna testowa: **zwykły laptop (16 GB RAM, Intel i7, bez GPU), z internetem, bez limitu czasu.**
- [ ] **Żadnego modelu nie instalujemy lokalnie.** Wszystkie modele (LLM, Basal) działają **przez API**: usługodawca i serwer w UE/EOG, endpoint **publicznie dostępny z internetu**. Wyjątek: OCR działa lokalnie na CPU (ADR-2). Klucz API dostarczamy razem z rozwiązaniem (jak, nie wyciekając go: Q6).
- [ ] Foldery `input/` i `output/` w katalogu głównym repo. `output/` odwzorowuje drzewo `input/`.
- [ ] **Nazwa JSON = nazwa pliku wejściowego** ze zmienionym rozszerzeniem (sekcja 4.1).
- [ ] Negatyw: komunikat „nie udało się dopasować typu” i **plik JSON z `{}`** (Q1, ADR-6).
- [ ] JSON **ściśle zgodny z formatem** schematu: klucze, zagnieżdżenie, typy (sekcja 4.2).
- [ ] **CLI z instrukcją** (wymagane) oraz wrapper `start.bat` (Windows) i `start.sh`.
- [ ] **Nie wymyślamy danych.** Brak informacji w dokumencie daje `null` tam, gdzie schemat to dopuszcza.
- [ ] **Skany obsługujemy przez OCR** (wymóg FAQ). Według UZP na teście mogą być skany prawdziwych dokumentów (Q9), więc OCR jest ścieżką równorzędną z warstwą tekstową, a nie awaryjną. OCR działa **lokalnie na CPU** (Tesseract, ADR-2); przez API idą tylko modele językowe.
- [ ] Nowe typy i pola dodaje się **wyłącznie konfiguracją** (sekcja 6).
- [ ] GUI jest opcjonalne. Ideał: wgranie PDF, uruchomienie, widok obok siebie (dokument | JSON).
- [ ] Zgłoszenie: tytuł projektu i link do GitHuba z działającym prototypem. Mile widziane: dokumentacja techniczna z **opisem użytego LLM** i wyniki własnych testów.

## 3. Co wiemy o danych

Zweryfikowane na repo organizatora, commit `e8b7a67` (2026-11-21, 13:54). Skrypty analizy powstaną w WP7. Do tego czasu liczby są z jednorazowej analizy.

### 3.1 Zbiór treningowy `dane/`

- **60 spraw** (`przyklad_01` … `przyklad_60`). FAQ i prezentacja podają 39, bo organizatorzy dorobili 2026-11-21 kilkanaście większych przykładów. Wcześniejszy `ground_truth.yaml` usunięto (były to scalone pliki JSON), nie szukamy go.
- Każda sprawa ma **3 PDF-y i 3 JSON-y referencyjne**. Wyjątek: w sprawach `04`, `10`, `24` i `37` leży czwarty PDF bez JSON-a, czyli negatyw (3.2):

  | PDF | JSON referencyjny | Strony | Uwagi |
  |---|---|---|---|
  | `odwolanie.pdf` | `odwolanie.json` | 2 (36×), 3 (3×), 10 (6×), 11 (15×) | dane kluczowe są na stronach 1–3 |
  | `pelnomocnictwo.pdf` | `pelnomocnictwo.json` | 1 (59×), 2 (1×) | |
  | `potwierdzenie_przelewu.pdf` | **`przelew.json`** | 1 | w zbiorze treningowym nazwa JSON-a ≠ nazwa PDF-a, my i tak zapisujemy `potwierdzenie_przelewu.json` |

- **Wszystkie odwołania, pełnomocnictwa i przelewy w `dane/` mają warstwę tekstową** (co najmniej 586 znaków). Bez warstwy tekstowej są tylko 3 negatywy (3.2). Pierwsza odpowiedź organizatorów mówiła, że test też nie ma skanów, ale UZP to zmieniło: mogą się pojawić skany prawdziwych dokumentów (Q9).
- **Nazwy plików są identyczne we wszystkich 60 sprawach.** Na teście mogą być losowe (organizatorzy tego nie wykluczają). Klasyfikator, który patrzy na nazwę, ma 100% na treningu i nic nie wie na teście. Stąd zasada Z1 w sekcji 10.
- **Dane są syntetyczne**: identyfikatory z prefiksem `999…`, e-maile `@….example`, przewidywalne szablony. Przykłady w `oczekiwane-json/` wyglądają na prawdziwe (STRABAG, Filharmonia Pomorska, FAMBUD, prawdziwe formaty KRS `0000…`).
- **Zbiór testowy też jest syntetyczny**, wygenerowany na podstawie prawdziwych spraw (organizatorzy). To ten sam rodzaj danych, ale **nowe dokumenty**, więc możliwe są nowe warianty sformułowań i układu. Nie przeuczamy reguł pod konkretny szablon (zasada Z3). FAQ: wgląd w dane testowe jest możliwy na stoisku UZP (zadanie dla ludzi, sekcja 11).
- **Dwie partie danych z różnymi cechami** (potwierdzone przez organizatorów: druga partia to „większe przykłady” dorobione 2026-11-21).

  | Partia | Odwołanie | Sumy kontrolne NIP/REGON |
  |---|---|---|
  | `przyklad_01`–`39` | 2–3 strony, < 10 tys. znaków | liczone, ale przy reszcie 10 generator wpisuje `0`, co w prawdziwym NIP-ie jest niemożliwe (10 przypadków) |
  | `przyklad_40`–`60` | **10–11 stron**, > 10 tys. znaków | **w większości losowe** (35 z 45 NIP-ów odwołań niepoprawnych) |

  Wniosek: **suma kontrolna jest tylko słabym sygnałem** przy wyborze kandydata. Nigdy nie odrzuca ani nie poprawia wartości odczytanej dosłownie z tekstu. Podział na `dev` i `holdout` musi być warstwowy po partiach (8.1).
- Kolejność sekcji bywa różna: w `przyklad_04` „Zamawiający” stoi przed „Odwołującym”.
- Sprawy są spójne wewnętrznie (sprawdzone na 60/60):
  - NIP mocodawcy jest równy NIP-owi Odwołującego,
  - pełnomocnik z odwołania jest na liście pełnomocników,
  - numer postępowania występuje w tytule przelewu.

### 3.2 Negatywy

Organizator dodał negatywy 2026-11-21 („nie powinny zostać sklasyfikowane”). Unikalnych treści jest **11** (sprawdzone po sha256):

| Rodzaj | Pliki w `dane/negatywne/` | Uwagi |
|---|---|---|
| ogłoszenia TED | `2025-OJS107-00364525-pl-ts.pdf` (i identyczny `…-ts-1.pdf`), `2025_S 112-383751.pdf`, `2025_S 188-641009.pdf` | ta sama dziedzina (zamawiający, numer TED, numer postępowania), więc trudne negatywy |
| ogłoszenie BZP | `2025_BZP 00143067_01.pdf` | jak wyżej |
| postanowienie KIO | `KIO_KIO 2617-21.pdf` | sygnatura, strony, zamawiający |
| materiał szkoleniowy o postępowaniu odwoławczym | `2020_03_21-22prowadzenie_postepowania_odwolawczego.pdf` | słownictwo odwołań |
| dokumenty spoza dziedziny | `Broszura_JPK_FA(2).pdf`, `16_komisja_ds._regulacji_wynagrodzeń.pdf` | |
| **skany bez warstwy tekstowej** (15–63 znaki) | `1648041143_1647951357decyzja-ministrasportu-pzn.pdf`, `Decyzja-Ministra-Sportu-i-Turystyki1.pdf`, `Minister-Sprawiedliwosci-pismo-RDSSP-z-11.03.2024-r..pdf` | bez OCR nie da się ich rozpoznać, ale wynik i tak ma być `{}` (4.2) |

- **Negatywy wewnątrz spraw**: `przyklad_04` (`2025_S 112-383751.pdf`), `przyklad_10` (`2025-OJS107-00364525-pl-ts.pdf`), `przyklad_24` (`prowadzenie_postepowania_odwolawczego.pdf`) i `przyklad_37` (`2025_BZP 00143067_01.pdf`). To kopie plików z `dane/negatywne/`. Ewaluacja traktuje każdy PDF bez JSON-a referencyjnego jako negatyw.
- `szablon-aplikacja/input/case1/negatywny przyklad.pdf` to ten sam plik co `2025-OJS107-00364525-pl-ts.pdf`.
- Dalsze negatywy (WP10) zbieramy z rodzajów spoza tej listy, żeby klasyfikator nie nauczył się 11 konkretnych plików. Stan: 68 plików z publicznych źródeł (3.6).

### 3.3 Skany

**`dane/skany/`** (commit `eb1ab44`): 30 prawdziwych skanów bez warstwy tekstowej z referencjami JSON, po 10 w `odwolania/` (4–7 stron), `pelnomocnictwa/` i `potwierdzenia/` (po 1 stronie). Układ `NNNN/NNNN.pdf` + `NNNN.json`. To nasz zbiór ewaluacyjny dla OCR i dla dokumentów spoza generatora: `python -m eval.run --split skany`. Uwaga: w `potwierdzenia/0001` pole `z_rachunku` ma prefiks `PL`, a `na_rachunek` nie, więc zapis rachunków w referencjach nie jest jednolity.

Od commita `84cc976` w części spraw potwierdzenie przelewu nazywa się `przelew.pdf` zamiast `potwierdzenie_przelewu.pdf`. Organizator poprawił też zapis id 6 w sprawach 23, 25, 44 i 55, więc `eval/reference_fixes.yaml` jest już tylko zabezpieczeniem.

`szablon-aplikacja/input/case1/przyklad odwolanie.pdf` to **7-stronicowy skan bez warstwy tekstowej** (0 znaków), bez referencji. Plik wynikowy `przyklad odwolanie.json` w szablonie ma 0 bajtów (zaślepka, nie wzorzec).

### 3.4 Pola: skąd bierze się wartość

Kolumna „Źródło” mówi, jak trudne jest pole:
- **dosłownie**: wartość występuje w tekście PDF-a (po scaleniu białych znaków),
- **normalizacja**: wartość jest w tekście w innej postaci,
- **wyprowadzone**: wartości nie ma w tekście, trzeba ją ustalić.

Liczby pochodzą ze zbioru treningowego.

**Odwołanie** (`odwolanie.json`)

| Pole | Typ | `null` w treningu | Źródło | Uwagi |
|---|---|---|---|---|
| `OdwolanieKIO.data` | data ISO / null | 15/60 | normalizacja | z nagłówka „Gdańsk, dnia 3 września 2026 roku” → `2026-09-03`. `null`, gdy w nagłówku nie ma takiej linii |
| `OdwolanieKIO.czynnosc_dzien` | data ISO / null | 0/60 | normalizacja | data czynności dla **pierwszego** zarzutu. W `dane/` pochodzi z tego samego zdania co `czynnosc_powod_id`. W partii 40–60 przed tym zdaniem bywa inne zdanie z datą (`przyklad_40`) |
| `OdwolanieKIO.czynnosc_powod_id` | int 1–12 | 0/60 | wyprowadzone | klasyfikacja **pierwszego** zarzutu, słownik w 3.5. **Uwaga:** w `dane/` etykieta wynika ze zdania o zaskarżonej czynności („Zamawiający w dniu … unieważnił postępowanie”), a nie z nagłówka „Zarzut nr 1”. W partii 01–39 ten nagłówek zwykle opisuje coś innego (np. `przyklad_01`: zarzut o dokumentacji, id 9). W partii 40–60 i w skanach UZP etykieta odpowiada też pierwszej pozycji listy „wnoszę odwołanie wobec … : 1) …” (3.6). Q10 |
| `OdwolanieKIO.czynnosc_opis` | str | 0/60 | wyprowadzone | **zawsze** ze słownika według `czynnosc_powod_id` (1:1), nigdy z tekstu |
| `OdwolanieKIO.miejscowosc` | str / null | 15/60 | dosłownie | z tej samej linii nagłówka co `data` |
| `Odwolujacy[]` | lista | | | w treningu zawsze 1 element. Przy konsorcjum: **lider** |
| `Odwolujacy[].krs` | str / null | 4/60 | dosłownie | 10 cyfr z zerami wiodącymi |
| `Odwolujacy[].nazwa` | str | 0/60 | dosłownie | nazwy firm **tak jak w dokumencie**, także gdy różnią się od CEIDG/KRS (ustalenie z organizatorami 2026-11-21); dotyczy wszystkich pól `nazwa` |
| `Odwolujacy[].nip` | str | 0/60 | dosłownie | 10 cyfr. Suma kontrolna tylko jako sygnał (3.1: w partii 40–60 losowa) |
| `Odwolujacy[].regon` | str | 0/60 | dosłownie | 9 cyfr. Suma kontrolna jak przy NIP |
| `Odwolujacy[].przez-pelnomocnika` | int 0/1 | 0/60 | wyprowadzone | **klucz z myślnikiem.** W treningu zawsze `1` |
| `Odwolujacy[].pelnomocnik.imie_nazwisko` | str | 0/60 | dosłownie | 60/60: **pierwsza osoba** po „reprezentowana przez:”, bez tytułu (`adw.`, `r. pr.`) |
| `Odwolujacy[].pelnomocnik.nazwa` | str | 0/60 | dosłownie | kancelaria z „adres do korespondencji” |
| `Odwolujacy[].pelnomocnik.mail` | str | 0/60 | dosłownie | |
| `Zamawiajacy[]` | lista | | | 2 elementy w 3/60 spraw |
| `Zamawiajacy[].krs` | str / null | 5/63 | dosłownie | |
| `Zamawiajacy[].nazwa` / `.nip` / `.regon` | str | 0/63 | dosłownie | |
| `Zamawiajacy[].prowadzacy_postepowanie` | null / 0 / 1 | 57/63 | wyprowadzone | `null` przy jednym zamawiającym. Przy kilku: 1 = prowadzący/lider, 0 = pozostali |
| `ZamowieniePubliczne.numer_bzp` | str / null | 12/60 | normalizacja (15/48) | `2026/BZP 00999412` → `2026/BZP00999412`. Nigdy numer TED |
| `ZamowieniePubliczne.numer_postepowania` | str | 0/60 | dosłownie | np. `ZP.447.2026`, `DZP.260.11.2025`, `ZSCKR/822/2025` |
| `ZamowieniePubliczne.numer_ted` | str / null | 13/60 | normalizacja (33/47) | `2026/S086-999073` → `999073-2026` |
| `ZamowieniePubliczne.tytul` | str | 0/60 | dosłownie | |

**Pełnomocnictwo** (`pelnomocnictwo.json`)

| Pole | Typ | `null` w treningu | Źródło | Uwagi |
|---|---|---|---|---|
| `mocodawca[]` | lista | | | 2 elementy w 6/60 (konsorcjum) |
| `mocodawca[].data.imie_nazwisko` | str / null | 62/66 | dosłownie | tylko gdy mocodawca jest osobą fizyczną |
| `mocodawca[].data.krs` | str / null | 4/66 | dosłownie | |
| `mocodawca[].data.nazwa` / `.nip` | str | 0/66 | dosłownie | |
| `mocodawca[].data.typ` | `osoba_prawna` / `osoba_fizyczna` | 0/66 | wyprowadzone | |
| `mocodawca[].podpisujacy[].imie_nazwisko` | str | 0/95 | dosłownie | 1–2 osoby na mocodawcę |
| `pelnomocnicy[].imie_nazwisko` | str | 0/98 | dosłownie | **w mianowniku** (wymóg schematu). 1–2 osoby |
| `pelnomocnicy[].pesel` | str / null | 97/98 | dosłownie | w `dane/` **string**, w `oczekiwane-json/` **int**: Q4. Cyfry kontrolnej nie sprawdzamy: w `oczekiwane-json/` jest błędna |

**Przelew** (`przelew.json`)

| Pole | Typ | `null` w treningu | Źródło | Uwagi |
|---|---|---|---|---|
| `przelew_bankowy.data_operacji` | data ISO | 0/60 | normalizacja (47/60) | „23 sierpnia 2026” → `2026-08-23`. **Nie** data „wydrukowano” |
| `przelew_bankowy.kwota` | float | 0/60 | normalizacja | „50,00 zł” → `50.0` |
| `przelew_bankowy.na_rachunek` | str | 0/60 | normalizacja (36/60) | rachunek **beneficjenta**: cyfry bez spacji, **z prefiksem „PL”, jeśli dokument go podaje** (ustalenie z organizatorami 2026-11-21: brak „PL” w 95 referencjach `dane/` to błąd, którego nie ma w zbiorze oceny; skany UZP już tak mają). Ewaluacja poprawia te referencje (`eval/run.py`, `accounts_as_written`) |
| `przelew_bankowy.z_rachunku` | str | 0/60 | normalizacja (36/60) | rachunek **płatnika**, zapis jak przy `na_rachunek`. Uwaga: tylko 43 ze 120 rachunków w treningu przechodzi sumę mod-97, więc suma kontrolna może być tylko flagą, nie odrzuceniem |
| `przelew_bankowy.numer_transakcji` | str / null | 0/60 | dosłownie | „Numer referencyjny”. We wzorcu `oczekiwane-json` jest `null` |
| `przelew_bankowy.tytul` | str | 0/60 | dosłownie | tekst jest łamany na kilka linii, trzeba scalić. W treningu: opłata skarbowa od pełnomocnictwa. W `oczekiwane-json`: wpis od odwołania. **Jedna klasa** dla wszystkich przelewów |

### 3.5 Słownik `czynnosc_powod_id`

Źródło: `oczekiwane-json/czynnosc_powod_id_dict.md` (organizator, 2026-11-21). `czynnosc_opis` ma być identyczny co do znaku. Kolumna „spraw” to liczba wystąpień w treningu.

| id | `czynnosc_opis` | spraw |
|---|---|---|
| 1 | Decyzja o odrzuceniu oferty | 5 |
| 2 | Ogłoszenie wyboru oferty | 5 |
| 3 | Decyzja o wykluczeniu wykonawcy | 5 |
| 4 | Publikacja specyfikacji warunków zamówienia (SWZ) | 6 |
| 5 | Modyfikacja treści SWZ | 4 |
| 6 | Odpowiedzi/wyjaśnienia do SWZ | 5 |
| 7 | Zaniechanie odrzucenia oferty | 5 |
| 8 | Zaniechanie wykluczenia wykonawcy | 7 |
| 9 | Decyzja o unieważnieniu postępowania | 9 |
| 10 | Zaniechanie unieważnienia postępowania | 4 |
| 11 | Opis przedmiotu zamówienia (OPZ) | 5 |
| 12 | Projektowane postanowienia umowy | 0 |

Dla id 6 poprawny jest zapis z „/” (UZP, Discord 2026-11-21 13:43). W `dane/` sprawy `23`, `25`, `44` i `55` mają jeszcze błędne „Odpowiedzi i wyjaśnienia do SWZ” (organizator poprawił na razie tylko `19`, commit `e8b7a67`). Do czasu poprawki ewaluacja koryguje je w `eval/reference_fixes.yaml`.

### 3.6 Dane publiczne (WP10)

Test jest syntetyczny, ale powstał na bazie prawdziwych spraw (Q9), a może zawierać skany prawdziwych dokumentów. Dlatego zbieramy prawdziwe dokumenty z publicznych źródeł rządowych. **Pliki leżą tylko w `data/`** (w `.gitignore`): zawierają nazwy firm i osób. W repo są listy źródeł i skrypty, które je pobierają.

| Zbiór | Źródło | Skrypt i lista | Zawartość |
|---|---|---|---|
| negatywy `data/negatives/` | orzeczenia.uzp.gov.pl, e-Zamówienia (ogłoszenia BZP), TED, gov.pl, BIP-y, Dz.U. | `python -m eval.fetch_negatives`, `eval/negatives_sources.yaml` | 68 plików z 11 rodzajów: wyroki KIO (12), postanowienia KIO (10), ogłoszenia BZP 5 rodzajów (10), ogłoszenia TED 8 rodzajów (8), dokumenty postępowania: zawiadomienia o wyborze, informacje z otwarcia ofert, SWZ, wezwanie (9), materiały UZP i KIO o odwołaniach (6), akty prawne z Pzp (3), wyrok sądu w sprawie zamówieniowej, wzór odpowiedzi na odwołanie, dokumenty spoza dziedziny (3), 5 skanów bez warstwy tekstowej zrobionych lokalnie z powyższych |
| zarzuty z wyroków KIO `data/kio/` | orzeczenia.uzp.gov.pl | `python -m eval.czynnosc_kio`, etykiety w `eval/czynnosc_kio.yaml` | 65 wyroków z lat 2023–2026, 46 z pierwszym zarzutem ze słownika 3.5 (32 pewne, 15 z widoczną listą zaskarżonych czynności) (1: 17, 7: 13, 2: 5, 11: 3, 12: 3, 4: 2, 8: 2, 9: 1). Pozostałe 19 (tajemnica przedsiębiorstwa, wezwanie do wyjaśnień, fragment bez zarzutów) mają `label: null` |
| prawdziwe sprawy `data/web/sprawy/` | e-Zamówienia: kopie odwołań, które zamawiający publikuje przy postępowaniu | (ręcznie, 3.6.1), uwagi do etykiet w `data/web/sprawy/UWAGI.md` | 3 sprawy: 3 odwołania, 1 pełnomocnictwo, 2 potwierdzenia przelewu (wpis i opłata skarbowa), 6 negatywów z tych samych paczek (odpis KRS, wiadomość z platformy, 2 × wyjaśnienia i modyfikacja SWZ, zawiadomienie o odwołaniu z wezwaniem do przystąpienia, informacja o wniesionym odwołaniu). **2026-11-22:** +13 spraw z przeglądu 12 950 postępowań (ogłoszenia z 10.10–12.11.2026, droga (2) z 3.6.1): 13 odwołań (1 skan bez warstwy tekstowej), 4 pełnomocnictwa, 2 przelewy; pozostałe pliki z paczek (informacje o wniesieniu odwołania, wezwania do przystąpienia, odpisy KRS, odpowiedź na odwołanie, załączniki techniczne) to negatywy w `data/web/scraped/`. Referencje pisane przed uruchomieniem pipeline'u, konwencje i wątpliwe pola w `data/web/sprawy/UWAGI.md` |

**Wnioski (2026-11-21):**
- **Klasyfikator bierze orzeczenia KIO za odwołania.** Pełny przebieg `--split neg`: 53/79 negatywów poprawnie (po zmianach z 3.6 i flagach „niepewny”: 53–54/79, 8–9 błędnych bez flagi). Jako `odwolanie` przeszło 12/12 wyroków KIO, 5/10 postanowień, 5/6 materiałów UZP, wzór odpowiedzi na odwołanie, wezwanie do przyłączenia się do protestu (też jako skan) i **negatyw organizatora `KIO_KIO 2617-21.pdf`**. Razem 241 fałszywych pól. Wcześniej tego nie widzieliśmy, bo holdout zawiera tylko 4 negatywy ze swoich spraw. Zmiana progu `none_margin` tego nie naprawi: 17 negatywów ma p(odwolanie) > p(żaden) już bez progu, choć `not_this` wymienia wyroki KIO. **Propozycja dla WP2 (do uzgodnienia z Kris):** reguła strukturalna z configu, np. „Sygn. akt”, „WYROK” albo „POSTANOWIENIE” w pierwszych 400 znakach tekstu wyklucza typ `odwolanie`. Na dokumentach z `eval.classify_eval` łapie 27 z 84 negatywów (68 z `data/negatives/`, 12 plików z `dane/negatywne/` z duplikatem i 4 negatywy w sprawach; wszystkie orzeczenia KIO i sądu) oraz **0 z 210 pozytywów**, łącznie ze skanami. Pomiar samej klasyfikacji: `python -m eval.classify_eval --backends basal --only-negatives`.
- **Wybór `czynnosc_powod_id` na prawdziwych zarzutach (`python -m eval.czynnosc_kio`): 38/46 według reguły „pierwszy zarzut”, 32/32 na etykietach pewnych (`pewnosc: wysoka`), 9/15 według pierwszej zaskarżonej czynności (`--rule czynnosc`)**, na configu z wycinkami Krisa (przed nim 34/46, 27/32, 8/15). Referencje UZP do skanów (`dane/skany/odwolania` 0001, 0005, 0007, 0010) idą za pierwszą pozycją listy „wnoszę odwołanie wobec: 1. …”, a nie za pierwszym zarzutem z listy „zarzucam naruszenie: 1) art. …” (np. 0007: lista zaczyna się od PPU, więc 12, choć pierwszy zarzut dotyczy rażąco niskiej ceny). Na 15 wyrokach, w których ta lista jest widoczna, 8 etykiet różni się między regułami, prawie zawsze 2 (wybór oferty) zamiast 7 (zaniechanie odrzucenia z pierwszego zarzutu). Szczegóły w Q10. Według reguły configu najczęstsze pomyłki to odrzucenie oferty Odwołującego (1) wzięte za zaniechanie odrzucenia oferty konkurenta (7, 3 razy) i wymiana 7 z 8 (w Pzp wykluczenie skutkuje odrzuceniem oferty). Każdą zmianę opisów opcji albo reguły sprawdzamy też na `dev`, `holdout` i `skany` (sekcja 10). Wyroki opisują zarzuty w trzeciej osobie, więc ten zbiór mierzy sam krok decyzji, a nie wybór kontekstu regexem. Etykiety nadał Claude; człowiek ich jeszcze nie sprawdzał.
- Prawdziwe sprawy mają ten sam układ co dane organizatora (odwołanie, pełnomocnictwo, potwierdzenia przelewów), a do tego dokumenty, których w `dane/` nie ma (odpis KRS, wiadomość z platformy). Przelewy w `dane/` to również opłaty skarbowe od pełnomocnictwa, więc potwierdzenie opłaty skarbowej oznaczamy jako `przelew`.

**Następne kroki (stan 2026-11-21, po `wp10-public-data`):**
1. Klasyfikacja (WP2, do uzgodnienia z Kris): strażnicy w configu dla pism *o* odwołaniu i orzeczeń (nagłówek „Sygn. akt”, „WYROK”, „POSTANOWIENIE”, „INFORMACJA O WNIESIONYM ODWOŁANIU”, „WEZWANIE DO PRZYSTĄPIENIA”). Dziś to 25 z 79 negatywów i największe ryzyko na teście.
2. OCR (WP1): e-mail pełnomocnika i tytuł przelewu na skanach, odwrócone strony (scan-sim: 2 przelewy), LightOnOCR-2-1B jako kandydat (ADR-2).
3. Konwencje LLM (WP4): `czynnosc_dzien` jako data zaskarżonej czynności, a nie pisma; `przez-pelnomocnika` = 0 przy działaniu we własnym imieniu; zaślepki LLM („nie podano”) jako `null`; czy typ `odwolanie` ma czytać więcej niż strony 1–3 (numer BZP w prawdziwych odwołaniach bywa dalej).

#### 3.6.1 Jak szukamy prawdziwych odwołań

Zamawiający musi opublikować kopię odwołania, gdy dotyczy ono ogłoszenia albo dokumentów zamówienia, a wielu robi to też przy innych odwołaniach. W e-Zamówieniach lista dokumentów postępowania i same pliki są publiczne:

- `GET https://ezamowienia.gov.pl/mo-board/api/v1/notice?NoticeType=ContractNotice&PublicationDateFrom=…&PublicationDateTo=…[&NoticeNumber=2026/BZP 00402349/01]` → `tenderId`,
- `GET https://ezamowienia.gov.pl/mp-readmodels/api/Search/GetTenderDocuments?tenderId=…` → lista dokumentów (bierzemy tylko `tenderDocumentState: Published` z „odwoł” w nazwie),
- `GET https://ezamowienia.gov.pl/mp-readmodels/api/Tender/DownloadDocument/<tenderId>/<documentId>` → plik (często ZIP z podpisanymi PDF-ami),
- `GET https://ezamowienia.gov.pl/mo-board/api/v1/Board/GetNoticePdfById?noticeId=<objectId>` → PDF ogłoszenia BZP (ten sam generator co negatyw BZP organizatora).

Dwie drogi: (1) numer BZP z wyroku KIO → postępowanie → dokumenty. Działa tylko dla świeżych wyroków, bo przy starszych postępowaniach pliki mają stan `DeletedAutomatically`. (2) przegląd świeżych ogłoszeń o zamówieniu: trafienie mniej więcej raz na 800 postępowań. Tylko część postępowań jest prowadzona w e-Zamówieniach, reszta na innych platformach. Referencje JSON obok PDF-ów (`<plik>.<typ>.json`) piszemy ręcznie według konwencji `dane/`; człowiek ich jeszcze nie sprawdzał.

## 4. Format wyjścia

### 4.1 Nazwy i struktura

- `input/<ścieżka>/<nazwa>.<ext>` → `output/<ścieżka>/<nazwa>.json`. Zamieniamy **tylko ostatnie** rozszerzenie: `a.b.pdf` → `a.b.json`.
- Plik **bez rozszerzenia** (losowa nazwa): `x7f2a9k` → `x7f2a9k.json`.
- Kolizja (`x.pdf` i `x.PDF`, albo `x` i `x.pdf` w jednym folderze): pierwszy plik w kolejności sortowania dostaje `x.json`, kolejne `<pełna nazwa>.json`, plus ostrzeżenie w logu.
- Przetwarzamy rekurencyjnie każdą głębokość drzewa. Pomijamy pliki ukryte (`.DS_Store`, `Thumbs.db`).
- **Format pliku rozpoznajemy po zawartości (magic bytes), nie po rozszerzeniu.** Obsługujemy PDF (z tekstem i skan) oraz obrazy (PNG/JPG/TIFF, przez OCR). Nierozpoznany format traktujemy jak negatyw: JSON `{}`, status `no_type_match` w podsumowaniu (4.3).

### 4.2 Treść JSON

- Kodowanie UTF-8, `ensure_ascii=False`, wcięcie 2 spacje, znak nowej linii na końcu. Tak wyglądają pliki w `dane/` (sprawdzone na 180/180).
- **Klucze i ich kolejność dokładnie jak w schemacie**, łącznie z `przez-pelnomocnika` (myślnik) i zagnieżdżeniem `mocodawca[].data`.
- Zawsze pełna struktura schematu. Brak wartości to `null`, a nie pominięty klucz.
- Typy jak w `dane/`: daty jako `"YYYY-MM-DD"`, `kwota` jako float, identyfikatory (KRS/NIP/REGON/PESEL/rachunki) jako **string** z zerami wiodącymi, flagi jako int.
- **Każdy plik wejściowy dostaje JSON** (Q1, ADR-6). Negatyw (`no_type_match`) i błąd przed klasyfikacją dają **`{}`**. Błąd w trakcie ekstrakcji rozpoznanego typu daje pełną strukturę z `null` (status `error`). `config/app.yaml` ma przełącznik `negative_output: empty_object | empty_file | none`, domyślnie `empty_object`.
- `output/` zawiera **wyłącznie** pliki JSON wyniku. Ślady, logi i raporty idą gdzie indziej (`traces/`, `reports/`).

### 4.3 Komunikat o typie (dla każdego pliku)

Organizatorzy oczekują, że już na etapie określania typu dostaną odpowiedź, także „nie udało się dopasować typu”. Dlatego każdy plik ma status w trzech miejscach:

- **stdout CLI**, po jednej linii na plik:
  ```
  case1/x7f2a9k   → odwolanie (p=0.98)                                 → output/case1/x7f2a9k.json
  case1/a81c.pdf  → NIE UDAŁO SIĘ DOPASOWAĆ TYPU (najbliżej: przelew, p=0.21) → output/case1/a81c.json ({})
  case1/zly.pdf   → BŁĄD: <opis> (szczegóły: traces/case1/zly.pdf.trace.json) → output/case1/zly.json
  case1/pismo    → NIEPEWNY odwolanie (p=0.55)                         → output/case1/pismo.json
                   powód: początek dokumentu wskazuje: żaden z powyższych
  ```
- **`traces/run_summary.json`**: lista plików z polami `input`, `status` (`matched` | `no_type_match` | `error`), `type`, `confidence`, `output`, `uncertain` (powody niepewności, pusta lista = pewny),
- **`traces/niepewne.json`**: same pliki niepewne, do ręcznego sprawdzenia (lista jest też na końcu wyjścia CLI),
- **GUI**: wyraźny komunikat przy pliku.

**Niepewność typu** (`decision.uncertain`). Typ jest **niepewny**, gdy: „żaden z powyższych” jest blisko wygranej (`p(żaden) − p(typ) > none_margin_from`, domyślnie −0.2), sam początek dokumentu (`second_view_chars`, 1500 znaków) daje inną decyzję albo zamiast modelu decyzyjnego decydowały słowa kluczowe (awaria API, `--no-api`). `output: best_guess` zapisuje JSON najlepszego typu i flagę, `empty_object` zapisuje `{}` jak dla negatywu. Pomiar (2026-11-21) na 226 oznaczonych plikach i 196 symulowanych skanach: bez oznaczania 10 plików dostaje zły typ bez ostrzeżenia, z oznaczaniem 0 (wszystkie 10 ma flagę), a flagę dostaje też 10 poprawnych plików (2.6%). Dwa tryby uruchomienia: `start.*` (z oznaczaniem) i `start_bez_niepewnosci.*` (`--no-uncertainty`).

## 5. Architektura

```
plik ──► [1] ingest ──► [2] classify ──► [3] extract ──► [4] normalize+validate ──► [5] assemble ──► output/*.json
           │              │                 │                    │                        │
           └──────────────┴─────────────────┴────────────────────┴────────────────────────┴──► traces/*.trace.json
```

| Krok | Co robi | Technika (domyślna; zmiana = ADR w sekcji 11) |
|---|---|---|
| **1 ingest** | wykrywa format, wyciąga tekst **per strona**, strony będące skanem przepuszcza przez OCR (5.2), liczy `sha256`, ustawia flagi (`OCR`, `PUSTY_TEKST`, `NIEZNANY_FORMAT`, `OCR_*`) | warstwa tekstowa i render: `pypdfium2`. OCR: lokalny Tesseract przez `tesserocr` (ADR-2) |
| **2 classify** | wybiera typ z rejestru (konfiguracja) albo `null`, czyli „nie udało się dopasować typu” (negatyw). Zwraca pewność i uzasadnienie (4.3) | słowa kluczowe i cechy z konfiguracji, potem model decyzyjny (`choice`). Opcja „żaden z powyższych” zawsze obecna. **Bez nazwy pliku** |
| **3 extract** | dla każdego pola ze schematu typu tworzy **kandydatów** z różnych metod: `regex`, `llm`, `choice`, `derived` | silnik generyczny sterowany YAML-em. LLM dostaje opisy pól z konfiguracji i zwraca JSON |
| **4 normalize+validate** | normalizuje typy (daty, kwoty, numery), sprawdza formaty, **wybiera kandydata** | twarde walidatory formatu: długość, same cyfry, wzorce BZP/TED, poprawna data. Sumy kontrolne NIP, REGON, PESEL i IBAN są **tylko sygnałem** (3.1). Przy remisie wygrywa kandydat występujący dosłownie w tekście |
| **5 assemble** | buduje JSON w kolejności kluczy ze schematu, uzupełnia `null`, zapisuje plik i ślad | |

**Ślad** (`traces/<ścieżka>/<nazwa>.trace.json`) zawiera:
- typ, pewność i metodę klasyfikacji,
- dla każdego pola: wartość, metodę, stronę i fragment źródłowy, wynik walidacji oraz odrzuconych kandydatów.

To podstawa transparentności (premiowana) i GUI z widokiem obok siebie.

**Odporność:** błąd jednego pliku nie zatrzymuje przebiegu. Plik dostaje JSON według 4.2 (status `error`), błąd trafia do śladu, logu i `run_summary.json`, a proces kończy się kodem 0. W trybie deweloperskim `--strict` przerywa przy pierwszym błędzie.

**Tryb bez API:** gdy endpoint modelu jest niedostępny, pipeline działa dalej na `regex` i `derived` (klasyfikacja na słowach kluczowych). Wynik jest gorszy, ale niepusty. Testowane w CI.

### 5.1 Modele

Kryteria: open-weight (z możliwością instalacji lokalnej, choć u organizatora **nic nie instalujemy lokalnie**), API z serwerem w UE/EOG, publiczny endpoint, **jak najmniej parametrów** (punkty w finale). Czas nie jest ograniczony, więc ważniejsze są jakość i mały model niż szybkość. Każdy użyty model wpisujemy do tabeli z liczbą parametrów, bo to wymagana dokumentacja.

| Rola | Model | Parametry | Gdzie działa | Status |
|---|---|---|---|---|
| decyzje: klasyfikacja dokumentu, `czynnosc_powod_id`, `typ`, `prowadzacy_postepowanie`, `przez-pelnomocnika` | [Basal](https://github.com/rkinas/basal) 2.0 mini (model decyzyjny PL/EN: wybór z podanych opcji z prawdopodobieństwami, nie generuje tekstu) | 1.5B | **nasz** endpoint (vast.ai, osobny port, `POST /v1/systemone`, WP11, ADR-3) | wybrany (ADR-3): typ dokumentu 225/226, `czynnosc_powod_id` 39/41 |
| ekstrakcja pól bez regexu: nazwy, osoby w mianowniku, identyfikatory w nowych układach, listy | Bielik 4.5B v3.0 instruct Q8 (SpeakLeash, Apache-2.0) | 4.5B | **nasz** endpoint (vast.ai, Ollama, `llm.api: ollama`) | wybrany (ADR-1) |
| OCR stron będących skanem | [Tesseract 5](https://github.com/tesseract-ocr/tesseract) z modelem `pol` (pakiet `tesserocr`, MIT; Tesseract i `pol.traineddata`: Apache-2.0). Kandydat na później: [LightOnOCR-2-1B](https://huggingface.co/lightonai/LightOnOCR-2-1B) lokalnie na CPU | model LSTM `pol` (19 MB) | **lokalnie na CPU**, bez instalacji systemowej (wheel zawiera biblioteki, plik języka pobierany przy pierwszym użyciu i sprawdzany SHA-256) | wybrany (ADR-2) |

Kod zna modele tylko przez moduły w `llm/`: `basal_client.py`, `llm_client.py` (interfejs zgodny z OpenAI), `ocr_client.py` i `ocr_tesseract.py`. Nazwa i wersja modelu są **przypięte w `config/app.yaml`**. Zmiana modelu oznacza ponowną ewaluację.

### 5.2 OCR

Skan wchodzi do F1 tak samo jak PDF z tekstem (Q9). OCR działa lokalnie na CPU, co wymogi dopuszczają (ustalenie zespołu 2026-11-21): przez API idą tylko modele językowe. Backend wybiera `ocr.backend`: `tesseract` (domyślny) albo `endpoint` (model VLM za API zgodnym z OpenAI, np. LightOnOCR, gdyby lokalny CPU nie wystarczył). Oba implementują ten sam `OCRClient`, więc reszta pipeline'u ich nie rozróżnia.

**Która strona idzie do OCR.** Decyzja zapada per strona, więc dokument może mieszać strony z tekstem i skany. Strona jest skanem, gdy obrazy pokrywają co najmniej `ocr.scan_image_coverage` jej powierzchni i spełniony jest jeden z warunków:
- warstwa tekstowa ma mniej niż `ocr.min_chars_per_page` znaków,
- jakość tekstu jest poniżej `ocr.min_quality`,
- `ocr.scanned_page_policy: reocr`, czyli warstwę tekstową ze skanera zastępujemy naszym OCR. Domyślnie `keep_text_layer`: prawdziwe odwołania z e-Zamówień (Budimex, Covertech) mają papier firmowy jako obraz na całą stronę i dobrą warstwę tekstu (jakość 0.90–0.98), a `reocr` zamieniał ją na gorszy tekst z Tesseracta („Obudimex”, „covertech()covertech.pl”). Skany od UZP i skany symulowane nie mają warstwy tekstu, więc zmiana ich nie dotyczy.

Skanem jest też strona bez żadnego znaku, ale z jakimkolwiek obrazem. Warunek pokrycia obrazem chroni F1 na plikach z tekstem: strona z samym podpisem albo pieczątką nie idzie do OCR. Strażnik regresji: **na `dane/` do OCR trafia 0 stron**. Pliki PNG, JPG i TIFF (każda klatka) idą do OCR w całości.

**Jakość tekstu** liczymy bez modeli (`ingest/quality.py`): udział liter i tokenów „słowopodobnych”, udział częstych słów z listy w configu (`ocr.quality.common_words`), brak `U+FFFD` i `(cid:`, kara za powtórzenia. Ta sama ocena służy routingowi, wyborowi obrotu i wykrywaniu pętli.

**Odporność na prawdziwe skany** (`ingest/ocr_page.py`):
1. Render strony w `ocr.dpi` (300 dla Tesseracta), dłuższy bok skalowany do `ocr.max_side_px` (3508, czyli A4 w 300 DPI). Dla LightOnOCR karta modelu zaleca 200 DPI i 1540 px.
2. Pętla modelu generatywnego (`finish_reason == "length"` albo powtarzany fragment): jedno ponowienie na dwóch połówkach strony z zakładką, potem obcięcie powtórzonego ogona i flaga `OCR_PETLA`.
3. Zła jakość wyniku: próba obrotów 180°, 90° i 270°, wygrywa najlepsza jakość. Flaga `OCR_OBROT_<stopnie>`.
4. Pewność strony `Page.ocr_confidence`: średnia pewność słów Tesseracta (`MeanTextConf` / 100) albo `exp(średni logprob)` tokenów z endpointu. Poniżej `ocr.low_confidence` ustawiamy flagę `OCR_NISKA_PEWNOSC`.
5. Silnik niedostępny (brak `tesserocr`, brak pliku języka i brak sieci, endpoint po ponowieniach): strona dostaje pusty tekst i flagę `OCR_NIEDOSTEPNY`. Strona z jakąkolwiek warstwą tekstową ją zachowuje. Plik bez żadnego tekstu dostaje status `error` z jasnym komunikatem i `{}` (4.2), a przebieg trwa dalej.

**Wyjście Tesseracta** to zwykły tekst (normalizujemy końce linii i NFC). **Wyjście modeli VLM** to Markdown. Zamieniamy je na zwykły tekst o układzie zbliżonym do warstwy tekstowej, żeby te same regexy działały na obu źródłach: bez znaczników `#` i `**`, tabele HTML jako wiersze z komórkami rozdzielonymi dwiema spacjami, encje HTML rozwinięte, Unicode w NFC.

**Endpoint z zapasem (2026-11-22).** `ocr.backend: endpoint` z `ocr.fallback: tesseract`: obraz dla modelu VLM zmniejszany
w kliencie do `ocr.endpoint.max_side_px` (1540 px, karta LightOnOCR; render 300 DPI zostaje dla Tesseracta), pusta odpowiedź →
ta strona przez Tesseracta, awaria endpointu (sieć, timeout po ponowieniach) → reszta przebiegu już tylko Tesseractem. Adres
w `.env` (`OCR_BASE_URL`), bez niego od razu Tesseract. Model: LightOnOCR-3-1B (architektura 2-1B) w Ollamie. Pomiar
2026-11-22: lokalnie na scan-sim (21 stron, LightOnOCR-2-1B) CER 2,8% i błąd cyfr 0,04% wobec 6,2% i 2,7% Tesseracta;
3-1B na 13 stronach co najmniej tak dobry jak 2-1B; przez nasz endpoint 38–282 s na stronę (wspólne GPU), Tesseract ok. 4 s.
LightOnOCR-3-4B w Ollamie odpowiadał trybem rozumowania (pusta treść). Domyślnie `tesseract`, dopóki endpoint nie przyspieszy.

**Cache** (`ocr.cache_dir`): klucz to skrót obrazu strony, backend i jego parametry (dla Tesseracta: język, suma pliku języka, `psm`, DPI). Powtórna ewaluacja nie liczy OCR od nowa.

## 6. Konfiguracja typów dokumentów

**Kod nie zna nazw typów ani pól.** Cała wiedza domenowa siedzi w `config/`. Nowy typ dokumentu to nowy plik YAML, nowe pole to nowy wpis. Bez zmian w `src/`. Test strażnik (`tests/test_guard_z4.py`): w `src/` nie może wystąpić `odwolanie`, `pelnomocnictwo`, `przelew` ani żadna nazwa pola, segmentu czy słownika z configu. Wyjątkiem są nazwy wbudowanych typów wartości (6.2).

```
config/
  app.yaml                      # negative_output, model decyzyjny, LLM, OCR, wagi punktacji
  patterns.yaml                 # makra regex {{NAZWA}}: wzorce zapisu, nigdy wartości z danych (Z3)
  document_types/
    odwolanie.yaml
    pelnomocnictwo.yaml
    przelew.yaml
  dictionaries/
    czynnosc_powod.yaml         # słownik z 3.5
  schema/*.schema.json          # JSON Schema plików configu (generowane, podpowiedzi w edytorze)
```

**Walidacja:** `python -m odwolania2json.registry [katalog_config]` wypisuje wszystkie błędy naraz. Ten sam walidator (`registry.load`) działa przy każdym starcie aplikacji, więc błędny config zatrzymuje przebieg, zanim powstanie jakikolwiek JSON. Schematy odświeża `python -m odwolania2json.registry --write-schema`, a test pilnuje, żeby były aktualne. Każdy YAML zaczyna się od `# yaml-language-server: $schema=…`, co daje podpowiedzi i walidację w edytorze.

### 6.1 Format pliku typu (przykład: przelew)

```yaml
id: przelew                      # wymagane; ^[a-z][a-z0-9_]*$; unikalne (ślady, raporty)
version: 1                       # wymagane; zmiana definicji = podbicie wersji + ewaluacja
label: "Potwierdzenie przelewu bankowego"

classification:                  # wymagane; konsumuje klasyfikator (WP2)
  description: >                 # opis opcji dla modelu decyzyjnego
    Potwierdzenie wykonania przelewu z bankowości elektronicznej: płatnik, beneficjent,
    numery rachunków, kwota, data operacji, tytuł przelewu.
  not_this: "Faktura, wezwanie do zapłaty, ogłoszenie o zamówieniu, wyciąg z KRS."
  keywords: ["potwierdzenie", "tytuł przelewu", "rachunek odbiorcy"]

text:
  pages: [1, 2]                  # [od, do], 1-indeksowane, włącznie; null = do końca dokumentu

segments:                        # nazwane bloki tekstu wyznaczane etykietami
  platnik:
    start: '(?im)^\s*(płatnik|zleceniodawca|nadawca)\b'
    end: '(?im)^\s*(odbiorca|beneficjent|adresat)\b'

fields:                          # KOLEJNOŚĆ = kolejność kluczy w JSON
  - path: przelew_bankowy.data_operacji
    type: date                   # wbudowany normalizator: różne zapisy → YYYY-MM-DD
    nullable: false
    description: "Data wykonania operacji. NIE data wydruku ani wygenerowania potwierdzenia."
    methods:                     # kandydaci w tej kolejności; wybór w kroku 4
      - regex:
          pattern: '(?i)data\s+(operacji|transakcji|realizacji|wykonania){{SEP}}(?P<v>{{DATE}})'
          reject_line: '(?i)wydruk|wygenerow'
      - llm
  - path: przelew_bankowy.kwota
    type: amount                 # "50,00 zł" → 50.0
    nullable: false
    description: "Kwota przelewu."
    methods: [{regex: '(?i)kwota[^\d]{0,20}(?P<v>[\d\s.,]+)\s*(zł|pln)'}, llm]
  - path: przelew_bankowy.z_rachunku
    type: account_number         # same cyfry; mod-97 tylko w śladzie
    segment: platnik             # metody szukają wyłącznie w bloku płatnika
    description: "Numer rachunku płatnika (nadawcy)."
    methods: [llm]
```

Wzorce i makra (`SEP`, `DATE`) powyżej są **przykładem formatu**, a nie sprawdzoną regułą. Pełne definicje trzech typów są w `config/document_types/`.

### 6.2 Elementy formatu

**Klucze najwyższego poziomu:** `id`, `version`, `label`, `classification` (wymagane), `text`, `segments`, `lists`, `fields` (co najmniej jedno pole). Nieznany klucz jest błędem, więc literówka nie przejdzie po cichu.

**Klucze pola:**

| Klucz | Domyślnie | Znaczenie |
|---|---|---|
| `path` | wymagany | kropki to zagnieżdżenie, `[]` oznacza listę obiektów (`Zamawiajacy[].nip`). Gramatyka: `klucz([])?(.klucz([])?)*`, gdzie klucz to `[A-Za-z_][A-Za-z0-9_-]*` (myślnik dla `przez-pelnomocnika`). Pola z tym samym prefiksem tworzą jeden obiekt i muszą stać obok siebie |
| `type` | wymagany | wbudowany typ wartości (lista niżej) |
| `nullable` | `true` | informacja o schemacie: `false` znaczy, że brak wartości daje ostrzeżenie w śladzie. Nigdy nie wymusza wartości (Z2) |
| `description` | — | opis pola do promptu. Wymagany przy metodzie `llm`. Punktem wyjścia są komentarze z `oczekiwane-json/` |
| `segment` | — | zawęża metody do segmentu (w liście: do elementu listy) |
| `options` | — | dozwolone wartości z opisami (`wartość: opis`) dla `enum` i `choice`. Przy typie `int` klucze są liczbami |
| `dictionary` | — | id słownika zamiast `options`. Klucze słownika muszą pasować do typu pola |
| `differs_from` | — | ścieżka innego pola: kandydat równy jego wartości odpada i wygrywa następny. Ta sama instancja listy, a przy innej liście żaden jej element (np. `czynnosc_dzien` ≠ `OdwolanieKIO.data`, podpisujący ≠ `pelnomocnicy[]`) |
| `null_unless` | — | `{min_items: {list: "Zamawiajacy[]", n: 2}}`: pole jest `null`, gdy lista ma mniej niż `n` elementów. Albo `{equals: {field: "mocodawca[].data.typ", value: osoba_fizyczna}}`: pole jest `null`, dopóki inne pole tej samej instancji listy nie ma tej wartości |
| `compare` | `exact` | sposób porównania w ewaluacji: `exact` albo `long_string` (Q2, 8.3). Runtime go nie używa |
| `methods` | `[]` | metody w kolejności priorytetu z YAML-a (np. `llm` przed zapasowym `regex`; bez `methods` sam LLM). **Pole bez metod wyciąga LLM** według `description`: schemat odpowiedzi i opis pól powstają z YAML-a, więc nowe pole to jeden wpis bez zmian w kodzie. Pole tylko z `regex` nie trafia do LLM |

**Typy wartości** (`type`). Wbudowane normalizatory i walidatory to kod generyczny, niezależny od dokumentów:
- `string`, `int`, `date`, `amount` (kwota bez znaku: „-7 500,00 PLN” w potwierdzeniu to obciążenie rachunku),
  (`string`: nazwa zakończona formą prawną w mianowniku, np. „… spółka akcyjna”, jest zakotwiczona także wtedy, gdy
  dokument podaje ją w przypadku zależnym: „Działając w imieniu … spółki akcyjnej”),
- `nip`, `regon`, `krs`, `pesel`, `account_number`, `email`,
  (`nip`, `regon`, `krs`, `pesel`: kandydat jest ważny tylko wtedy, gdy najbliższa etykieta numeru przed wartością, w 60 znakach, jest jego typu. Bez tego LLM wpisuje NIP w pole KRS, gdy podmiot nie ma KRS, a regex z luźnym odstępem łapie „NIP: brak, KRS: …”. Na referencjach warunek spełnia 553/553 wartości obecnych w tekście. `account_number`: zapis z „PL”, jeśli dokument go podaje),
- `person_name` (mianownik, bez tytułów `adw.`, `r. pr.`, także w bierniku „radcę prawnego”; celownik i biernik → mianownik:
  „Damiana Budzisa” → „Damian Budzis”, „Katarzynę Buchowiecką” → „Katarzyna Buchowiecka”; formy dwuznaczne
  („Kamila Sikora”, „Jarosława Kowalska”) bez zmian; 0 zmian w 350 nazwiskach z referencji; WIELKIE LITERY → zwykły zapis),
- `org_name` (nazwa podmiotu: forma prawna w przypadku zależnym → mianownik, „… spółki akcyjnej” → „… spółka akcyjna”;
  „Enel – Med” → „Enel-Med” przed krótkim członem; 0 zmian w 533 nazwach z referencji),
- `bzp_number`, `ted_number`,
- `ref_id` (identyfikator transakcji: jeden token z co najmniej 4 cyframi; zdanie, np. fragment tytułu, odpada; na
  referencjach 100/100 niepustych numerów to jeden token),
- `enum`.

Nowy typ wartości to zmiana w kodzie (WP6): wpis w `VALUE_TYPES` (`registry.py`) i implementacja w `normalize/`. Nowe pole istniejącego typu to tylko YAML.

**Metody** (`methods`, kolejność = priorytet):

```yaml
- regex: '<wzorzec z (?P<v>…)>'                   # skrót
- regex:
    pattern: '…(?P<v>…)…'                         # makra {{NAZWA}} z patterns.yaml
    group: v                                      # grupa z wartością, domyślnie v
    occurrence: first                             # first | last | all
    reject_line: '<wzorzec>'                      # odrzuć trafienie, gdy jego linia pasuje (np. data wydruku)
    value: 0                                      # stała wartość przy trafieniu (flaga, kod słownika)
    whole_text: true                              # cały tekst zamiast segmentu pola (w liście: element 0)
    all_pages: true                               # wszystkie strony, nie tylko text.pages (pole spoza list)
- llm                                             # skrót = {when: fallback}
- llm: {when: fallback, hint: "…"}               # fallback: tylko gdy brak poprawnego kandydata; always: zawsze
- choice:                                         # model decyzyjny; opcje z options/dictionary pola
    question: "…"
    context: {regex: '…'}                         # wycinek tekstu: wszystkie trafienia regexu albo {segment: <id>}; bez trafień cały tekst
    context:                                      # albo lista: wygrywa pierwszy wycinek, który jest w tekście
      - {regex: '…'}                              #   np. zdanie o czynności, a bez niego szerszy kontekst
      - {regex: '…'}
    override:                                     # opcjonalny drugi wycinek, pytany osobno
      context: {regex: '…'}
      options: [7, 8, 10]                         # jego decyzja wygrywa tylko przy tych opcjach
      min_confidence: 0.8                         # i tylko z co najmniej taką pewnością
    allow_none: true                              # dodaje opcję „żadna z powyższych” → null
    min_confidence: 0.5
- derived: {lookup: <id słownika>, from: <ścieżka>}   # wartość ze słownika; pole nie może mieć innych metod
- derived: {const: <wartość>}
- derived: {presence: {from: <ścieżka>, present: 1, absent: 0}}
```

`choice` działa najlepiej na **krótkim wycinku**, który zawiera odpowiedź. Model decyzyjny (Basal mini, kontekst 8192 tokenów) myli się, gdy obok zdania z odpowiedzią widzi tekst o czymś innym: na `czynnosc_powod_id` całe strony 1–3 dają 50/60, a samo zdanie o zaskarżonej czynności 57/60. Pocięcie dokumentu na fragmenty z głosowaniem wypadło gorzej (24–46/60), bo model jest pewny siebie także na fragmentach bez związku z pytaniem. Stąd lista `context` (najpierw wąski wycinek, potem szerszy) i `override` dla przypadków, których wąski wycinek nie opisuje. Pomiar: `python -m eval.choice_eval`.

`segment` w `choice.context` czeka na segmenty (WP4). Do tego czasu wycinek z segmentem jest pomijany i decyduje następny z listy.

`derived` korzysta tylko z wbudowanych funkcji i nie wykonuje kodu z YAML-a. Pole źródłowe musi leżeć w tej samej liście albo wyżej, a zależności nie mogą tworzyć cyklu.

**Segmenty** (`segments`): nazwane bloki tekstu wyznaczane etykietami, a nie pozycją w szablonie (Z3). Dzięki nim NIP Zamawiającego nie trafi do Odwołującego, a kolejność sekcji w dokumencie przestaje mieć znaczenie. Runtime: `extract/segments.py`. Blok Odwołującego kończy się też na liniach „reprezentowany przez”, „adres do korespondencji” i „pełnomocnik:”, żeby numery kancelarii nie trafiały do Odwołującego. `regex` pola działa w segmencie pola, a pole listy z `regex` działa w każdym elemencie segmentu listy (`lists.<prefiks>.segment`, elementy z `split` albo `multiple`) i daje kandydata dla tego samego indeksu co LLM. Klucz `pages` w segmencie nie jest jeszcze obsługiwany.

```yaml
segments:
  <id>:
    start: '<regex>'             # wymagane: etykieta otwierająca
    end: '<regex>'               # albo lista; pierwsze trafienie po start kończy segment; brak = koniec okna tekstu
    within: <id>                 # szukaj wewnątrz innego segmentu (bez cykli)
    pages: [od, do]
    multiple: false              # true: każde wystąpienie to instancja, a pola jednej instancji rozstrzygamy razem
    split: '<regex>'             # podział segmentu na elementy listy
    fallback: none               # none | parent: przy braku trafienia bierzemy cały segment nadrzędny
```

**Listy** (`lists`): wpis dla każdego prefiksu z `[]` użytego w `fields`, także zagnieżdżonego (`mocodawca[].podpisujacy[]`). LLM wyciąga pola jednej listy razem jako grupę, żeby NIP nie trafił do złego zamawiającego.

```yaml
lists:
  "Zamawiajacy[]":
    segment: <id>                # elementy = części segmentu po split
    min_items: 1                 # tyle elementów (z null) ma struktura bez danych (4.2)
    max_items: null              # np. 1 dla Odwołującego (lider konsorcjum)
    description: "…"             # opis grupy do promptu LLM
```

**Słownik** (`dictionaries/<id>.yaml`):

```yaml
id: czynnosc_powod
key_type: int                    # int | str
entries:
  - key: 1
    value: "Decyzja o odrzuceniu oferty"   # dokładny tekst do JSON-a
    description: "…"             # opis opcji dla modelu decyzyjnego
    keywords: ["…"]              # dla zastępczego klienta słów kluczowych
    aliases: ["…"]               # inne zapisy tej samej wartości; nie trafiają do wyjścia
```

**Reguły typu** (`classification` w pliku typu): `require_any` (typ możliwy tylko z dowodem w tekście), `reject_if` (cecha innego dokumentu wyklucza typ) i `accept_if` (wszystkie wzorce naraz wybierają typ bez względu na próg modelu, chyba że `reject_if`). `accept_if` pełnomocnictwa: tytuł „PEŁNOMOCNICTWO” w osobnej linii i „udzielam … pełnomocnictwa”, 54/65 pełnomocnictw i 0/796 negatywów; Basal odrzucał pełnomocnictwo z nagłówkiem kancelarii (do uzgodnienia z Kris, WP2). `require_any` pełnomocnictwa (tytuł w osobnej linii albo udzielenie/ustanowienie pełnomocnictwa) i przelewu (26-cyfrowy rachunek z kwotą albo nagłówek „Potwierdzenie wykonania przelewu/operacji”): na danych z 2026-11-22 107/107 pełnomocnictw i 112/112 przelewów z warstwą tekstową, 10/10 + 10/10 skanów UZP po OCR, 0/75 negatywów. Razem z `require_any` odwołania wyklucza to każdy typ dla wszystkich 75 negatywów, także gdy Basal nie odpowiada i decydują słowa kluczowe.

**Makra** (`patterns.yaml`): `macros: {NAZWA: regex}`. Nazwa jest WIELKIMI_LITERAMI, makro może używać innych makr.

**Aplikacja** (`app.yaml`): `negative_output` (`empty_object` | `empty_file` | `none`, ADR-6), `decision` (`backend: keywords | llm | basal`; `basal`: `base_url`, `api_key_env`, `model`, `timeout_s`, `max_retries`; `none_description`, `none_margin`, `max_text_chars`; `uncertain`: `enabled`, `none_margin_from`, `second_view_chars`, `output`, 4.3), `llm` (`enabled`, `base_url`, `api_key_env`, `model`, `params_billion`, `license`, `region`, `json_mode`, `timeout_s`, `max_retries`, `cache_dir`; dostawca: ADR-1), `ocr` (ADR-2, 5.2): wspólne (`enabled`, `backend: tesseract | endpoint`, `cache_dir`, `concurrency`, `dpi`, `max_side_px`), routing stron (`min_chars_per_page`, `min_quality`, `scan_image_coverage`, `scanned_page_policy: reocr | keep_text_layer`), odporność (`try_rotations`, `split_on_loop`, `low_confidence`, `quality.common_words`), `ocr.tesseract` (`lang`, `data_dir`, `data_url`, `data_sha256`, `psm`; `data_url` wymaga sumy) i `ocr.endpoint` (`base_url`, `api_key_env`, `model`, `revision`, `params_billion`, `license`, `provider`, `region`, `timeout_s`, `max_retries`, `max_tokens`, `temperature`, `top_p`, `seed`; backend `endpoint` wymaga `base_url` i `model`), `scoring.checksum_weight` (domyślnie 0, bo sumy kontrolne w danych bywają losowe, 3.1).

Pliki `oczekiwane-json/*.json` zawierają komentarze `//`, więc **nie są poprawnym JSON-em** i nie parsujemy ich w runtime. Każda zmiana wartości w `config/` zmienia `config_hash` raportowany w ewaluacji. Hash liczymy z kanonicznej postaci YAML-i, więc komentarze i formatowanie go nie zmieniają.

### 6.3 Reguły walidatora

Każda reguła ma przypadek negatywny w `tests/test_registry.py`.

- Typy pydantic dla wszystkich plików, z zakazem nieznanych kluczy. YAML z powtórzonym kluczem jest błędem.
- Unikalne `id` typów i słowników oraz unikalne ścieżki pól. Poprawna gramatyka ścieżek, bez list wartości prostych (`a[]` jako liść).
- Ścieżka nie może być jednocześnie liściem i obiektem, a klucz nie może być raz listą, a raz obiektem.
- Pola o wspólnym prefiksie stoją obok siebie, więc kolejność kluczy w JSON jest jednoznaczna.
- Każdy prefiks `[]` ma wpis w `lists`, każdy wpis w `lists` jest używany, a `min_items ≤ max_items`.
- Znany `type`. `enum` wymaga `options` albo `dictionary`, oba naraz są błędem, a klucze muszą pasować do typu pola.
- Regex (po wstawieniu makr) się kompiluje i ma grupę `group`. Makra istnieją. To samo dotyczy `reject_line`, `choice.context.regex` (także w liście i w `override`) i wzorców segmentów.
- `choice` wymaga `options` albo `dictionary`. `llm` wymaga `description`. Lista `choice.context` nie jest pusta, a `choice.override.options` należą do opcji pola.
- `derived.lookup` wskazuje istniejący słownik, pole jest typu tekstowego i nie ma innych metod (dlatego `czynnosc_opis` pochodzi wyłącznie ze słownika).
- `derived.from` wskazuje istniejące pole z tej samej listy albo wyżej, bez cykli.
- Segmenty, do których odwołują się pola, listy i `choice`, istnieją. `within` nie tworzy cyklu. Zakresy stron są poprawne.
- `null_unless` ma dokładnie jeden warunek: `min_items` wskazuje zadeklarowaną listę, `equals` istniejące pole.

## 7. Kontrakty między modułami

Plik `src/odwolania2json/models.py` jest własnością WP0. Zmiana pól wymaga aktualizacji tej sekcji w tym samym PR.
Granicę z WP2/WP11 tworzą `Option`, `DecisionClient`, `DecisionUnavailable`, `ClassificationSpec` i `Classification`. Granicę między ingestem a silnikiem OCR (WP1) tworzą `OCRClient`, `OCRResult` i `OCRUnavailable`.
Elementy dodane w PR `wp0-contracts` (do akceptacji przez WP2) są oznaczone `# NOWE`. Wszystkie nowe pola mają wartości domyślne.

```python
NONE_OPTION_ID = "__none__"             # NOWE: opcja „żadna z powyższych”, dodaje ją wywołujący choose()

@dataclass(frozen=True)
class Page:
    index: int                          # 0-indeksowane
    text: str
    source: Literal["text_layer", "ocr"]
    ocr_confidence: float | None        # pewność OCR strony w [0, 1] (5.2)
    flags: frozenset[str] = frozenset() # NOWE (WP1): OCR_PETLA, OCR_OBROT_180, OCR_NIEDOSTEPNY, ...

@dataclass(frozen=True)
class Document:
    path: Path                          # ścieżka bezwzględna – NIE jest cechą dla modeli
    rel_path: Path                      # względem input/, służy tylko do nazwania wyjścia
    sha256: str
    mime: str                           # z magic bytes
    pages: list[Page]
    flags: frozenset[str]               # OCR, PUSTY_TEKST, NIEZNANY_FORMAT, ...

@dataclass(frozen=True)
class OCRResult:                        # NOWE (WP1, ADR-2)
    text: str                           # zwykły tekst po konwersji z Markdownu (5.2)
    confidence: float | None            # None, gdy endpoint nie zwraca logprobs
    finish_reason: str | None           # "length" zwykle znaczy pętlę modelu
    cached: bool

class OCRUnavailable(Exception): ...    # NOWE (WP1): strona dostaje pusty tekst i flagę OCR_NIEDOSTEPNY

class OCRClient(Protocol):              # NOWE (WP1)
    name: str                           # model i rewizja z config/app.yaml
    def recognize(self, image_png: bytes) -> OCRResult: ...

@dataclass(frozen=True)
class ClassificationSpec:               # NOWE: blok `classification` z YAML-a typu (6.1)
    description: str
    not_this: str | None = None
    keywords: tuple[str, ...] = ()

@dataclass(frozen=True)
class Classification:
    type_id: str | None                 # None = negatyw
    confidence: float
    scores: dict[str, float]            # type_id (i NONE_OPTION_ID) → prawdopodobieństwo
    method: str                         # np. basal | keywords | oracle
    rationale: str | None = None        # NOWE: uzasadnienie (sekcja 5, komunikat 4.3)

@dataclass(frozen=True)
class Option:                           # NOWE
    id: str                             # "1", "osoba_prawna", NONE_OPTION_ID
    label: str
    description: str = ""               # trafia do modelu decyzyjnego
    keywords: tuple[str, ...] = ()      # tylko dla zastępczego klienta słów kluczowych

class DecisionUnavailable(Exception): ...   # NOWE: sieć/timeout/brak klucza → fallback na słowa kluczowe

class DecisionClient(Protocol):         # NOWE
    name: str                           # do śladu i run.json, np. "basal-4.5B@<wersja>"
    def choose(self, text: str, question: str, options: Sequence[Option]) -> dict[str, float]: ...

@dataclass(frozen=True)
class LLMResponse:                      # NOWE
    data: dict[str, Any]
    usage: dict[str, int]
    cached: bool

class LLMUnavailable(Exception): ...    # NOWE

class LLMClient(Protocol):              # NOWE (WP3, dostawca: ADR-1)
    name: str
    def complete_json(self, system: str, user: str, schema: dict | None = None) -> LLMResponse: ...

@dataclass(frozen=True)
class Clients:                          # NOWE: zależności budowane z configu
    decision: DecisionClient
    llm: LLMClient | None = None        # None = tryb bez API

@dataclass(frozen=True)
class Candidate:
    value: Any                          # już znormalizowana
    raw: str | None                     # fragment przed normalizacją
    method: str                         # regex | llm | choice | derived
    page: int | None
    valid: bool                         # twarda walidacja formatu; sumy kontrolne tylko w notes
    notes: tuple[str, ...]
    confidence: float | None = None     # NOWE: prawdopodobieństwo z `choice`
    instance: str | None = None         # NOWE: instancja segmentu (pola rozstrzygane razem)
    span: tuple[int, int] | None = None # NOWE: offsety w tekście strony (ślad, GUI)

@dataclass(frozen=True)
class FieldResult:
    path: str                           # konkretna ścieżka, np. "Zamawiajacy[1].nip"
    value: Any
    chosen: Candidate | None
    rejected: tuple[Candidate, ...]

@dataclass(frozen=True)
class DocumentResult:
    document: Document
    status: Literal["matched", "no_type_match", "error"]   # 4.3
    classification: Classification | None                  # None tylko przy błędzie przed klasyfikacją
    fields: tuple[FieldResult, ...]
    output: dict | None                 # None → writer stosuje negative_output (4.2)
    errors: tuple[str, ...]

@dataclass(frozen=True)
class FileSummary:                      # NOWE: wiersz run_summary.json i stdout (4.3)
    input: str
    status: Literal["matched", "no_type_match", "error"]
    type: str | None
    confidence: float | None
    output: str | None
    message: str | None = None

@dataclass(frozen=True)
class RunSummary:                       # NOWE
    files: tuple[FileSummary, ...]
```

Interfejsy (każdy moduł testowalny osobno):

```python
ingest.load(path: Path, input_root: Path, cfg: AppConfig,
            ocr: OCRClient | None = None) -> Document                      # NOWE (WP1): ocr; None = bez OCR
ingest.unreadable_message(doc: Document) -> str | None                     # NOWE (WP1): komunikat statusu error dla pliku bez tekstu (5.2)
llm.ocr_client.make_ocr_client(cfg: AppConfig) -> OCRClient | None         # NOWE (WP1): None, gdy ocr.enabled = false
classify.classify(doc: Document, registry: Registry, cfg: AppConfig, decision: DecisionClient) -> Classification  # NOWE: decision (propozycja, decyduje WP2)
extract.extract(doc: Document, doctype: DocType, cfg: AppConfig, clients: Clients,
                registry: Registry) -> dict[str, list[Candidate]]  # NOWE: clients, registry (słowniki, makra)
normalize.resolve(candidates: dict[str, list[Candidate]], doctype: DocType, doc: Document) -> list[FieldResult]
assemble.build(doctype: DocType, fields: list[FieldResult]) -> dict
writer.write(result: DocumentResult, output_root: Path, trace_root: Path | None, cfg: AppConfig) -> Path | None  # NOWE: None, gdy nic nie zapisano
llm.decision.make_clients(cfg: AppConfig, *, use_api: bool = True) -> Clients  # NOWE (WP3); use_api=False: tryb bez API
pipeline.run(input_root: Path, output_root: Path, cfg: AppConfig, registry: Registry, clients: Clients, *,
             trace_root: Path | None = None, type_override: Mapping[str, str | None] | None = None,
             strict: bool = False, on_file: Callable[[FileSummary], None] | None = None) -> RunSummary  # tryb oracle: klucz = rel_path
```

**Kontrakt `DecisionClient.choose`** (używają go klasyfikacja WP2 i pola `choice`):
- `text` to fragment dokumentu (segment, okno stron) przygotowany przez wywołującego, **bez nazwy i ścieżki pliku** (Z1).
- `options`: co najmniej dwie, z unikalnymi `id`. Opcję `NONE_OPTION_ID` dodaje wywołujący: klasyfikacja zawsze, pola `choice` przy `allow_none`.
- Wynik to `{option.id: p}` dla wszystkich opcji, `p ≥ 0`, suma 1. Niepewność wyraża się rozkładem, nie wyjątkiem.
- Błąd transportu, timeout albo brak klucza zgłasza `DecisionUnavailable`. Pipeline przechodzi wtedy na `KeywordDecisionClient` (tryb bez API, sekcja 5).
- Implementacje: `llm/basal_client.py` (WP2) oraz zastępcze `KeywordDecisionClient` i `LLMDecisionClient` w `llm/decision.py` (WP3). Wybór w `config/app.yaml`: `decision.backend: keywords | llm | basal`. Pola pod `decision.basal` definiuje WP2.

**Rejestr typów** (`registry.py`, WP0): `Registry.types: dict[str, DocType]`, `DocType.id`, `DocType.label`, `DocType.classification: ClassificationSpec`. Klasyfikator bierze listę typów wyłącznie z rejestru, więc nowy YAML od razu staje się nową opcją (sekcja 6).

**Tryb oracle** (tylko ewaluacja): `type_override` mapuje `rel_path` na `type_id` albo `None` (negatyw). Klasyfikacja jest wtedy pomijana, a wynik to `Classification(method="oracle", confidence=1.0)`. CLI: flaga deweloperska `--oracle-types FILE`. Dzięki temu F1 ekstrakcji mierzymy niezależnie od klasyfikatora (8.2).

## 8. Ewaluacja

Organizator mierzy F1 ([definicja, do której odsyła FAQ](https://www.flowhunt.io/pl/slownik/f1-score/)) i wymaga JSON-a „ściśle zgodnego z formatem”. Nie opisuje jednak, jak porównuje pola, listy i `null` (Q2). Mierzymy więc sami, możliwie surowo, i to jest **jedyny sposób oceny zmian** w PR-ach.

### 8.1 Dane

| Zbiór | Skąd | Do czego |
|---|---|---|
| `dev` | `dane/`: 40 spraw, których numer **nie** dzieli się przez 3 | rozwój reguł, promptów i opisów pól. Wolno oglądać błędy |
| `holdout` | `dane/`: 20 spraw, których numer dzieli się przez 3 (`03`, `06`, …, `60`); 13 z partii 01–39 i 7 z partii 40–60 | wynik w PR-ach. **Nie oglądamy pojedynczych błędów** i nie stroimy pod nie |
| `neg` | `dane/negatywne/` (11 unikalnych) + `data/negatives/` (68 plików, `python -m eval.fetch_negatives`, 3.6). Negatywy wewnątrz spraw `04`, `10`, `24`, `37` liczą się w splicie swojej sprawy | odsetek fałszywie rozpoznanych |
| `web` | `data/web/sprawy/`: prawdziwe sprawy z e-Zamówień, referencje `<plik>.<typ>.json` pisane ręcznie (3.6) | odporność na prawdziwe dokumenty. Mały zbiór, więc patrzymy na błędy, nie na drugą cyfrę F1 |
| `synthetic` | `data/synthetic/` (w repo, fikcyjne dane z prefiksem 999): `python -m eval.make_synthetic`, sprawy `przyklad_101`–`120` w układzie `dane/` (odwołanie, pełnomocnictwo, przelew) i do każdej odpowiedź Zamawiającego na odwołanie jako negatyw. Pomiar: `python -m eval.run --split all --data-root data/synthetic` | uogólnienie poza szablon `dane/` (inna kolejność bloków, NIP z kreskami, biernik, trzy układy banków) i trudny negatyw z tymi samymi stronami i numerami |
| `synthetic_hard` | `data/synthetic_hard/` (w repo): `python -m eval.make_synthetic_hard`, sprawy `przyklad_201`–`230`, 83 dokumenty; każda sprawa ma 2–3 pułapki odtwarzające błędy z pomiarów (`dane/` 39, 44, 49, 51 i prawdziwe sprawy z `web`), lista w `traps.json` przy sprawie i w `traps_summary.json` | skuteczność osobno dla każdej pułapki (reprezentacja przez organ, data czynności ≠ data pisma, BZP z `/01` albo za str. 3, papier firmowy kancelarii, dwóch zamawiających, nazwa w dopełniaczu, podpis elektroniczny, tytuł przelewu łamany co 35 znaków) |
| `czynnosc_kio` | `eval/czynnosc_kio.yaml`: 46 zarzutów z wyroków KIO z etykietą id (3.6) | trafność samej decyzji `czynnosc_powod_id` (`python -m eval.czynnosc_kio`) |
| `scan-sim` | PDF-y z `dev`/`holdout` zrasteryzowane do obrazów (szum, obrót, rozmycie, JPEG) | ścieżka OCR (WP10) i wybór modelu OCR (ADR-2). **Wysoki priorytet**: test może zawierać skany (Q9). Oryginalna warstwa tekstowa jest darmowym wzorcem do CER |
| `real` | `szablon-aplikacja` + `oczekiwane-json` (jeśli da się sparować) + to, co zobaczymy na stoisku UZP | odporność na prawdziwe sformułowania (test powstał na bazie prawdziwych spraw) |

Dane organizatora nie są commitowane. `scripts/fetch_data.sh` klonuje je do `data/hacknation-2026/` (w `.gitignore`), przypięte do commita `e8b7a67`.

### 8.2 Protokół

- **Każda ewaluacja zmienia nazwy plików na losowe** (UUID, część bez rozszerzenia) i trzyma mapowanie. Ewaluacja na oryginalnych nazwach jest tylko dodatkowa. Wyniki obu muszą być **identyczne**. Różnica oznacza, że nazwa przecieka do pipeline'u, a to jest błąd blokujący.
- Mapowanie referencji: `potwierdzenie_przelewu.pdf` ↔ `przelew.json`.
- Uruchamiamy przez to samo CLI co organizator (`input/` → `output/`), nie przez wywołania funkcji.

### 8.3 Metryki

Spłaszczamy JSON do liści (`Zamawiajacy[1].nip`). Elementy list parujemy optymalnie po podobieństwie (algorytm węgierski), niezależnie od kolejności. **Porównanie główne jest ścisłe**: ta sama wartość i ten sam typ JSON (`"50.0"` ≠ `50.0`).

- **TP**: przewidziany liść ≠ `null` i równy referencji.
- **FP**: przewidziany ≠ `null` i (referencja `null` albo inna wartość).
- **FN**: referencja ≠ `null` i (przewidziany `null` albo inna wartość).
- Zła wartość liczy się jako FP i FN jednocześnie. Negatyw: oczekiwany jest `{}`, więc każdy liść w jego JSON-ie to FP. Dokument z referencją, dla którego nie ma JSON-a albo jest `{}`: wszystkie liście referencji są FN.
- Plik JSON, który się nie parsuje albo ma inny zestaw kluczy niż schemat, liczymy jak brak JSON-a (same FN). To nasz odpowiednik wymogu „ściśle zgodny z formatem”. Osobny test WP7 sprawdza strukturę każdego zapisanego pliku.
- Wynik główny: **micro-F1** po wszystkich liściach. Dodatkowo, aż do pełnego wyjaśnienia Q2: F1 z `null == null` liczonym jako TP oraz F1 łagodne (scalone białe znaki, bez rozróżniania wielkości liter). Do tego F1 „UZP-like”: pola „długi string” z Q2 porównywane po podobieństwie tekstu (próg 0.9, w raporcie też 0.8 i 0.95), a pozostałe ściśle.

Raportujemy:
- F1 ogółem i per typ dokumentu, F1 per pole (najsłabsze na górze),
- macierz pomyłek klasyfikacji (z klasą „negatyw”),
- czas na dokument i tokeny na dokument. Limitu czasu nie ma, ale koszt API trzeba znać.

### 8.4 Raport

`reports/<YYYY-MM-DD>_<commit>_<config_hash>/` zawiera:
- `metrics.json`,
- `per_field.csv`,
- `confusion.csv`,
- `errors_dev.csv`: każdy błąd z `dev`, z oczekiwaną i otrzymaną wartością oraz metodą,
- `run.json`: modele, wersje, commit, hash danych.

### 8.5 Tabela wyników

Aktualizuj po każdym merge do `main`, który zmienia wynik.

| Data | Commit | Konfiguracja / modele | F1 dev | F1 holdout | F1 holdout (losowe nazwy) | Fałszywe rozpoznania `neg` | s/dok. |
|---|---|---|---|---|---|---|---|
| 2026-11-21 | `e717531` | Bielik 4.5B (ekstrakcja) + Basal 2.0 mini (typ, `choice`), Tesseract `pol` | 0.9761 (oracle, 123 pliki) | — | **0.9740** (z klasyfikacją, 61 plików, typy 61/61) | 0 (4 negatywy w sprawach holdoutu) | ok. 10–20 |
| 2026-11-21 | `e8a035b` + `choice` na wycinkach (2 commity) | jak wyżej; `czynnosc_powod_id`: zdanie o czynności, a nagłówek pierwszego zarzutu tylko dla zaniechań | — | — | **0.9829** (z klasyfikacją, 61 plików, typy 61/61) | 0 | — |
| 2026-11-21 | `wp10-public-data` | jak wyżej + segmenty stron, regexy KRS/NIP/REGON i rachunków, etykieta przy numerach, rachunek z „PL” jak w dokumencie, kolejność elementów listy z LLM | **0.9981** (oracle, 123 pliki) | — | **0.9963** (z klasyfikacją, 61 plików, typy 61/61) | 0 w holdoucie; `neg` 53–54/79 (3.6) | — |

Od wiersza `wp10-public-data` referencje rachunków mają „PL” tam, gdzie dokument go podaje (3.4, ustalenie z organizatorami). Stary kod (`e8a035b`) przeliczony na tych referencjach: holdout 0.9473, dev 0.9321, skany 0.9085, web 0.5467. Wcześniejsze wiersze są na referencjach bez „PL”.

Skany od UZP (`--split skany --oracle`, 30 plików, 3.3): F1 ścisłe **0.9085**, UZP-like 0.9246. Raporty: `reports/2026-11-21_*.json`. Najsłabsze pola: `czynnosc_powod_id` (0.80–0.85), rachunki w przelewach (gubione, 0.86–0.90), na skanach e-mail i tytuł przelewu (błędy OCR). Po zmianie wycinków `czynnosc_powod_id` ma na holdoucie 20/20 (`eval.choice_eval`: 60/60 na `dane/`, 10/10 na skanach).

Dane publiczne (3.6, konfiguracja `wp10-public-data`, raporty `reports/2026-11-21_2223_*.json`, `czynnosc_kio`: `2154`): `--split neg` **53–54/79 negatywów poprawnie**: orzeczenie KIO 2070/23 leży na granicy progu (p(żaden) − p(odwolanie) ≈ +0.32 przy `none_margin` 0.35), a Basal na GPU rozstrzyga je różnie w kolejnych przebiegach. Zapisane jako typ: 25–26, w tym 17 z flagą „niepewny” (229–241 fałszywych pól). `eval.czynnosc_kio`: **38/46** według reguły „pierwszy zarzut” (32/32 na etykietach pewnych), **9/15** według pierwszej zaskarżonej czynności. `--split web` (3 sprawy, 12 plików): F1 ścisłe **0.60**, typy 9/12; 3 negatywy z paczek (wiadomość z platformy, zawiadomienie o odwołaniu z wezwaniem do przystąpienia, informacja o wniesionym odwołaniu) przeszły jako odwołania. **Skany symulowane z holdoutu** (`--split holdout --data-root data/scan-sim/holdout`, te same dokumenty po rastrowaniu i OCR, z klasyfikacją): F1 ścisłe **0.918**, typy 59/61. Słabe miejsca na tekście z OCR: e-mail pełnomocnika (0.18), tytuł przelewu (0.53), `czynnosc_powod_id` (0.86); dwa przelewy z odwróconą stroną dały śmieci OCR i przeszły jako odwołania (oba z flagą „niepewny”). Błędy na prawdziwych sprawach, których `dane/` nie pokazują: numer BZP stoi na 5. stronie, a typ czyta strony 1–3; tytuł przelewu w innym układzie banku łapie sąsiednie pola; `czynnosc_dzien` dostaje datę pisma zamiast daty publikacji SWZ; odwołującego działającego we własnym imieniu albo przez prokurenta model wpisuje jako pełnomocnika.

**Świeże dane spoza strojenia (2026-11-22, raporty `reports/2026-11-22_0218_*.json`).** `dev`, `holdout`, `neg` i `web` posłużyły już do strojenia, więc ich wyniki (≈0.999) nie są oceną na teście. Nowy zbiór `--split fresh` (`data/web/fresh_cases/`, pobrany przez `python -m eval.fetch_appeals`: orzeczenie KIO → numer BZP/TED → e-Zamówienia → opublikowane kopie odwołań, plus gov.pl): 8 prawdziwych odwołań, 3 pełnomocnictwa (1 skan), 2 przelewy, 20 negatywów; referencje ręczne, uwagi w `UWAGI.md`. Na tych samych referencjach F1 ścisłe **0.781 → 0.955** (kod `9ee5af3` → ta zmiana), skany UZP **0.916 → 0.937**, `web` **0.821 → 0.907**, `dev` 0.998 → 0.999, `holdout` 0.999, `neg` 79/79 i skany symulowane 0.965 bez zmian. Co dało wynik: `czynnosc_dzien` ≠ data pisma z zapasowymi wzorcami za LLM; `keep_text_layer` zamiast `reocr`; reguła pierwszej zaskarżonej czynności dla odwołań od SWZ (Q10); tytuł przelewu PekaoBiznes24; etykiety stron WIELKIMI LITERAMI; organ lub prokurent albo brak śladu pełnomocnika → `przez-pelnomocnika` 0; podpisujący ≠ pełnomocnik; imię i nazwisko co najmniej z dwóch słów i z celownika do mianownika; naprawa e-maili z OCR do nazwiska z dokumentu. `fresh` też posłużył już do tych poprawek, więc kolejne sprawy z `fetch_appeals` warto oznaczać przed uruchomieniem pipeline'u. **Ślepy test** (`--split blind`, `data/web/blind_cases/`, 13 plików z 3 nowych spraw, referencje pisane przed uruchomieniem): F1 ścisłe **0.857** bez żadnych zmian pod te sprawy (przelewy BNP 6/6 pól × 4, negatywy 5/5, w tym pismo o cofnięciu odwołania). Po regule `accept_if` dla pełnomocnictwa (nierozpoznane pełnomocnictwo Immitis) **0.898**, raport `reports/2026-11-22_0218_blind.json`. Zostały: dane z dalszych stron (Immitis: data publikacji i numer TED na str. 17), układ dwukolumnowy Asseco (KRS kancelarii zamawiającego trafia do Odwołującego) i wybór pełnomocnika przy kilku reprezentantach. Pomiar `dev`/`holdout`/skanów symulowanych po `accept_if` przerwany, bo endpointy Bielika i Basala przestały odpowiadać (2026-11-22 ok. 02:30); ostatni pełny pomiar tych zbiorów (02:05, przed `accept_if`): 0.9989 / 0.9993 / 0.965.

**Poprawki z błędów na danych publicznych i syntetycznych (2026-11-22, gałąź `accuracy-fixes`).** Po scaleniu `wp10-public-data` do `main`: `synthetic` 0.969 (typy 80/80, wszystkie 20 odpowiedzi na odwołanie rozpoznane jako negatyw; przed scaleniem 0.77 i 60/80). Na `accuracy-fixes`, F1 ścisłe na tych samych referencjach (`main` → `accuracy-fixes`): `web` (13 nowych spraw, 19 plików) **0.863 → 0.901**, `synthetic_hard` **0.941 → 0.974** (przelewy 0.81 → 0.91, pełnomocnictwa z nazwą w dopełniaczu i nazwiskami WIELKIMI LITERAMI 48/48 pól). Co dało wynik: tytuł przelewu kończy się przed „Rodzaj operacji” (Millennium); kwota „-17,00 PLN” to 17.0; typ `ref_id` dla numeru transakcji (fragment tytułu odpada); `require_any` dla pełnomocnictwa i przelewu (README 6.2); zapasowy regex `all_pages` dla numeru BZP/TED tylko w zdaniu o ogłoszeniu tego zamówienia (szerszy łapał na `dane/` 41, 42, 44, 48, 50, 53, 56, 57 numery innych postępowań z uzasadnienia: 8 fałszywych pól, po zawężeniu 0); Q10 dla „wobec postanowień SWZ”; nazwa firmy z formą prawną w dopełniaczu zakotwiczona w tekście; imię i nazwisko WIELKIMI LITERAMI → zwykły zapis. Referencje `web` i `synthetic_hard` przeniesione na konwencje zespołu (BZP jak w dokumencie, z `/01`; Q10), bez patrzenia na wynik programu. **Nie mierzone po tych zmianach:** pełne `dane/` i skany UZP. Sprawdzone bez modeli: reguła Q10 nie włącza się na żadnym odwołaniu `dane/`, reguły typu przepuszczają 30/30 skanów UZP po OCR; po pełnym przebiegu `dane/` z szerszym regexem BZP/TED (0.9971) błędy były tylko w 8 sprawach powyżej, a po zawężeniu te sprawy mają 0 fałszywych pól. Zostały: wybór pełnomocnika przy kilku reprezentantach (Edenred), nazwa kancelarii z papieru firmowego jako Odwołujący (Remondis/BBP), nazwa w dopełniaczu podana przez LLM (pełnomocnictwo Enel-Med), tytuł przelewu łamany w połowie słowa (UZP-like go uznaje).

**Prawdziwe odwołania (2026-11-22, `accuracy-fixes`, druga tura).** `web` (19 plików) **0.901 → 0.963** (UZP-like 0.967, pełnomocnictwa 17/17). Zmiany, każda sprawdzona najpierw bez modeli na `dane/`, `synthetic` i `synthetic_hard` (0 błędnych trafień): pierwszy reprezentant i jego e-mail z regexu po „reprezentowany przez” w bloku Odwołującego (LLM brał drugą osobę, Edenred); nazwy Odwołującego i Zamawiającego z pierwszej linii po etykiecie strony, z pominięciem adresu KIO w dwukolumnowym nagłówku (Bałtów: LLM brał kancelarię z papieru firmowego), konsorcja i JDG nadal LLM; Q10 także dla „odwołanie wobec czynności …, polegającej na sformułowaniu treści SWZ” i „… w zakresie: 1. ukształtowania treści SWZ”; numery KRS/NIP/REGON Zamawiającego różne od numerów Odwołującego (`differs_from`, 0/123 referencji ma wspólny numer); data czynności „termin liczony od dnia opublikowania ogłoszenia … w dniu …” z dalszych stron; biernik imion i typ `org_name`; scalenie „ó” rozdzielonego spacją w warstwie tekstowej („Pieró g”). Kontrola regresji na próbkach (8 spraw `dane/`, 6 `synthetic_hard`, 4 `synthetic`): te same błędy co przed zmianami, jedna różnica (`dane/` 44: LLM wpisał KRS Zamawiającego Odwołującemu) to zmienność modelu. Reguły dopasowane na tych sprawach, więc `web` nie jest już dla nich niezależnym testem. Zostały: wątpliwe referencje (nazwa kancelarii w 3 sprawach, Gmina czy Szkoła we Wrocławiu), rodzaj czynności spoza słownika (Edenred: tajemnica przedsiębiorstwa, Tronus: zaniechanie przedłużenia terminu) i tytuł przelewu łamany co 35 znaków.

**Ślepy test 2 i reguły ogólne (2026-11-22, gałąź `generalize-extraction`).** Nowy split `--split blind2`
(`data/web/blind2_cases/`): 179 PDF-ów z 21 przetargów z `fetch_appeals` nieużytych w `fresh`/`blind` (23 odwołania,
11 pełnomocnictw, 23 przelewy, 122 negatywy z tych samych paczek), referencje pisane z tekstu i obrazu strony przed
pierwszym przebiegiem, uwagi w `UWAGI.md`. F1 ścisłe na `blind2` (pomiar na `accuracy-fixes` do `c460bf9`, przed drugą turą powyżej): `main` 0.843, `accuracy-fixes` 0.853, z tymi regułami **0.861**. Połączenia z drugą turą nie mierzyliśmy.
Reguły z analizy błędów na skanach UZP, `fresh` i `blind`, każda sprawdzona na referencjach strojonych zbiorów
(żadna nie zmienia poprawnej wartości): numer transakcji tylko przy etykiecie (106/106 numerów ma etykietę, 0/8
fałszywych ze skanów); NIP/KRS/REGON stojący tylko w bloku drugiej strony odpada (`lists.<lista>.foreign_segments`,
gdy oba bloki są znalezione; 708/708); numer TED w formacie eForms na dalszych stronach (11 trafień, 0 błędnych);
data i miejscowość w nagłówku bez przecinka; numer postępowania po etykiecie przed LLM i bez spacji przy separatorach
(typ `case_number`; 88 trafień, 0 błędnych); obcięty rachunek uzupełniany, gdy w tekście jest dokładnie jeden pełny.
Prompt LLM bez zmian (`PROMPT_TYPE`). Skany UZP 0.940 → 0.956, `blind` 0.908 → 0.917, `fresh` 0.952 → 0.955 (te zbiory
posłużyły do analizy, więc zysk jest zawyżony), `web`, `neg`, `synthetic_hard` bez regresji. Nie mierzone: `dev`,
pełny `holdout`, scan-sim. Odłożone: pełnomocnik jako pierwsza osoba po „reprezentowany przez” (biernik, spójny wybór
maila i kancelarii).

## 9. Pakiety pracy dla agentów

Jeden agent albo osoba bierze jeden WP. Kolumna „Właściciel”: „Kris” = WP2 i WP11, „my” = zespół ekstrakcji (WP0, WP1, WP3–WP7), „do ustalenia” = jeszcze bez właściciela. Ścieżki w kolumnie „Własność” zmienia tylko właściciel WP. Inni zgłaszają potrzebę zmiany (sekcja 10).

| WP | Właściciel | Zakres | Własność (ścieżki) | Zależy od | Definition of Done |
|---|---|---|---|---|---|
| **WP0** szkielet i kontrakty | my | pakiet, `models.py`, ładowanie i walidacja configu (`registry.py`), `pipeline.py` na zaślepkach, `.gitignore`, `.env.example`, `requirements.txt`, test strażnik „brak nazw typów w `src/`” | `src/odwolania2json/{models,registry,pipeline,assemble,writer}.py`, `config/app.yaml`, `requirements.txt`, `pyproject.toml` | — | `python -m odwolania2json --input input --output output` przechodzi na zaślepkach. Zapisuje poprawne nazwy plików (4.1) i pełne struktury z `null` |
| **WP1** ingest i OCR | my | magic bytes, tekst per strona, routing stron do OCR, lokalny OCR i klient OCR (ADR-2), flagi, `sha256` | `src/odwolania2json/ingest/`, `src/odwolania2json/llm/ocr_client.py`, `src/odwolania2json/llm/ocr_tesseract.py`, `scripts/ocr_smoke.py` | WP0 | 100% PDF-ów z `dane/` ma tekst i **0 stron z `dane/` trafia do OCR**. Plik bez rozszerzenia i obraz są obsłużone. Awaria OCR nie psuje instalacji ani przebiegu. Skan z szablonu daje czytelny tekst PL z diakrytykami. Raport CER na `scan-sim` |
| **WP2** klasyfikacja | Kris | cechy z configu, `basal_client`, opcja „żaden”, progi | `src/odwolania2json/classify/`, `src/odwolania2json/llm/basal_client.py` | WP0, WP1 | 100% na `dev`+`holdout` przy losowych nazwach, negatyw z szablonu daje „nie udało się dopasować typu” i `{}`, komunikaty z 4.3, raport `neg` |
| **WP3** silnik ekstrakcji | my | generyczne metody `regex`/`llm`/`choice`/`derived`, grupy list, `llm_client`, prompty | `src/odwolania2json/extract/`, `src/odwolania2json/llm/llm_client.py` | WP0, WP1 | działa dla dowolnego YAML-a z sekcji 6, testy na sztucznym typie spoza domeny |
| **WP4** konfiguracja: odwołanie | my | `config/document_types/odwolanie.yaml`, `config/dictionaries/czynnosc_powod.yaml` | te pliki | WP3, WP6 | F1 per pole w raporcie. Brak pola z F1 < 0.9 na `dev` bez opisu przyczyny w PR |
| **WP5** konfiguracja: pełnomocnictwo i przelew | my | `config/document_types/{pelnomocnictwo,przelew}.yaml` | te pliki | WP3, WP6 | jak WP4 |
| **WP6** normalizacja i walidacja | my | normalizatory i walidatory typów z 6.2, wybór kandydata | `src/odwolania2json/normalize/` | WP0 | testy jednostkowe na przypadkach z 3.4 (daty słowne, `2026/S086-999073`, „50,00 zł”, rachunki ze spacjami, tytuły zawodowe przed nazwiskiem). Test, że niepoprawna suma kontrolna **nie** zeruje wartości odczytanej dosłownie |
| **WP7** ewaluacja | my | `fetch_data.sh`, losowanie nazw, metryki z 8.3, raport 8.4 | `eval/`, `scripts/fetch_data.sh` | WP0 | `python -m eval.run --split holdout --randomize-names` daje raport. Metryki pokryte testami |
| **WP8** CLI i dystrybucja | do ustalenia | CLI z komunikatami z 4.3, `start.bat`, `start.sh`, instrukcja dla Windows, Docker aplikacji (opcjonalnie), obsługa klucza API z `.env` | `src/odwolania2json/__main__.py`, `start.*`, `docker/app/`, `docker-compose.yml` | WP0 | świeży Windows z Python 3.13: instrukcja z sekcji 13 działa krok po kroku, bez instalowania żadnego modelu |
| **WP9** GUI (opcjonalne) | do ustalenia | wgranie PDF, uruchomienie, widok obok siebie PDF i JSON z podświetleniem źródła ze śladu | `src/odwolania2json/gui/` | WP0, ślady | uruchamia się jednym poleceniem, nie jest wymagane przez CLI |
| **WP10** dane dodatkowe | my | kolekcja negatywów (TED, SWZ, wyroki KIO, odpisy KRS, faktury), prawdziwe sprawy z e-Zamówień, zarzuty z wyroków KIO, `scan-sim` | `data/` (lista źródeł negatywów w `eval/negatives_sources.yaml`), `eval/fetch_negatives.py`, `eval/czynnosc_kio.{py,yaml}`, `eval/simulate_scans.py` | WP7 | ≥ 30 negatywów z ≥ 5 rodzajów (**jest: 68 z 11**). `scan-sim` dla całego `holdout` (wysoki priorytet, Q9) |
| **WP11** hosting modeli | Kris | publiczny endpoint w UE dla Basala (i ewentualnie LLM z ADR-1): obraz, wdrożenie, uwierzytelnianie kluczem, limit kosztów i zapytań, monitoring, rotacja klucza po ocenie | `docker/basal/`, `deploy/` | ADR-1, ADR-3 | endpoint odpowiada z internetu, lokalizacja serwera w UE/EOG potwierdzona, klucz z `.env` działa, test dymny w CI |

Kolejność startu: **WP0 → (WP1, WP6, WP7 równolegle) → (WP2, WP3) → (WP4, WP5) → WP8 → WP9**. WP10 może iść od razu, WP11 zaraz po decyzji ADR-3.

## 10. Zasady współpracy agentów

**Zasady merytoryczne (łamanie blokuje merge):**

- **Z1.** Nazwa pliku, ścieżka i rozszerzenie **nigdy** nie są cechą klasyfikacji ani ekstrakcji i nie trafiają do promptów. Służą tylko do nazwania pliku wyjściowego. Pilnuje tego ewaluacja z losowymi nazwami (8.2).
- **Z2.** Nie wymyślamy wartości. Jeśli pola nie ma w dokumencie, zwracamy `null`. Prompt LLM musi to wymuszać, a walidacja odrzuca wartości, których nie da się powiązać z tekstem. Wyjątek: pola `derived` i `choice`.
- **Z3.** Żadnych wartości z danych treningowych w kodzie ani configu: nazw firm, osób ani numerów. Reguły opisują **wzorce**, nie szablon generatora. Poprawka, która podnosi `dev`, a obniża `holdout`, jest odrzucana.
- **Z4.** Wiedza domenowa tylko w `config/`. W `src/` nie ma nazw typów ani pól (test strażnik).
- **Z5.** Żadnych sekretów w repo. Klucze trzymamy w `.env` (w `.gitignore`), wzór w `.env.example`.

**Zasady procesu:**

- Gałęzie: `wp<N>-<krótki-opis>`. Małe PR-y. Commit w trybie rozkazującym po angielsku albo polsku, byle spójnie w PR.
- Każdy PR, który dotyka klasyfikacji, ekstrakcji, normalizacji albo `config/`, zawiera w opisie **F1 dev i holdout przed i po** (z `eval`). Bez tego nie ma merge'a.
- **Zmiana kontraktu** (sekcja 7, format configu z sekcji 6, format wyjścia z sekcji 4) odbywa się w jednym PR: kod, wszyscy konsumenci, testy i ten README.
- Potrzebujesz zmiany w ścieżce innego WP? Opisz ją w PR jako „Prośba do WP<N>” albo zrób osobny, mały PR z wyjaśnieniem i nie mieszaj go ze swoim zakresem.
- Decyzje architektoniczne zapisujemy jako ADR w sekcji 11.2: data, decyzja, dlaczego, odrzucone alternatywy. Nie zmieniamy przyjętej decyzji bez nowego ADR.
- Odpowiedź na pytanie z 11.1 wpisujemy przy pytaniu (data, źródło) i poprawiamy zależne miejsca README.
- Testy: `pytest`. Małe fixtures w `tests/fixtures/` (własne, krótkie teksty). Dane organizatora tylko przez `data/` (nie commitujemy).
- Kod i identyfikatory po angielsku, dokumentacja i opisy pól po polsku. Klucze JSON wyjścia dokładnie jak w schemacie (po polsku, bez znaków diakrytycznych, z myślnikiem w `przez-pelnomocnika`).
- Python 3.13+, typowanie, `ruff` do formatowania i lintu.

**Definition of Done dla każdego PR:**
1. testy zielone,
2. Z1–Z5 zachowane,
3. raport ewaluacji w opisie (jeśli dotyczy),
4. README zaktualizowane, jeśli zmienił się kontrakt, decyzja albo wynik w tabeli 8.5.

## 11. Otwarte pytania i decyzje

### 11.1 Pytania do organizatorów (odpowiedzi wpisujemy tutaj)

| # | Pytanie | Dlaczego ważne | Odpowiedź / założenie robocze |
|---|---|---|---|
| Q1 | Co zwracać dla negatywu? | parser organizatora | **Odpowiedź (2026-11-21, Discord UZP 13:27, zastępuje ustalenie ustne z rana):** komunikat „nie udało się dopasować typu” i **pusty JSON z nazwą oryginalnego pliku**. Przyjmujemy `{}` (ADR-6) |
| Q2 | Jak liczone jest F1: per pole czy per dokument? Jak porównują wartości, `null == null` i kolejność list? | strategia `null` i normalizacji | **Częściowo (2026-11-21):** FAQ odsyła do ogólnej definicji F1 (FlowHunt), a JSON ma być „ściśle zgodny z formatem”. Sposób porównywania pól, list i `null` nie jest opisany, więc zostaje surowa metryka z 8.3. **Discord UZP (13:26):** listy są dopasowywane po treści. Osobną kategorią są pola „długi string”: nazwa kancelarii pełnomocnika, tytuł przelewu, nazwy Odwołującego i Zamawiającego oraz tytuł zamówienia (prawdopodobnie porównywane z tolerancją, 8.3) |
| Q3 | Co oznacza `czynnosc_powod_id = 12`? | brak w danych, schemat mówi 1–12 | **Odpowiedź (2026-11-21):** 12 = „Projektowane postanowienia umowy” (`oczekiwane-json/czynnosc_powod_id_dict.md`). W treningu nie występuje, ale jest pełnoprawną opcją |
| Q4 | `pesel`: string (jak w `dane/`) czy int (jak w `oczekiwane-json/`)? | JSON ma być „ściśle zgodny z formatem”, a dwa wzorce formatu różnią się typem | string (tak generuje go generator danych, a test jest z tego samego źródła) |
| Q5 | Czy na teście nazwy plików są losowe? Czy mogą nie mieć rozszerzenia? Czy struktura to zawsze `input/<sprawa>/<plik>`? | sekcja 4.1 | losowe, możliwy brak rozszerzenia, dowolna głębokość |
| Q6 | Jak przekazać klucz API, nie publikując go w publicznym repo? | wymóg „rozwiązanie zawiera klucz” kontra bezpieczeństwo | klucz do naszego endpointu (WP11) z limitem kosztów, przekazany poza repo i unieważniony po ocenie |
| Q7 | Czy model może działać lokalnie u organizatora? | ADR-3 | **Odpowiedź (2026-11-21):** nie. Nic nie instalujemy lokalnie, wszystko przez API. Laptop ma internet, **endpoint musi być publicznie dostępny**, limitu czasu nie ma |
| Q8 | Czy jeden PDF może zawierać kilka dokumentów (np. odwołanie z doklejonym pełnomocnictwem)? | wynik to jeden JSON na plik | nie, jeden typ na plik |
| Q9 | Jakie są dane testowe: prawdziwe czy syntetyczne, skany, rodzaje negatywów? | WP10, ADR-2 | **Częściowo (2026-11-21):** syntetyczne, wygenerowane na podstawie prawdziwych spraw. Nieznane: rodzaje negatywów. **Aktualizacja (2026-11-21, UZP):** mogą się pojawić **skany prawdziwych dokumentów**, co zastępuje wcześniejsze „bez skanów bez warstwy tekstowej”. OCR jest więc ścieżką równorzędną (ADR-2, 5.2) |
| Q10 | Czy „pierwszy zarzut” w opisie `czynnosc_powod_id` to zaskarżona czynność (zdanie „Zamawiający w dniu …”), czy treść nagłówka „Zarzut nr 1”? | w `dane/` etykieta zwykle zgadza się z czynnością, a nie z nagłówkiem (3.4) | **Częściowo (2026-11-21, pomiar regułą słów kluczowych na `dane/`):** w partii 40–60 etykieta zgadza się z „Zarzut nr 1” w 20/21 sprawach, a ze zdaniem „Zamawiający w dniu …” w 17/21. Gdy zdanie mówi o wyborze oferty, etykieta to zaniechanie z zarzutu (np. `przyklad_49`: 10). W partii 01–39 nagłówek „Zarzut nr 1” jest w 9/39 sprawach i pasuje tylko raz, a zdanie pasuje w 28/39. **Roboczo:** pierwszy ponumerowany zarzut, a bez numeracji zaskarżona czynność (opis pola w `odwolanie.yaml`). **Pomiar Basalem (2026-11-21, `eval.choice_eval`):** główny wycinek to zdanie „Zamawiający w dniu …” (bez niego szerszy kontekst), a nagłówek „Zarzut nr 1” wygrywa tylko przy zaniechaniu (7, 8, 10) z pewnością ≥ 0.8: zaniechanie nie ma daty ani własnego zdania o czynności. 60/60 na `dane/` i 10/10 na skanach, wcześniej 49/60 i 10/10. Reguły ustalone na tych samych 60 sprawach, więc wynik na teście może być niższy. **Skany UZP (3.6):** referencje do 10 skanów (`dane/skany/odwolania`) idą za pierwszą pozycją listy „wnoszę odwołanie wobec: 1. …”, choć te odwołania mają też numerowaną listę naruszeń „zarzucam naruszenie: 1) art. …” (0001: 4, 0005: 11, 0007: 12, 0010: 5). **Wariant z listą „wnoszę odwołanie wobec … 1)” jako pierwszym wycinkiem (sprawdzony 2026-11-21, `eval.choice_eval`):** 60/60 na `dane/`, ale 8/10 na skanach (OCR psuje listę, a do wycinka wpada nagłówek kancelarii), więc zostaje reguła powyżej. **Decyzja z danych (2026-11-22):** liczy się pierwsza zaskarżona czynność, nie pierwszy zarzut. We wszystkich 10 skanach UZP etykieta to pierwsza pozycja listy „wnoszę odwołanie wobec: 1. …”, a w ≥7/10 pierwszy zarzut z „zarzucam naruszenie: 1) …” wskazuje coś innego (np. 0004: zarzut zaniechania odrzucenia, etykieta 9). Odwołania od treści dokumentów zamówienia (najczęstsze na prawdziwych danych) rozstrzyga reguła regex przed Basalem: pozycja zaraz po „odwołanie od/wobec/na” → 4 (treść SWZ, dokumenty zamówienia), 5 (modyfikacja), 6 (wyjaśnienia), 11 (OPZ), 12 (PPU). Trafia 10/10 zgodnie z referencjami (skany 0001, 0005, 0009, 0010, `web`, `fresh`), 0 razy na `dane/`. Wycinek „wnoszę odwołanie …” dla Basala sprawdzony jeszcze raz: skany 4/10, więc nie wchodzi. **Rozszerzenie (2026-11-22, `accuracy-fixes`):** wzorzec wartości 4 obejmuje też „odwołanie wobec postanowień Specyfikacji Warunków Zamówienia” (Enel-Med, Gliwice, Cmolas z `web`), wcześniej decydował Basal (11 albo 12); reguła trafia 16/16 (12 `synthetic_hard`, 4 `web`), 0 razy na `dane/`. Do potwierdzenia u UZP |

**Dla ludzi z zespołu:** FAQ mówi, że wgląd w dane testowe jest możliwy na stoisku UZP. Zostały do wyjaśnienia Q4, Q5, Q8, Q10 i rodzaje negatywów na teście (Q9). Do Q9 warto dopytać, czy skany na teście mają warstwę OCR ze skanera i jakiej są jakości (zdjęcia telefonem, kopie kserograficzne).

### 11.2 Decyzje zespołu (ADR)

| # | Temat | Stan | Rekomendacja / kryteria |
|---|---|---|---|
| ADR-1 | Generatywny LLM i dostawca | **przyjęte (2026-11-21)** | **Bielik 4.5B v3.0 instruct Q8** (SpeakLeash, Apache-2.0) na naszym endpoincie (vast.ai, RTX 3060, Ollama; zespół akceptuje hosting). Natywne API Ollamy (`llm.api: ollama`) z `num_ctx: 8192`: przez `/v1` Ollama po cichu obcinała prompt 26 tys. znaków do 2 tys. tokenów. Odpowiedź wymuszona schematem JSON generowanym z configu. Jedno zapytanie na dokument, 2–20 s. Decyzje (typ dokumentu, pola `choice`) podejmuje Basal (ADR-3), bo Bielik w tej roli wypadł słabo |
| ADR-2 | Silnik OCR | **przyjęte (2026-11-21): lokalny Tesseract; LightOnOCR jako kandydat** | Na teście mogą być skany (Q9), a OCR może działać lokalnie (ustalenie zespołu 2026-11-21). Wybór: **Tesseract 5 z modelem `pol`** przez `tesserocr`. Wheel zawiera biblioteki na Windows, macOS i Linux, więc wystarcza `pip install`. Pomiar na 24 stronach `scan-sim` z holdoutu (Apple M3, 4 wątki): 4.4% CER, 0.35% błędów polskich znaków, 2.8% błędów cyfr, 2.3 s na stronę. Nasze skany powstały z czystych fontów, więc na prawdziwych dokumentach wynik będzie gorszy. **Kandydat: LightOnOCR-2-1B** (LightOn, Paryż, Apache-2.0, 1B) lokalnie na CPU przez `transformers` albo przez `ocr.backend: endpoint`. Ma lepsze wyniki po polsku w benchmarkach: PUMA (OCR, WAcc „soft”) 70.9 pkt wobec 35.1 dla Tesseracta; najlepszy otwarty model w zbiorach `Lukaszl/polish-ocr-benchmarks-results` na prawie UE. Wchodzi, jeśli na CPU okaże się dość szybki, a na `scan-sim` dokładniejszy. Karta modelu nie wymienia polskiego. Odrzucone: Mistral OCR 4.1 (zamknięte wagi), otwarte modele wizyjne Mistrala (PUMA OCR ≈ 1 pkt), docTR (gotowe modele mają francuski alfabet, bez ą, ę, ł, ś, ż). PaddleOCR: pomiar w toku |
| ADR-3 | Basal: czy i gdzie | **przyjęte (2026-11-21)** | Basal 2.0 mini (1.5B) na naszym endpoincie (vast.ai, osobny port, `POST /v1/systemone`) podejmuje **wszystkie decyzje**: typ dokumentu i pola `choice`. Pomiar `eval/classify_eval.py` na 226 oznaczonych dokumentach: Basal 222/226, słowa kluczowe 208/226, Bielik mylił pełnomocnictwa z przelewem. Z regułą `decision.none_margin` (negatyw tylko przy wyraźnej przewadze „żaden”) jest 225/226. `czynnosc_powod_id` przez `choice`: Basal 39/41, Bielik 23/41. Klient `llm/basal_client.py` jest wersją roboczą w obszarze WP2, do uzgodnienia z Krisem |
| ADR-4 | Wynik dla negatywu | **zastąpione przez ADR-6** | było: brak JSON-a (`negative_output: none`) |
| ADR-5 | Rezygnacja z selekcji „po wzmiankach” | **przyjęte (2026-11-21)** | sekcja 14 |
| ADR-6 | Wynik dla negatywu (zastępuje ADR-4) | **przyjęte (2026-11-21)** | JSON `{}` o nazwie pliku wejściowego i komunikat z 4.3 (`negative_output: empty_object`). Powód: korekta organizatora (Q1). Odrzucone: brak pliku (wcześniejsze ustalenie), plik 0 B (nie da się go sparsować) |

## 12. Struktura repozytorium

Stan docelowy. Istnieją już `models.py`, `registry.py`, `ingest/`, `llm/ocr_client.py`, `llm/ocr_tesseract.py`, `config/`, `eval/` (OCR) i `tests/`.

```
input/                       # pliki do przetworzenia (.gitkeep)
output/                      # wynikowe JSON-y (.gitkeep), tylko wynik
traces/                      # ślady per plik (gitignored)
config/
  app.yaml  patterns.yaml
  document_types/{odwolanie,pelnomocnictwo,przelew}.yaml
  dictionaries/czynnosc_powod.yaml
  schema/*.schema.json         # generowane z registry.py
src/odwolania2json/
  __main__.py                # CLI                                   WP8
  models.py registry.py pipeline.py assemble.py writer.py           WP0
  ingest/                    # tekst, OCR, magic bytes              WP1
  classify/                                                         WP2
  extract/                   # silnik metod                         WP3
  normalize/                 # normalizatory, walidatory, wybór     WP6
  llm/basal_client.py                                               WP2
  llm/llm_client.py                                                 WP3
  llm/ocr_client.py          # wybór backendu OCR, cache, endpoint   WP1
  llm/ocr_tesseract.py       # lokalny Tesseract (ADR-2)             WP1
  gui/                                                              WP9
eval/
  run.py metrics.py randomize.py simulate_scans.py                  WP7/WP10
  ocr_text_metrics.py        # CER, diakrytyki i cyfry OCR na scan-sim  WP1/WP7
  classify_eval.py           # sama klasyfikacja na wszystkich oznaczonych PDF-ach WP2/WP7
  fetch_negatives.py negatives_sources.yaml  # negatywy z publicznych źródeł  WP10
  czynnosc_kio.py czynnosc_kio.yaml          # decyzja czynnosc_powod_id na zarzutach z wyroków KIO WP10
data/                        # gitignored: hacknation-2026/, negatives/, kio/, web/sprawy/, scan-sim/
reports/                     # raporty ewaluacji
tests/
scripts/fetch_data.sh
scripts/ocr_smoke.py         # test dymny OCR na jednym pliku          WP1
pomiar.sh                    # pomiary i szybkie sprawdzenie (podkomendy po polsku) WP7
scripts/bielik.sh basal.sh models.sh  # test endpointu modeli przez curl (adres i klucz z .env) WP11
docker/app/Dockerfile        # opcjonalny obraz aplikacji             WP8
docker/basal/Dockerfile      # endpoint modelu decyzyjnego (serwer UE) WP11
deploy/                      # wdrożenie publicznego endpointu         WP11
docker-compose.yml
start.bat  start.sh  requirements.txt  requirements-dev.txt  pyproject.toml  .env.example
```

## 13. Uruchomienie

Docelowe. Szczegóły dopisuje WP8.

```bash
# instalacja (Python 3.13+; np. `uv python install 3.13`)
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # zależności i sam pakiet (-e .)
cp .env.example .env                                   # uzupełnij klucz API

# rozwój: testy, lint, walidacja configu
pip install -r requirements-dev.txt
pytest && ruff check . && ruff format --check .
python -m odwolania2json.registry                      # wszystkie błędy config/ naraz

# przetworzenie: wszystko z input/ → output/
python -m odwolania2json --input input --output output [--trace traces] [--config config]
./start.sh                                             # Windows: start.bat; tworzy .venv przy pierwszym uruchomieniu
./start_bez_niepewnosci.sh                             # to samo bez oznaczania niepewności typu (Windows: start_bez_niepewnosci.bat)
python -m odwolania2json ... --uncertain-output empty_object   # niepewny typ → {} zamiast JSON-a z flagą

# GUI (WP9, opcjonalne): PDF albo folder; przy każdym pliku typ i pewność modelu decyzyjnego
# (rozwinięcie: pewność dla wszystkich typów) i JSON; niepewny typ i błędy na górze listy;
# folder → ZIP z JSON-ami w strukturze katalogów
gui.bat                                                # albo: python -m odwolania2json.gui [--port 8765]
python -m odwolania2json.gui --no-llm                  # typ z Basala, pola bez Bielika (lżej dla API)
python -m odwolania2json.gui --no-api                  # bez modeli: typ ze słów kluczowych
# Ustawienia (zębatka): które typy wykrywać i prompt każdego typu dla modelu decyzyjnego. Zapis tylko
# w .cache/gui/settings.json (nakładany w pamięci), config/ zostaje bez zmian. Krótkie nazwy typów
# w GUI: src/odwolania2json/gui/names.json (model dostaje label z configu)
# „+ Dodaj typ dokumentu” (w zębatce): nazwa, opis dla modelu, „czym NIE jest”, słowa kluczowe, strony
# i pola (ścieżka, typ wartości z gui/field_types.json, opis dla LLM). Zapis jako zwykły YAML
# config/document_types/<id>.yaml (pierwsza linia: znacznik GUI), więc typ działa też w CLI.
# Przed przyjęciem przechodzi registry.load; z GUI da się usunąć tylko typy utworzone w GUI.
# Uwaga: nowy typ konkuruje w klasyfikacji z trzema typami zadania; typów testowych nie commitujemy.
# Gotowy przykład (odpowiedź Zamawiającego na odwołanie): examples/document_types/kontrodwolanie.yaml.
# Włączenie: skopiuj do config/document_types/. Sprawdzone 2026-11-22 na data/synthetic 101, 106, 112,
# 117: 4/4 typy, 44/44 pola; odwołania z tych spraw dalej jako odwolanie; reguła require_any
# pasuje do 20/20 odpowiedzi i 0/79 odwołań (synthetic + dane/).

# OCR (ADR-2): lokalny Tesseract; pierwsze uruchomienie pobiera .cache/tessdata/pol.traineddata (19 MB)
python scripts/ocr_smoke.py "data/hacknation-2026/szablon-aplikacja/input/case1/przyklad odwolanie.pdf" --pages 1,2

# endpoint modeli (WP11): MODELS_BASE_URL i LLM_API_KEY w .env
./scripts/models.sh                                  # lista modeli Bielika i Basala
./scripts/bielik.sh "tekst"                          # JSON wymuszony schematem (-s schemat.json, -f plik.txt)
./scripts/basal.sh "tekst"                           # decyzje z prawdopodobieństwami (-q pytania.json)

# pomiary po ludzku (wyniki z datą w reports/, szczegóły w reports/runs/)
./pomiar.sh testy | modele | plik X.pdf | szybki | skany | dev | holdout | wszystko | dane | wyniki

# dane organizatora i ewaluacja
scripts/fetch_data.sh
python -m eval.run --split dev --oracle                # sama ekstrakcja (typ z nazwy), losowe nazwy plików
python -m eval.run --split holdout                     # pełny przebieg z klasyfikacją
python -m eval.run --split skany --oracle              # 30 prawdziwych skanów z dane/skany/ (3.3)
python -m eval.choice_eval                             # same pola choice (np. czynnosc_powod_id) na dane/ i skanach, kilka minut

# dane publiczne (WP10, 3.6): pliki tylko w data/
python -m eval.fetch_negatives                         # 68 negatywów do data/negatives/
python -m eval.run --split neg                         # pełny przebieg: odsetek fałszywie rozpoznanych
python -m eval.classify_eval --backends basal --only-negatives   # sama klasyfikacja, ok. 2 min
python -m eval.run --split web                         # prawdziwe sprawy z data/web/sprawy/
python -m eval.run --split holdout --data-root data/scan-sim/holdout   # skany symulowane z holdoutu: OCR + klasyfikacja
python -m eval.czynnosc_kio                            # decyzja czynnosc_powod_id na zarzutach z wyroków KIO
python -m eval.czynnosc_kio --dump fragmenty.jsonl --ids 37190,37195   # fragmenty do etykietowania

# OCR (ADR-2): skany symulowane z holdoutu i jakość tekstu względem warstwy tekstowej oryginału
python -m eval.simulate_scans --src data/hacknation-2026/dane --out data/scan-sim/holdout --cases holdout
python -m eval.ocr_text_metrics --original data/hacknation-2026/dane --scanned data/scan-sim/holdout \
    --report reports/ocr_scan-sim_holdout.json        # --backend endpoint --base-url ...: porównanie z modelem VLM
```

## 14. Czego NIE robimy (i dlaczego)

- **Nie pomijamy plików dlatego, że dokument główny o nich nie wspomina.** Poprzednia wersja README opierała się na takiej selekcji. W 12/60 spraw treningowych tekst odwołania nie zawiera ani słowa „przelew”, „opłata”, „wpis”, „wadium” czy „uiszczenie” (np. `przyklad_13`), a wzorzec zawiera `przelew.json`. Taka reguła zerowałaby wszystkie pola przelewu w ok. 20% spraw. Każdy plik oceniamy samodzielnie.
- **Nie sprawdzamy spójności między dokumentami sprawy jako warunku wyniku.** Organizator ocenia każdy JSON osobno. Ewentualne porównania między plikami (np. ten sam NIP mocodawcy i odwołującego) mogą tylko pomóc wybrać kandydata, nigdy wyzerować wynik.
- **Nie dzielimy przelewów na podtypy** (wadium, wpis, opłata skarbowa). Schemat jest jeden.
- **Kontrodwołanie nie jest osobną klasą.** Zadanie go nie definiuje.
- **Nie budujemy systemu obsługi spraw KIO** (FAQ). Prototyp PDF → JSON.
- **Nie instalujemy żadnego modelu na maszynie organizatora** (Q7). Modele językowe idą przez API. Wyjątek: OCR działa lokalnie (Tesseract, ADR-2), co wymogi dopuszczają.
- **Nie wyciągamy danych z negatywu**, nawet jeśli ma pola z tej samej dziedziny (TED, BZP, postanowienie KIO). Negatyw dostaje `{}` (ADR-6).
- **Ocena merytoryczna i terminy** (np. czy odwołanie wniesiono w terminie) są poza zakresem.

## 15. Źródła

- Repozytorium zadania: https://github.com/Urzad-Zamowien-Publicznych/hacknation-2026
  - opis i wymagania: `README.md`; schematy: `oczekiwane-json/`; dane: `dane/`; szablon: `szablon-aplikacja/`
- FAQ Odwołania2JSON v1.0 (od organizatora). Najważniejsze punkty są w sekcjach 1, 2 i 11 tego pliku.
- Definicja F1, do której odsyła FAQ: https://www.flowhunt.io/pl/slownik/f1-score/
- Ustalenia z organizatorami (2026-11-21, ustnie i na Discordzie): sekcja 11.1 (Q1, Q2, Q3, Q7, Q9) oraz 3.5.
- Basal: https://github.com/rkinas/basal, karta modelu: https://huggingface.co/Remek/basal-1.0-4.5B. API i dostępne typy pytań weryfikujemy dla przypiętej wersji.
- F1: https://en.wikipedia.org/wiki/F-score
- OCR (ADR-2): LightOnOCR-2-1B https://huggingface.co/lightonai/LightOnOCR-2-1B (blog: https://huggingface.co/blog/lightonai/lightonocr-2), LightOnOCR-3-4B https://huggingface.co/lightonai/LightOnOCR-3-4B, PUMA (polski benchmark multimodalny, tab. 3) https://arxiv.org/abs/2608.21853, polskie zbiory OCR https://huggingface.co/collections/Lukaszl/polish-ocr-benchmarks-results
