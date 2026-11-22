"""Syntetyczne sprawy z referencjami i odpowiedziami na odwołanie (negatywy).

    python -m eval.make_synthetic [--out data/synthetic] [--cases 20] [--seed 2026]
    python -m eval.run --split all --data-root data/synthetic

Każda sprawa ``przyklad_NNN`` (od 101, żeby nie trafiać w poprawki z ``reference_fixes.yaml``)
ma ten sam układ co ``dane/``: ``odwolanie.pdf`` + ``.json``, ``pelnomocnictwo.pdf`` + ``.json``,
``potwierdzenie_przelewu.pdf`` + ``przelew.json``. Do tego ``odpowiedz_na_odwolanie.pdf``:
pismo Zamawiającego do KIO w tej samej sprawie, bez referencji, więc ewaluacja traktuje je jako
negatyw (oczekiwane ``{}``). To trudny negatyw: te same strony, numery i etykiety co w odwołaniu.

Dokumenty celowo różnią się od szablonów organizatora (kolejność bloków, zapis dat, NIP z
kreskami, nazwiska w bierniku, inne układy banków), żeby mierzyć uogólnianie, a nie szablon (Z3).
Wszystkie identyfikatory mają prefiks 999, e-maile domenę ``.example``, nazwy są fikcyjne.
PDF-y mają warstwę tekstową (czcionka TTF osadzona przez pypdfium2, bez nowych zależności).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import random
import shutil
import textwrap
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfr
import yaml

FONTS = [
    Path(r"C:\Windows\Fonts\LiberationSans-Regular.ttf"),
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
]
DICT = Path("config/dictionaries/czynnosc_powod.yaml")

MONTHS = [
    "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
    "lipca", "sierpnia", "września", "października", "listopada", "grudnia",
]  # fmt: skip

# ---------------------------------------------------------------- PDF


class Pdf:
    """Prosty skład tekstu: linie, akapity z zawijaniem, stopka „Strona X z Y”."""

    W, H, LEFT, TOP, BOTTOM, SIZE, LEAD, WRAP = 595, 842, 56, 790, 70, 10.5, 14.5, 96

    def __init__(self, footer: str | None = None):
        self.pages: list[list[str]] = [[]]
        self.footer = footer
        self.max_lines = int((self.TOP - self.BOTTOM) / self.LEAD)

    def line(self, text: str = "") -> None:
        if len(self.pages[-1]) >= self.max_lines:
            self.pages.append([])
        self.pages[-1].append(text)

    def para(self, text: str, indent: str = "") -> None:
        for ln in textwrap.wrap(
            text, self.WRAP, subsequent_indent=indent, break_on_hyphens=False
        ) or [""]:
            self.line(ln)

    def lines(self, block: str) -> None:
        for ln in block.splitlines():
            self.para(ln) if len(ln) > self.WRAP else self.line(ln)

    def gap(self) -> None:
        if self.pages[-1]:
            self.line("")

    def page_break(self) -> None:
        if self.pages[-1]:
            self.pages.append([])

    def save(self, path: Path, font_file: Path) -> None:
        data = font_file.read_bytes()
        doc = pdfium.PdfDocument(pdfr.FPDF_CreateNewDocument())
        buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
        font = pdfr.FPDFText_LoadFont(doc.raw, buf, len(data), pdfr.FPDF_FONT_TRUETYPE, True)
        n = len(self.pages)
        for i, lines in enumerate(self.pages, start=1):
            page = doc.new_page(self.W, self.H)
            rows = [(t, self.TOP - self.LEAD * k) for k, t in enumerate(lines)]
            if self.footer is not None:
                rows.append((f"Strona {i} z {n}", 40))
                if self.footer and i > 1:
                    rows.append((self.footer, 28))
            for text, y in rows:
                if not text.strip():
                    continue
                obj = pdfr.FPDFPageObj_CreateTextObj(doc.raw, font, self.SIZE)
                ws = ctypes.create_string_buffer((text + "\0").encode("utf-16-le"))
                pdfr.FPDFText_SetText(obj, ctypes.cast(ws, ctypes.POINTER(pdfr.FPDF_WCHAR)))
                pdfr.FPDFPageObj_Transform(obj, 1, 0, 0, 1, self.LEFT, y)
                pdfr.FPDFPage_InsertObject(page.raw, obj)
            pdfr.FPDFPage_GenerateContent(page.raw)
        doc.save(path)
        doc.close()


# ---------------------------------------------------------------- dane losowe

MALE = [
    ("Jan", "Jana"), ("Piotr", "Piotra"), ("Tomasz", "Tomasza"), ("Michał", "Michała"),
    ("Krzysztof", "Krzysztofa"), ("Andrzej", "Andrzeja"), ("Kamil", "Kamila"), ("Adam", "Adama"),
    ("Łukasz", "Łukasza"), ("Grzegorz", "Grzegorza"), ("Wojciech", "Wojciecha"),
    ("Rafał", "Rafała"), ("Jakub", "Jakuba"), ("Bartosz", "Bartosza"), ("Mateusz", "Mateusza"),
    ("Dariusz", "Dariusza"), ("Sebastian", "Sebastiana"), ("Robert", "Roberta"),
]  # fmt: skip
FEMALE = [
    ("Anna", "Annę"), ("Katarzyna", "Katarzynę"), ("Magdalena", "Magdalenę"),
    ("Agnieszka", "Agnieszkę"), ("Joanna", "Joannę"), ("Ewa", "Ewę"), ("Monika", "Monikę"),
    ("Natalia", "Natalię"), ("Karolina", "Karolinę"), ("Barbara", "Barbarę"),
    ("Aleksandra", "Aleksandrę"), ("Paulina", "Paulinę"), ("Dorota", "Dorotę"), ("Iwona", "Iwonę"),
]  # fmt: skip
# (mężczyzna, kobieta); biernik liczony regułą niżej
SURNAMES = [
    ("Kowalski", "Kowalska"), ("Wiśniewski", "Wiśniewska"), ("Zieliński", "Zielińska"),
    ("Lewandowski", "Lewandowska"), ("Kamiński", "Kamińska"), ("Dąbrowski", "Dąbrowska"),
    ("Szymański", "Szymańska"), ("Jankowski", "Jankowska"), ("Wróblewski", "Wróblewska"),
    ("Nowicki", "Nowicka"), ("Sadowski", "Sadowska"), ("Ostrowski", "Ostrowska"),
    ("Nowak", "Nowak"), ("Wójcik", "Wójcik"), ("Mazur", "Mazur"), ("Krawczyk", "Krawczyk"),
    ("Kaczmarek", "Kaczmarek"), ("Pawlak", "Pawlak"), ("Sikora", "Sikora"), ("Baran", "Baran"),
    ("Michalak", "Michalak"), ("Czarnecki", "Czarnecka"), ("Górski", "Górska"), ("Jasiński", "Jasińska"),
]  # fmt: skip


def _acc_surname(s: str, female: bool) -> str:
    if female:
        if s.endswith(("ska", "cka", "dzka")):
            return s[:-1] + "ą"
        return s[:-1] + "ę" if s.endswith("a") else s
    if s.endswith(("ski", "cki", "dzki")):
        return s + "ego"
    if s.endswith("a"):
        return s[:-1] + "ę"
    if s.endswith("ek"):
        return s[:-2] + "ka"
    return s + "a"


@dataclass
class Person:
    first: str
    last: str
    female: bool
    first_acc: str

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"

    @property
    def acc(self) -> str:
        return f"{self.first_acc} {_acc_surname(self.last, self.female)}"


CITIES = [
    ("Warszawa", "00-", "Warszawie"), ("Kraków", "30-", "Krakowie"), ("Wrocław", "50-", "Wrocławiu"),
    ("Poznań", "60-", "Poznaniu"), ("Gdańsk", "80-", "Gdańsku"), ("Łódź", "90-", "Łodzi"),
    ("Lublin", "20-", "Lublinie"), ("Katowice", "40-", "Katowicach"), ("Szczecin", "70-", "Szczecinie"),
    ("Rzeszów", "35-", "Rzeszowie"), ("Opole", "45-", "Opolu"), ("Kielce", "25-", "Kielcach"),
]  # fmt: skip
# fikcyjne miejscowości zamawiających (jak „Modrzewo” u organizatora)
TOWNS = [
    ("Jarzębinów", "Jarzębinowie", "Jarzębinowa"), ("Olszanka Górna", "Olszance Górnej", "Olszanki Górnej"),
    ("Brzezinowo", "Brzezinowie", "Brzezinowa"), ("Kamienna Struga", "Kamiennej Strudze", "Kamiennej Strugi"),
    ("Lipowiec Wielki", "Lipowcu Wielkim", "Lipowca Wielkiego"), ("Wrzosowo", "Wrzosowie", "Wrzosowa"),
    ("Dębogóra", "Dębogórze", "Dębogóry"), ("Sokolniki Nowe", "Sokolnikach Nowych", "Sokolnik Nowych"),
    ("Jaworzyna Mała", "Jaworzynie Małej", "Jaworzyny Małej"), ("Topolin", "Topolinie", "Topolina"),
]  # fmt: skip
STREETS = [
    "Słoneczna", "Polna", "Leśna", "Ogrodowa", "Kościuszki", "Mickiewicza", "Długa", "Kolejowa",
    "Przemysłowa", "Fabryczna", "Lipowa", "Grunwaldzka", "Wojska Polskiego", "Sienkiewicza",
]  # fmt: skip
STEMS = [
    "Arvento", "Belcor", "Cenvia", "Delmara", "Ekovent", "Feroplan", "Gravis", "Holtera", "Inveco",
    "Jasmar", "Kortex", "Lumetra", "Marvik", "Nordal", "Orvena", "Peltron", "Quadris", "Rombex",
    "Silvara", "Tecmar", "Ultrex", "Vertano", "Wolmex", "Zentra", "Altimo", "Brovan", "Cordis",
]  # fmt: skip
TRADES = [
    ("Budownictwo", "roboty"), ("Systemy IT", "it"), ("Medical", "med"), ("Instalacje", "roboty"),
    ("Logistyka", "transport"), ("Energia", "energia"), ("Serwis", "uslugi"), ("Infrastruktura", "roboty"),
    ("Technologie", "it"), ("Transport", "transport"), ("Ekologia", "uslugi"), ("Farmacja", "med"),
]  # fmt: skip
FORMS = ["sp. z o.o.", "S.A.", "sp. z o.o. sp.k.", "sp.j.", "Spółka Akcyjna", "Sp. z o.o."]
TITLES = {
    "roboty": [
        "Przebudowa drogi gminnej nr {n} wraz z budową chodnika i oświetlenia ulicznego",
        "Termomodernizacja budynku Szkoły Podstawowej nr {k} w {town_loc}",
        "Budowa sieci kanalizacji sanitarnej w {town_loc} – etap {k}",
    ],
    "it": [
        "Dostawa sprzętu komputerowego i oprogramowania dla jednostek organizacyjnych",
        "Wdrożenie zintegrowanego systemu informatycznego klasy ERP wraz z usługą utrzymania",
        "Dostawa i wdrożenie systemu elektronicznego obiegu dokumentów",
    ],
    "med": [
        "Dostawa produktów leczniczych i wyrobów medycznych – {k} pakietów",
        "Dostawa aparatury medycznej na potrzeby Oddziału Kardiologii",
        "Dostawa odczynników laboratoryjnych wraz z dzierżawą analizatorów",
    ],
    "transport": [
        "Świadczenie usług przewozu uczniów do szkół w roku szkolnym 2026/2027",
        "Dostawa {k} autobusów niskoemisyjnych wraz z infrastrukturą ładowania",
        "Odbiór i transport odpadów komunalnych z terenu Gminy {town}",
    ],
    "energia": [
        "Dostawa energii elektrycznej dla obiektów Zamawiającego w latach 2027–2028",
        "Budowa instalacji fotowoltaicznych na budynkach użyteczności publicznej",
    ],
    "uslugi": [
        "Kompleksowe sprzątanie i utrzymanie czystości w budynkach Zamawiającego",
        "Utrzymanie zieleni miejskiej na terenie {town_gen} w latach 2027–2029",
        "Świadczenie usług ochrony fizycznej osób i mienia",
    ],
}
LAW_FIRMS = [
    "Kancelaria Radcy Prawnego {p}",
    "Kancelaria Adwokacka adw. {p}",
    "{l1} {l2} i Wspólnicy Kancelaria Prawna sp.k.",
    "Kancelaria Prawa Zamówień Publicznych {l1} sp. z o.o.",
    "{l1} & {l2} Adwokaci i Radcowie Prawni s.c.",
]
BANKS = [
    "Bank Vistula S.A.",
    "Ekobank",
    "Bank Spółdzielczy w Topolinie",
    "Nordea Polska Bank S.A. (fikc.)",
]


class Gen:
    def __init__(self, seed: int):
        self.r = random.Random(seed)
        self.used: set[str] = set()

    # numery z prefiksem 999 i poprawną sumą kontrolną (tam, gdzie jest)
    def _uniq(self, make) -> str:
        while True:
            v = make()
            if v not in self.used:
                self.used.add(v)
                return v

    def nip(self) -> str:
        def make():
            while True:
                d = "999" + "".join(str(self.r.randint(0, 9)) for _ in range(6))
                c = (
                    sum(int(x) * w for x, w in zip(d, (6, 5, 7, 2, 3, 4, 5, 6, 7), strict=True))
                    % 11
                )
                if c < 10:
                    return d + str(c)

        return self._uniq(make)

    def regon(self) -> str:
        def make():
            d = "999" + "".join(str(self.r.randint(0, 9)) for _ in range(5))
            c = sum(int(x) * w for x, w in zip(d, (8, 9, 2, 3, 4, 5, 6, 7), strict=True)) % 11
            return d + str(c % 10)

        return self._uniq(make)

    def krs(self) -> str:
        return self._uniq(lambda: "999" + "".join(str(self.r.randint(0, 9)) for _ in range(7)))

    def pesel(self) -> str:
        def make():
            y, m, d = self.r.randint(60, 99), self.r.randint(1, 12), self.r.randint(1, 28)
            s = f"{y:02d}{m:02d}{d:02d}" + "".join(str(self.r.randint(0, 9)) for _ in range(4))
            c = sum(int(x) * w for x, w in zip(s, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3), strict=True))
            return s + str((10 - c % 10) % 10)

        return self._uniq(make)

    def account(self) -> str:
        def make():
            bban = "".join(str(self.r.randint(0, 9)) for _ in range(24))
            check = 98 - int(bban + "252100") % 97
            return f"{check:02d}{bban}"

        return self._uniq(make)

    def person(self, female: bool | None = None) -> Person:
        female = self.r.random() < 0.5 if female is None else female
        first, first_acc = self.r.choice(FEMALE if female else MALE)
        last = self.r.choice(SURNAMES)[1 if female else 0]
        return Person(first, last, female, first_acc)

    def address(self, city=None) -> tuple[str, str]:
        city = city or self.r.choice(CITIES)
        street = f"ul. {self.r.choice(STREETS)} {self.r.randint(1, 160)}"
        if self.r.random() < 0.3:
            street += f"/{self.r.randint(1, 40)}"
        return f"{street}, {city[1]}{self.r.randint(100, 999)} {city[0]}", city

    def company(self, trade: tuple[str, str] | None = None) -> dict:
        trade = trade or self.r.choice(TRADES)
        name = f"{self.r.choice(STEMS)} {trade[0]} {self.r.choice(FORMS)}"
        addr, city = self.address()
        return {"kind": "spolka", "nazwa": name, "addr": addr, "city": city[0], "city_loc": city[2], "krs": self.krs(),
                "nip": self.nip(), "regon": self.regon(), "trade": trade[1]}  # fmt: skip

    def sole_trader(self) -> dict:
        p = self.person()
        stem = self.r.choice(STEMS).upper()
        suffix = self.r.choice(["-BUD", "-TECH", "-MED", "-TRANS", " SERWIS", "-EKO"])
        addr, city = self.address()
        trade = {"-BUD": "roboty", "-TECH": "it", "-MED": "med", "-TRANS": "transport"}
        return {"kind": "jdg", "nazwa": f"{stem}{suffix} {p.name}", "owner": p, "addr": addr,
                "city": city[0], "city_loc": city[2], "krs": None, "nip": self.nip(), "regon": self.regon(),
                "trade": trade.get(suffix, "uslugi")}  # fmt: skip

    def zamawiajacy(self, town) -> dict:
        kinds = [
            (f"Gmina {town[0]}", False),
            (f"Zarząd Dróg Powiatowych w {town[1]}", False),
            (f"Szpital Powiatowy w {town[1]}", False),
            (f"Przedsiębiorstwo Wodociągów i Kanalizacji w {town[1]} sp. z o.o.", True),
            (f"Miejskie Przedsiębiorstwo Komunikacyjne w {town[1]} sp. z o.o.", True),
            (f"Zespół Szkół Technicznych w {town[1]}", False),
            (f"Centrum Usług Wspólnych Gminy {town[0]}", False),
        ]
        name, has_krs = self.r.choice(kinds)
        street = f"ul. {self.r.choice(STREETS)} {self.r.randint(1, 60)}"
        post = f"{self.r.randint(10, 99)}-{self.r.randint(100, 999)}"
        mail = f"zamowienia@{self.r.choice(STEMS).lower()}.example"
        return {"nazwa": name, "addr": f"{street}, {post} {town[0]}", "krs": self.krs() if has_krs else None,
                "nip": self.nip(), "regon": self.regon(), "mail": mail, "town": town[0]}  # fmt: skip


def wpis_amount(c) -> int:
    """Wpis od odwołania: roboty 10 000 / 20 000 zł, dostawy i usługi 7 500 / 15 000 zł (krajowe / unijne)."""
    works = c.odw["trade"] == "roboty"
    if c.ted:
        return 20000 if works else 15000
    return 10000 if works else 7500


def pl_date(d: date, style: str) -> str:
    if style == "long":
        return f"{d.day} {MONTHS[d.month - 1]} {d.year} r."
    if style == "roku":
        return f"{d.day} {MONTHS[d.month - 1]} {d.year} roku"
    if style == "dots":
        return f"{d.day:02d}.{d.month:02d}.{d.year} r."
    return d.isoformat()


def nip_fmt(nip: str, dashed: bool) -> str:
    return f"{nip[:3]}-{nip[3:6]}-{nip[6:8]}-{nip[8:]}" if dashed else nip


def account_fmt(acc: str, style: str) -> str:
    if style == "plain":
        return acc
    if style == "pl":
        return "PL" + acc
    groups = " ".join([acc[:2]] + [acc[i : i + 4] for i in range(2, 26, 4)])
    return ("PL" + groups) if style == "pl_groups" else groups


def amount_fmt(x: float) -> str:
    whole = f"{int(x):,}".replace(",", " ")
    return f"{whole},{round((x - int(x)) * 100):02d}"


# ---------------------------------------------------------------- czynności

# id: (zdanie „Zamawiający w dniu …”, pozycja listy zaskarżonych, nagłówek zarzutu nr 1, art.)
CZYNNOSCI = {
    1: ("odrzucił ofertę Odwołującego, o czym poinformował wykonawców",
        "odrzuceniu oferty Odwołującego",
        "bezpodstawnego odrzucenia oferty Odwołującego", "art. 226 ust. 1 pkt 5 Pzp"),
    2: ("dokonał wyboru oferty najkorzystniejszej złożonej przez wykonawcę {winner}",
        "wyborze oferty wykonawcy {winner} jako najkorzystniejszej",
        "wadliwej oceny ofert i wyboru oferty, która nie jest najkorzystniejsza", "art. 239 ust. 1 Pzp"),
    3: ("wykluczył Odwołującego z postępowania",
        "wykluczeniu Odwołującego z postępowania",
        "bezpodstawnego wykluczenia Odwołującego z postępowania", "art. 109 ust. 1 pkt 5 Pzp"),
    4: ("opublikował ogłoszenie o zamówieniu i udostępnił Specyfikację Warunków Zamówienia",
        "ustaleniu w SWZ warunków udziału w postępowaniu w sposób nieproporcjonalny",
        "ustalenia w SWZ nieproporcjonalnych warunków udziału w postępowaniu", "art. 112 ust. 1 Pzp"),
    5: ("zmodyfikował treść SWZ, zmieniając wymagania dotyczące doświadczenia wykonawcy",
        "modyfikacji treści SWZ w zakresie warunku doświadczenia",
        "modyfikacji SWZ ograniczającej konkurencję", "art. 137 ust. 1 w zw. z art. 16 Pzp"),
    6: ("udzielił odpowiedzi na pytania wykonawców dotyczące treści SWZ",
        "udzieleniu wyjaśnień treści SWZ, które zmieniają jej znaczenie",
        "udzielenia wyjaśnień treści SWZ sprzecznych z jej postanowieniami", "art. 135 ust. 2 Pzp"),
    7: ("dokonał wyboru oferty wykonawcy {winner}, nie odrzucając tej oferty",
        "zaniechaniu odrzucenia oferty wykonawcy {winner}",
        "zaniechania odrzucenia oferty wykonawcy {winner} niezgodnej z warunkami zamówienia",
        "art. 226 ust. 1 pkt 5 Pzp"),
    8: ("dokonał wyboru oferty wykonawcy {winner}, nie wykluczając go z postępowania",
        "zaniechaniu wykluczenia wykonawcy {winner}",
        "zaniechania wykluczenia z postępowania wykonawcy {winner}", "art. 109 ust. 1 pkt 8 Pzp"),
    9: ("unieważnił postępowanie o udzielenie zamówienia",
        "unieważnieniu postępowania",
        "bezpodstawnego unieważnienia postępowania", "art. 255 pkt 3 Pzp"),
    10: ("poinformował o wyborze oferty najkorzystniejszej, zaniechawszy unieważnienia postępowania",
         "zaniechaniu unieważnienia postępowania obarczonego niemożliwą do usunięcia wadą",
         "zaniechania unieważnienia postępowania", "art. 255 pkt 6 Pzp"),
    11: ("opublikował SWZ wraz z opisem przedmiotu zamówienia (załącznik nr 1 do SWZ)",
         "opisaniu przedmiotu zamówienia w sposób utrudniający uczciwą konkurencję",
         "opisania przedmiotu zamówienia w sposób utrudniający uczciwą konkurencję", "art. 99 ust. 4 Pzp"),
    12: ("udostępnił SWZ wraz z projektowanymi postanowieniami umowy (załącznik nr 5 do SWZ)",
         "ukształtowaniu projektowanych postanowień umowy w sposób rażąco niekorzystny dla wykonawcy",
         "ustalenia w projektowanych postanowieniach umowy kar umownych w rażącej wysokości",
         "art. 433 pkt 2 Pzp"),
}  # fmt: skip
FILLER = [
    "Odwołujący ma interes w uzyskaniu zamówienia, a w wyniku naruszenia przez Zamawiającego przepisów "
    "ustawy może ponieść szkodę polegającą na utracie możliwości uzyskania zamówienia i zysku, który "
    "zamierzał osiągnąć w związku z jego realizacją.",
    "Zgodnie z utrwalonym orzecznictwem Krajowej Izby Odwoławczej Zamawiający jest zobowiązany do "
    "przygotowania i przeprowadzenia postępowania w sposób zapewniający zachowanie uczciwej konkurencji "
    "oraz równe traktowanie wykonawców, a także w sposób przejrzysty i proporcjonalny.",
    "Treść wyjaśnień złożonych przez wykonawcę nie pozwala na ustalenie, że zaoferowane rozwiązanie spełnia "
    "wymagania określone w opisie przedmiotu zamówienia. Zamawiający nie zweryfikował złożonych dokumentów "
    "z należytą starannością, poprzestając na deklaracji wykonawcy.",
    "Termin na wniesienie odwołania został zachowany. Kopia odwołania została przekazana Zamawiającemu przed "
    "upływem terminu na jego wniesienie, a wpis od odwołania został uiszczony na rachunek Urzędu Zamówień "
    "Publicznych.",
    "Zamawiający, dokonując oceny ofert, pominął okoliczności wynikające z dokumentacji postępowania, "
    "w szczególności z protokołu z otwarcia ofert oraz z korespondencji prowadzonej z wykonawcami w toku "
    "badania ofert.",
    "W ocenie Odwołującego przedstawione okoliczności jednoznacznie wskazują, że czynność Zamawiającego "
    "została dokonana z naruszeniem przepisów ustawy, co miało istotny wpływ na wynik postępowania.",
]


# ---------------------------------------------------------------- sprawa


@dataclass
class Case:
    n: int
    odw: dict  # odwołujący (lider przy konsorcjum)
    partner: dict | None
    zams: list[dict]  # zamawiający, [0] prowadzi postępowanie
    lawyers: list[Person]
    law_firm: str
    law_mail: str
    law_city: str
    powod: int
    czyn_date: date
    odw_date: date
    header: str | None  # styl daty nagłówka albo brak nagłówka
    title: str
    ref_no: str
    bzp: str | None  # "2026/BZP 00123456"
    ted: tuple[str, str] | None  # ("160", "999682")
    winner: str


def make_case(g: Gen, n: int) -> Case:
    r = g.r
    roll = r.random()
    odw = g.sole_trader() if roll < 0.25 else g.company()
    partner = g.company() if 0.25 <= roll < 0.4 else None
    town = r.choice(TOWNS)
    zams = [g.zamawiajacy(town)]
    if r.random() < 0.2:
        zams.append(g.zamawiajacy(r.choice([t for t in TOWNS if t != town])))
    lawyers = [g.person() for _ in range(r.choice([1, 1, 2, 2, 3]))]
    l1, l2 = lawyers[0].last, (lawyers[1].last if len(lawyers) > 1 else g.person().last)
    law_firm = r.choice(LAW_FIRMS).format(p=lawyers[0].name, l1=l1, l2=l2)
    dom = r.choice(["kancelaria", "lex", "legal", "adwokaci", "prawo"])
    law_mail = r.choice(
        [
            f"biuro@{l1.lower()}-{dom}.example",
            f"{lawyers[0].first[0].lower()}.{l1.lower()}@{dom}.example",
        ]
    )
    law_mail = law_mail.translate(str.maketrans("ąćęłńóśźż", "acelnoszz"))
    powod = r.choice(list(CZYNNOSCI))
    czyn_date = date(2026, 1, 1) + timedelta(days=r.randint(10, 300))
    odw_date = czyn_date + timedelta(days=r.randint(4, 10))
    header = r.choice(["long", "long", "roku", "dots", "dnia", None, None])
    trade = odw["trade"] if odw["trade"] in TITLES else "uslugi"
    title = r.choice(TITLES[trade]).format(
        n=r.randint(100, 999), k=r.randint(2, 9), town=town[0], town_loc=town[1], town_gen=town[2]
    )
    ref_no = r.choice([
        f"ZP.271.{r.randint(1, 90)}.2026", f"DZP/{r.randint(10, 99)}/2026", f"SA.270.{r.randint(1, 30)}.2026",
        f"ZOZ/ZP/{r.randint(1, 60)}/26", f"IR.271.{r.randint(1, 140)}.2026", f"WI-ZP.272.{r.randint(1, 20)}.2026",
    ])  # fmt: skip
    eu = r.random() < 0.6
    bzp = None if eu and r.random() < 0.5 else f"2026/BZP {r.randint(999000, 999999):08d}"
    ted = (str(r.randint(100, 240)), f"{r.randint(999000, 999999)}") if eu else None
    winner = g.company()["nazwa"]
    return Case(n, odw, partner, zams, lawyers, law_firm, law_mail, r.choice(CITIES)[0], powod,
                czyn_date, odw_date, header, title, ref_no, bzp, ted, winner)  # fmt: skip


def _ids(g: Gen, ent: dict, dashed: bool, one_line: bool) -> list[str]:
    parts = []
    if ent.get("krs"):
        parts.append(f"KRS: {ent['krs']}")
    parts.append(f"NIP: {nip_fmt(ent['nip'], dashed)}")
    parts.append(f"REGON: {ent['regon']}")
    return [", ".join(parts)] if one_line else parts


def write_odwolanie(g: Gen, c: Case, out: Path, font: Path) -> dict:
    r = g.r
    pdf = Pdf(footer=r.choice(["", f"Odwołanie – postępowanie nr {c.ref_no}"]))
    dashed, one_line = r.random() < 0.35, r.random() < 0.7
    if c.header:
        if c.header == "dnia":
            pdf.line(f"{c.law_city}, dnia {pl_date(c.odw_date, 'dots')}")
        else:
            pdf.line(f"{c.law_city}, {pl_date(c.odw_date, c.header)}")
        pdf.gap()
    pdf.lines(r.choice([
        "Prezes Krajowej Izby Odwoławczej\nul. Postępu 17a\n02-676 Warszawa",
        "Krajowa Izba Odwoławcza\nul. Postępu 17A, 02-676 Warszawa",
        "Do Prezesa Krajowej Izby Odwoławczej\nul. Postępu 17a, 02-676 Warszawa\n(za pośrednictwem platformy ePUAP)",
    ]))  # fmt: skip
    pdf.gap()

    def block_odw():
        if c.partner:
            pdf.line("Odwołujący: wykonawcy wspólnie ubiegający się o udzielenie zamówienia:")
            for i, (e, label) in enumerate(((c.odw, "Lider"), (c.partner, "Partner")), start=1):
                pdf.line(f"{i}) {label} konsorcjum: {e['nazwa']}")
                pdf.line(e["addr"])
                pdf.lines("\n".join(_ids(g, e, dashed, True)))
        else:
            pdf.line("Odwołujący:")
            if c.odw["kind"] == "jdg":
                o = c.odw["owner"]
                pdf.line(
                    f"{o.name}, prowadząc{'a' if o.female else 'y'} działalność gospodarczą pod firmą"
                )
                pdf.line(c.odw["nazwa"])
            else:
                pdf.line(c.odw["nazwa"])
            pdf.line(c.odw["addr"])
            pdf.lines("\n".join(_ids(g, c.odw, dashed, one_line)))
        titles = [r.choice(["adw.", "r. pr.", "radca prawny", "adwokat"]) for _ in c.lawyers]
        reps = ", ".join(f"{t} {p.name}" for t, p in zip(titles, c.lawyers, strict=True))
        pdf.para(
            r.choice(
                ["reprezentowany przez: ", "pełnomocnik: ", "reprezentowany przez pełnomocnika: "]
            )
            + reps
        )
        pdf.para(f"adres do korespondencji: {c.law_firm}, {g.address()[0]}")
        pdf.line(f"e-mail: {c.law_mail}" + r.choice(["", ", tel. 000 000 000"]))

    def block_zam():
        if len(c.zams) == 1:
            z = c.zams[0]
            pdf.line("Zamawiający:")
            pdf.line(z["nazwa"])
            pdf.line(z["addr"])
            pdf.lines("\n".join(_ids(g, z, dashed, one_line)))
            pdf.line(z["mail"])
        else:
            pdf.line("Zamawiający (wspólne przeprowadzenie postępowania, art. 38 Pzp):")
            labels = [
                "Zamawiający prowadzący postępowanie (pełnomocnik):",
                "Zamawiający – uczestnik wspólnego zamówienia:",
            ]
            for i, (z, lab) in enumerate(zip(c.zams, labels, strict=True), start=1):
                pdf.line(f"{i}) {lab}")
                pdf.line(z["nazwa"])
                pdf.line(z["addr"])
                pdf.lines("\n".join(_ids(g, z, dashed, True)))

    order = [block_odw, block_zam] if r.random() < 0.55 else [block_zam, block_odw]
    for b in order:
        b()
        pdf.gap()

    parts = [
        f"postępowania o udzielenie zamówienia publicznego pn. „{c.title}”",
        f"znak sprawy: {c.ref_no}",
    ]
    if c.bzp:
        parts.append(f"ogłoszenie w Biuletynie Zamówień Publicznych nr {c.bzp}")
    if c.ted:
        parts.append(f"ogłoszenie w Dz. Urz. UE nr 2026/S {c.ted[0]}-{c.ted[1]}")
    pdf.para("dotyczy: " + ", ".join(parts))
    wpis = wpis_amount(c)
    pdf.line(f"Wpis od odwołania: {amount_fmt(wpis)} zł")
    pdf.gap()
    pdf.line(r.choice(["ODWOŁANIE", "O D W O Ł A N I E", "ODWOŁANIE WYKONAWCY"]))
    pdf.gap()
    w = c.winner
    sent, item, head, art = (s.format(winner=w) for s in CZYNNOSCI[c.powod])
    who = f"Konsorcjum {c.odw['nazwa']} i {c.partner['nazwa']}" if c.partner else c.odw["nazwa"]
    pdf.para(
        f"Działając w imieniu {who} (dalej: „Odwołujący”), na podstawie pełnomocnictwa w załączeniu, "
        "na podstawie art. 505 ust. 1 i art. 513 pkt 1 i 2 ustawy z dnia 11 września 2019 r. – Prawo "
        "zamówień publicznych (t.j. Dz. U. z 2024 r. poz. 1320 ze zm., dalej: „Pzp”), wnoszę odwołanie "
        f"od niezgodnej z przepisami ustawy czynności Zamawiającego polegającej na {item}."
    )
    pdf.gap()
    pdf.para(f"Zamawiający w dniu {pl_date(c.czyn_date, r.choice(['long', 'roku']))} {sent}.")
    pdf.gap()
    pdf.line("Zaskarżonej czynności zarzucam naruszenie:")
    other = r.sample([k for k in CZYNNOSCI if k != c.powod], 2)
    zarzuty = [(head, art)] + [
        (CZYNNOSCI[k][2].format(winner=w), CZYNNOSCI[k][3]) for k in other[:1]
    ]
    zarzuty.append(
        (
            "naruszenia zasady uczciwej konkurencji i równego traktowania wykonawców",
            "art. 16 pkt 1 Pzp",
        )
    )
    style = r.choice(["nr", "num"])
    for i, (h, a) in enumerate(zarzuty, start=1):
        lead = (
            f"Zarzut nr {i} – {h}, tj. naruszenie {a};"
            if style == "nr"
            else f"{i}) {a} poprzez dopuszczenie się {h};"
        )
        pdf.para(lead)
    pdf.gap()
    pdf.line("W związku z powyższym wnoszę o:")
    for i, t in enumerate([
        "uwzględnienie odwołania w całości;",
        "nakazanie Zamawiającemu unieważnienia zaskarżonej czynności i powtórzenia badania i oceny ofert;",
        "zasądzenie od Zamawiającego na rzecz Odwołującego kosztów postępowania odwoławczego.",
    ], start=1):  # fmt: skip
        pdf.para(f"{i}. {t}")
    pdf.gap()
    pdf.line("UZASADNIENIE")
    for p in r.sample(FILLER, 4):
        pdf.para(p)
        pdf.gap()
    pdf.para(
        f"W postępowaniu ofertę złożył m.in. wykonawca {w} (NIP {g.nip()}, REGON {g.regon()}), którego oferta "
        "została uznana za najkorzystniejszą. Oferta Odwołującego została złożona w terminie."
    )
    pdf.gap()
    for p in r.sample(FILLER, 3):
        pdf.para(p)
        pdf.gap()
    pdf.line("Załączniki:")
    pdf.lines(
        "1) pełnomocnictwo,\n2) dowód uiszczenia wpisu,\n3) dowód przekazania kopii odwołania Zamawiającemu."
    )
    pdf.gap()
    for p in c.lawyers:
        pdf.line("..............................")
        pdf.line(p.name)
    pdf.save(out, font)

    ted = f"{c.ted[1]}-2026" if c.ted else None
    labels = {e["key"]: e["value"] for e in yaml.safe_load(DICT.read_text("utf-8"))["entries"]}
    return {
        "OdwolanieKIO": {
            "data": c.odw_date.isoformat() if c.header else None,
            "czynnosc_dzien": c.czyn_date.isoformat(),
            "czynnosc_powod_id": c.powod,
            "czynnosc_opis": labels[c.powod],
            "miejscowosc": c.law_city if c.header else None,
        },
        "Odwolujacy": [
            {
                "krs": c.odw["krs"],
                "nazwa": c.odw["nazwa"],
                "nip": c.odw["nip"],
                "regon": c.odw["regon"],
                "przez-pelnomocnika": 1,
                "pelnomocnik": {
                    "imie_nazwisko": c.lawyers[0].name,
                    "nazwa": c.law_firm,
                    "mail": c.law_mail,
                },
            }
        ],
        "Zamawiajacy": [
            {
                "krs": z["krs"],
                "nazwa": z["nazwa"],
                "nip": z["nip"],
                "regon": z["regon"],
                "prowadzacy_postepowanie": (1 if i == 0 else 0) if len(c.zams) > 1 else None,
            }
            for i, z in enumerate(c.zams)
        ],
        "ZamowieniePubliczne": {
            "numer_bzp": c.bzp.replace(" ", "") if c.bzp else None,
            "numer_postepowania": c.ref_no,
            "numer_ted": ted,
            "tytul": c.title,
        },
    }


def write_pelnomocnictwo(g: Gen, c: Case, out: Path, font: Path) -> dict:
    r = g.r
    pdf = Pdf(footer=None if r.random() < 0.6 else "")
    mocodawcy = [c.odw] + ([c.partner] if c.partner else [])
    signers = {}
    for m in mocodawcy:
        signers[m["nazwa"]] = (
            [m["owner"]] if m["kind"] == "jdg" else [g.person() for _ in range(r.choice([1, 2]))]
        )
    pesel = r.random() < 0.3
    pes = {p.name: g.pesel() for p in c.lawyers} if pesel else {}
    d = c.odw_date - timedelta(days=r.randint(0, 3))
    style = r.choice(["paragrafy", "proza", "lista"])
    # pełnomocnicy w bierniku („ustanawiam … Jana Kowalskiego”), tylko w zdaniu, nie na liście
    acc = style != "lista" and r.random() < 0.5
    city = c.odw["city"]
    pdf.line(f"{city}, {pl_date(d, r.choice(['long', 'dots']))}" if r.random() < 0.6 else "")
    pdf.gap()
    pdf.line(
        r.choice(["PEŁNOMOCNICTWO", "PEŁNOMOCNICTWO PROCESOWE", "P E Ł N O M O C N I C T W O"])
    )
    pdf.gap()

    def who(m):
        ids = f"KRS {m['krs']}, " if m["krs"] else ""
        ids += f"NIP {m['nip']}, REGON {m['regon']}"
        if m["kind"] == "jdg":
            o = m["owner"]
            return f"{o.name}, prowadząc{'a' if o.female else 'y'} działalność gospodarczą pod firmą {m['nazwa']}, {m['addr']}, {ids}"
        return f"{m['nazwa']} z siedzibą w {m['city_loc']}, {m['addr']}, {ids}"

    def lawyer(p):
        full = ["radcę prawnego", "adwokata"] if acc else ["radca prawny", "adwokat"]
        t = r.choice(["adw.", "r. pr."] + ([] if acc and p.female else full))
        s = f"{t} {p.acc if acc else p.name}"
        if p.name in pes:
            s += f", PESEL {pes[p.name]}"
        else:
            s += f" (nr wpisu {r.choice(['WA', 'KR', 'PO', 'GD'])}-{r.randint(1000, 9999)})"
        return s

    law = ", ".join(lawyer(p) for p in c.lawyers)
    zam = c.zams[0]["nazwa"]
    scope = (f"do reprezentowania Mocodawcy w postępowaniu o udzielenie zamówienia publicznego pn. „{c.title}”, "
             f"nr {c.ref_no}, prowadzonym przez {zam}, w tym do wniesienia odwołania do Prezesa Krajowej Izby "
             "Odwoławczej, udziału w posiedzeniach i rozprawach, składania pism procesowych oraz wniesienia "
             "skargi do sądu zamówień publicznych.")  # fmt: skip
    if style == "paragrafy":
        pdf.line("§ 1.")
        if len(mocodawcy) == 1:
            pdf.para(f"Mocodawca: {who(mocodawcy[0])}.")
        else:
            pdf.para("Mocodawcy (wykonawcy wspólnie ubiegający się o udzielenie zamówienia): "
                     + "; ".join(f"{i}) {who(m)}" for i, m in enumerate(mocodawcy, start=1)) + ".")  # fmt: skip
        pdf.line("§ 2.")
        verb = "Ustanawiam" if len(mocodawcy) == 1 else "Ustanawiamy"
        many = len(c.lawyers) > 1
        if acc:
            pdf.para(f"{verb} {'pełnomocnikami' if many else 'pełnomocnikiem'} {law}.")
        else:
            pdf.para(f"{'Pełnomocnikami są' if many else 'Pełnomocnikiem jest'}: {law}.")
        pdf.line("§ 3.")
        pdf.para("Pełnomocnictwo udzielone zostaje " + scope)
        pdf.line("§ 4.")
        pdf.para(
            "Pełnomocnicy są uprawnieni do działania samodzielnie oraz do udzielania dalszych pełnomocnictw."
        )
    elif style == "proza":
        names = " oraz ".join(who(m) for m in mocodawcy)
        one = len(mocodawcy) == 1
        if acc:  # „ustanawiam pełnomocnikiem” + biernik
            verb = "ustanawiam" if one else "ustanawiamy"
            role = "pełnomocnikami" if len(c.lawyers) > 1 else "pełnomocnikiem"
            pdf.para(f"{names}, {verb} {role} {law}, udzielając pełnomocnictwa " + scope)
        else:
            verb = "udzielam" if one else "udzielamy"
            pdf.para(f"{names}, {verb} niniejszym pełnomocnictwa: {law}, " + scope)
        pdf.gap()
        pdf.para(
            "Pełnomocnictwo obowiązuje do prawomocnego zakończenia postępowania odwoławczego i skargowego."
        )
    else:
        pdf.line("Mocodawca:")
        for m in mocodawcy:
            pdf.para("– " + who(m))
        pdf.line("Pełnomocnik / pełnomocnicy:")
        for p in c.lawyers:
            pdf.para("– " + lawyer(p))
        pdf.line("Zakres umocowania:")
        pdf.para(scope[0].upper() + scope[1:])
    pdf.gap()
    for m in mocodawcy:
        pdf.line(
            f"Za {m['nazwa']}:" if len(mocodawcy) > 1 or r.random() < 0.5 else "Podpis Mocodawcy:"
        )
        for p in signers[m["nazwa"]]:
            pdf.line("....................................")
            role = (
                "właściciel"
                if m["kind"] == "jdg"
                else r.choice(["Prezes Zarządu", "Członek Zarządu", "Prokurent", "Wspólnik"])
            )
            if r.random() < 0.5:
                pdf.line(f"{p.name} – {role}")
            else:
                pdf.line(p.name)
                pdf.line(role)
        pdf.gap()
    pdf.save(out, font)
    return {
        "mocodawca": [
            {
                "data": {
                    "imie_nazwisko": m["owner"].name if m["kind"] == "jdg" else None,
                    "krs": m["krs"],
                    "nazwa": m["nazwa"],
                    "nip": m["nip"],
                    "typ": "osoba_fizyczna" if m["kind"] == "jdg" else "osoba_prawna",
                },
                "podpisujacy": [{"imie_nazwisko": p.name} for p in signers[m["nazwa"]]],
            }
            for m in mocodawcy
        ],
        "pelnomocnicy": [{"imie_nazwisko": p.name, "pesel": pes.get(p.name)} for p in c.lawyers],
    }


def write_przelew(g: Gen, c: Case, out: Path, font: Path) -> dict:
    r = g.r
    pdf = Pdf(footer=None)
    payer = c.odw
    wpis = r.random() < 0.6
    if wpis:
        amount = float(wpis_amount(c))
        recipient, rec_addr = "Urząd Zamówień Publicznych", "ul. Postępu 17a, 02-676 Warszawa"
        title = r.choice([
            f"Wpis od odwołania – postępowanie {c.ref_no}, Odwołujący: {payer['nazwa']}",
            f"wpis od odwolania {c.ref_no} {" ".join(c.title.split()[:5])}",
            f"WPIS OD ODWOŁANIA ZNAK SPRAWY {c.ref_no}",
        ])  # fmt: skip
    else:
        amount = 17.0 * len(c.lawyers)
        recipient = f"Urząd Miasta {payer['city']}"
        rec_addr = f"Wydział Finansowy, {payer['city']}"
        title = r.choice([
            f"Opłata skarbowa od pełnomocnictwa – {c.ref_no}",
            f"oplata skarbowa pelnomocnictwo KIO {c.ref_no} {payer['nazwa']}",
        ])  # fmt: skip
    src, dst = g.account(), g.account()
    op = c.odw_date - timedelta(days=r.randint(0, 2))
    gen_date = op + timedelta(days=r.randint(0, 5))
    trn = r.choice([
        f"{r.choice(['TRF', 'ELX', 'P'])}{r.randint(10**11, 10**12 - 1)}",
        f"{op:%Y%m%d}/{r.randint(100000, 999999)}",
        f"PB-{r.randint(1000, 9999)}-{r.randint(100000, 999999)}",
    ])  # fmt: skip
    acc_style = r.choice(["plain", "pl", "groups", "pl_groups"])
    layout = r.choice(["etykiety_w_linii", "etykieta_nad", "tabela"])
    bank = r.choice(BANKS)
    if layout == "etykiety_w_linii":
        pdf.lines(f"{bank}\nPOTWIERDZENIE WYKONANIA PRZELEWU\n")
        pdf.lines(
            f"Data wygenerowania: {gen_date.isoformat()}\n\n"
            f"Nadawca: {payer['nazwa']}, {payer['addr']}\n"
            f"Rachunek nadawcy: {account_fmt(src, acc_style)}\n"
            f"Odbiorca: {recipient}, {rec_addr}\n"
            f"Rachunek odbiorcy: {account_fmt(dst, acc_style)}\n"
            f"Kwota: {amount_fmt(amount)} PLN\n"
            f"Data operacji: {op.isoformat()}\n"
            f"Tytuł: {title}\n"
            f"Numer transakcji: {trn}\n"
            "Status: zrealizowany"
        )
    elif layout == "etykieta_nad":
        pdf.lines(f"Potwierdzenie transakcji\n{bank}\n")
        for label, val in [
            ("Zleceniodawca", f"{payer['nazwa']}\n{payer['addr']}"),
            ("Z rachunku", account_fmt(src, acc_style)),
            ("Beneficjent", f"{recipient}\n{rec_addr}"),
            ("Na rachunek", account_fmt(dst, acc_style)),
            ("Kwota przelewu", f"{amount_fmt(amount)} zł"),
            ("Data realizacji", pl_date(op, "dots").removesuffix(" r.")),
            ("Tytułem", title),
            ("Identyfikator transakcji", trn),
        ]:
            pdf.line(label)
            pdf.lines(val)
            pdf.gap()
        pdf.line(f"Wydrukowano: {gen_date.isoformat()} 10:{r.randint(10, 59)}")
    else:
        pdf.lines(f"{bank} – bankowość internetowa\nSZCZEGÓŁY PRZELEWU\n")
        pdf.lines(
            f"Typ operacji ........ przelew krajowy\n"
            f"Data księgowania .... {op.isoformat()}\n"
            f"Kwota ............... {amount_fmt(amount)} PLN\n"
            f"Płatnik ............. {payer['nazwa']}\n"
            f"Rachunek płatnika ... {account_fmt(src, acc_style)}\n"
            f"Odbiorca ............ {recipient}\n"
            f"Rachunek odbiorcy ... {account_fmt(dst, acc_style)}\n"
            f"Tytuł przelewu ...... {title}\n"
            f"Nr referencyjny ..... {trn}\n"
        )
        pdf.gap()
        pdf.para(
            f"Dokument wygenerowany elektronicznie w dniu {gen_date.isoformat()}, nie wymaga podpisu ani stempla."
        )
    pdf.save(out, font)
    return {
        "przelew_bankowy": {
            "data_operacji": op.isoformat(),
            "kwota": amount,
            "na_rachunek": dst,
            "numer_transakcji": trn,
            "tytul": title,
            "z_rachunku": src,
        }
    }


def write_odpowiedz(g: Gen, c: Case, out: Path, font: Path) -> None:
    """Odpowiedź Zamawiającego na odwołanie: negatyw z tymi samymi stronami i numerami."""
    r = g.r
    pdf = Pdf(footer=r.choice(["", f"Odpowiedź na odwołanie – {c.ref_no}"]))
    z = c.zams[0]
    rep = g.person()
    sygn = f"KIO {r.randint(1000, 3999)}/26" if r.random() < 0.6 else None
    d = c.odw_date + timedelta(days=r.randint(3, 9))
    town = z["town"] if r.random() < 0.3 else r.choice(CITIES)[0]
    pdf.line(f"{town}, {pl_date(d, r.choice(['long', 'dots']))}")
    pdf.gap()
    pdf.lines("Krajowa Izba Odwoławcza\nul. Postępu 17a\n02-676 Warszawa")
    pdf.gap()
    if sygn:
        pdf.line(f"Sygn. akt: {sygn}" if r.random() < 0.5 else f"Sprawa: {sygn}")
        pdf.gap()
    pdf.line("Zamawiający:")
    pdf.line(z["nazwa"])
    pdf.line(z["addr"])
    pdf.lines("\n".join(_ids(g, z, False, True)))
    pdf.para(f"reprezentowany przez: {r.choice(['r. pr.', 'adw.'])} {rep.name}")
    pdf.gap()
    pdf.line("Odwołujący:")
    pdf.line(c.odw["nazwa"])
    pdf.line(c.odw["addr"])
    pdf.lines("\n".join(_ids(g, c.odw, False, True)))
    pdf.para(f"reprezentowany przez: {c.lawyers[0].name}, {c.law_firm}")
    pdf.gap()
    pdf.para(f"dotyczy: postępowania o udzielenie zamówienia publicznego pn. „{c.title}”, znak sprawy {c.ref_no}"
             + (f", ogłoszenie nr {c.bzp}" if c.bzp else ""))  # fmt: skip
    pdf.gap()
    pdf.line(r.choice([
        "ODPOWIEDŹ NA ODWOŁANIE",
        "ODPOWIEDŹ ZAMAWIAJĄCEGO NA ODWOŁANIE",
        "Pismo procesowe Zamawiającego – odpowiedź na odwołanie",
        "STANOWISKO ZAMAWIAJĄCEGO W SPRAWIE ODWOŁANIA",
    ]))  # fmt: skip
    pdf.gap()
    filed = pl_date(c.odw_date, "long")
    partial = r.random() < 0.3
    pdf.para(
        f"Działając w imieniu Zamawiającego – {z['nazwa']}, na podstawie pełnomocnictwa w aktach sprawy, "
        f"w odpowiedzi na odwołanie wniesione w dniu {filed} przez {c.odw['nazwa']}, "
        + (
            "oświadczam, że Zamawiający uwzględnia zarzut nr 2 odwołania, a w pozostałym zakresie wnoszę o:"
            if partial
            else "wnoszę o:"
        )
    )
    for i, t in enumerate([
        "oddalenie odwołania w całości" if not partial else "oddalenie odwołania w pozostałym zakresie",
        "przeprowadzenie dowodów z dokumentacji postępowania, w tym protokołu postępowania",
        "zasądzenie od Odwołującego na rzecz Zamawiającego kosztów postępowania odwoławczego, w tym kosztów "
        "wynagrodzenia pełnomocnika, zgodnie z rachunkiem przedłożonym na rozprawie.",
    ], start=1):  # fmt: skip
        pdf.para(f"{i}) {t}")
    pdf.gap()
    pdf.line("UZASADNIENIE")
    _, item, head, _ = (s.format(winner=c.winner) for s in CZYNNOSCI[c.powod])
    pdf.para(
        f"Odwołujący zarzuca Zamawiającemu naruszenie przepisów ustawy Pzp w zakresie czynności polegającej na {item}. "
        f"W ocenie Zamawiającego zarzut {head} jest całkowicie bezzasadny i nie znajduje oparcia "
        "w dokumentacji postępowania."
    )
    pdf.gap()
    for p in [
        "Zamawiający dokonał czynności z zachowaniem zasady uczciwej konkurencji i równego traktowania "
        "wykonawców. Wszystkie oferty zostały zbadane według tych samych kryteriów, a ich ocena została "
        "szczegółowo udokumentowana w protokole postępowania.",
        "Odwołujący nie wykazał, aby naruszenie przepisów, którego miał dopuścić się Zamawiający, miało lub "
        "mogło mieć istotny wpływ na wynik postępowania, co stanowi przesłankę uwzględnienia odwołania "
        "zgodnie z art. 554 ust. 1 pkt 1 Pzp.",
        "Twierdzenia Odwołującego dotyczące wymagań opisu przedmiotu zamówienia stanowią w istocie "
        "spóźnioną polemikę z treścią SWZ, której Odwołujący nie zaskarżył w terminie.",
        "Mając na uwadze powyższe, wnoszę jak na wstępie. Zamawiający zastrzega sobie prawo do przedstawienia "
        "dalszej argumentacji i dowodów na posiedzeniu lub rozprawie przed Krajową Izbą Odwoławczą.",
    ]:
        pdf.para(p)
        pdf.gap()
    pdf.line("Załączniki:")
    pdf.lines(
        "1) pełnomocnictwo dla pełnomocnika Zamawiającego,\n2) dowód przekazania odpowiedzi Odwołującemu."
    )
    pdf.gap()
    pdf.line("....................................")
    pdf.line(f"{rep.name}, pełnomocnik Zamawiającego")
    pdf.save(out, font)


def find_font() -> Path:
    for f in FONTS:
        if f.exists():
            return f
    raise SystemExit(
        "Brak czcionki TTF z polskimi znakami (Liberation Sans, Arial albo DejaVu Sans)."
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("data/synthetic"))
    ap.add_argument("--cases", type=int, default=20)
    ap.add_argument("--first", type=int, default=101, help="numer pierwszej sprawy (przyklad_NNN)")
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args(argv)
    font, g = find_font(), Gen(args.seed)
    if args.out.exists():
        shutil.rmtree(args.out)
    for n in range(args.first, args.first + args.cases):
        c = make_case(g, n)
        d = args.out / f"przyklad_{n}"
        d.mkdir(parents=True)
        refs = {
            "odwolanie.json": write_odwolanie(g, c, d / "odwolanie.pdf", font),
            "pelnomocnictwo.json": write_pelnomocnictwo(g, c, d / "pelnomocnictwo.pdf", font),
            "przelew.json": write_przelew(g, c, d / "potwierdzenie_przelewu.pdf", font),
        }
        write_odpowiedz(g, c, d / "odpowiedz_na_odwolanie.pdf", font)
        for name, ref in refs.items():
            (d / name).write_text(json.dumps(ref, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(
        f"{args.cases} spraw w {args.out} (4 PDF-y na sprawę, w tym odpowiedź na odwołanie jako negatyw)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
