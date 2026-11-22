"""Syntetyczne sprawy z pułapkami odtwarzającymi błędy z pomiarów 2026-11-21/22.

    python -m eval.make_synthetic_hard [--out data/synthetic_hard] [--cases 30] [--seed 7]
    python -m eval.run --split all --data-root data/synthetic_hard

Każda sprawa ``przyklad_NNN`` (od 201) ma odwołanie, potwierdzenie przelewu i (poza sprawami, w których
Odwołujący działa przez własny organ) pełnomocnictwo, wszystkie z referencjami w układzie ``dane/``.
Plik ``traps.json`` w katalogu sprawy mówi, które pułapki zawiera, a ``traps_summary.json`` w katalogu
głównym zbiera to dla całego zbioru (do policzenia skuteczności osobno dla każdej pułapki).

Pułapki (źródło w nawiasie):
- odwołanie: ``zam_spolka_first`` (dane/39), ``two_zam`` (dane/51), ``organ_rep``, ``czyn_date``,
  ``bzp_suffix``, ``bzp_late``, ``letterhead``, ``two_lawyers``, ``short_name`` (e-Zamówienia);
  do tego rodzaj czynności ``czyn:<id>`` z jednoznacznym pierwszym zarzutem;
- pełnomocnictwo: ``jdg_ja`` (dane/44), ``consortium_signers`` (dane/49), ``esign``, ``genitive``,
  ``uppercase``, ``krs_pod_nr`` (e-Zamówienia);
- przelew: ``wrapped_title``, ``title_then_field`` (e-Zamówienia).

Konwencje referencji jak w README (3.4, Q10): numer BZP jak w dokumencie (z ``/01``, jeśli jest),
``czynnosc_powod_id`` według pierwszej pozycji po „odwołanie wobec …”, pełnomocnik to
pierwsza wymieniona osoba z jej własnym e-mailem, ``przez-pelnomocnika`` = 0 przy działaniu przez organ,
``podpisujacy`` puste, gdy podpis jest tylko elektroniczny, nazwy w mianowniku.
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import yaml

from eval.make_synthetic import (
    CITIES,
    DICT,
    FILLER,
    STEMS,
    STREETS,
    TOWNS,
    Gen,
    Pdf,
    find_font,
    nip_fmt,
    pl_date,
)

TRAPS_ODW = [
    "zam_spolka_first", "two_zam", "organ_rep", "czyn_date", "bzp_suffix",
    "bzp_late", "letterhead", "two_lawyers", "short_name",
]  # fmt: skip
TRAPS_PEL = ["jdg_ja", "consortium_signers", "esign", "genitive", "uppercase", "krs_pod_nr"]
TRAPS_PRZ = ["wrapped_title", "title_then_field"]
CZYN = [11, 12, 4, 5, 9, 1, 2, 3]  # rodzaje czynności, kolejno po sprawach

LEGAL = {  # forma prawna: (mianownik, dopełniacz, skrót)
    "sa": ("spółka akcyjna", "spółki akcyjnej", "S.A."),
    "zoo": (
        "spółka z ograniczoną odpowiedzialnością",
        "spółki z ograniczoną odpowiedzialnością",
        "sp. z o.o.",
    ),
}
TRADE_WORDS = [
    "Systemy",
    "Serwis",
    "Logistyka",
    "Budownictwo",
    "Medical",
    "Energia",
    "Ekologia",
    "Technologie",
]
COMMERCIAL_ZAM = [
    "Systemy",
    "Usługi Komunalne",
    "Wodociągi",
    "Energetyka Cieplna",
    "Porty Lotnicze",
]
TITLES = [
    "Odbiór i zagospodarowanie odpadów komunalnych z terenu Gminy {town} w roku 2027",
    "Świadczenie usług ratownictwa wodnego na pływalni krytej w {town_loc}",
    "Dostawa materiałów eksploatacyjnych do drukarek i urządzeń wielofunkcyjnych z podziałem na części",
    "Świadczenie usług medycznych dla pracowników Zamawiającego i członków ich rodzin",
    "Usługi restauracyjne na rzecz uczniów Szkoły Podstawowej nr {k} w {town_loc} w latach 2027–2028",
    "Dostawa wraz z montażem wyposażenia sal sensorycznych w placówkach Zamawiającego",
    "Wykonanie instalacji centralnego ogrzewania w budynku zabytkowym przy ul. Rynek {k}",
    "Zakup karnetów sportowo-rekreacyjnych dla pracowników Zamawiającego",
]
# id: (zdanie wstępu „wnoszę odwołanie wobec …”, zarzut nr 1)
CZYN_TEXT = {
    # pierwsza pozycja po „wobec” rozstrzyga (README Q10), więc OPZ stoi na początku, nie „treść SWZ”
    11: ("opisu przedmiotu zamówienia stanowiącego Załącznik nr 1 do SWZ",
         "art. 99 ust. 1 i 4 Pzp w zw. z art. 16 pkt 1 Pzp – poprzez opisanie przedmiotu zamówienia w sposób "
         "niejednoznaczny i utrudniający uczciwą konkurencję (pkt 3.2–3.7 OPZ)"),
    12: ("projektowanych postanowień umowy stanowiących Załącznik nr 4 do SWZ",
         "art. 433 pkt 2 i 3 Pzp w zw. z art. 16 pkt 3 Pzp – poprzez ukształtowanie w § 12 projektowanych "
         "postanowień umowy kar umownych w rażąco wygórowanej wysokości"),
    4: ("treści Specyfikacji Warunków Zamówienia w zakresie warunków udziału w postępowaniu",
        "art. 112 ust. 1 Pzp w zw. z art. 16 pkt 3 Pzp – poprzez określenie w Rozdziale VIII SWZ warunku "
        "doświadczenia w sposób nieproporcjonalny do przedmiotu zamówienia"),
    5: ("zmian treści Specyfikacji Warunków Zamówienia dokonanych przez Zamawiającego",
        "art. 137 ust. 1 w zw. z art. 16 pkt 1 Pzp – poprzez dokonanie modyfikacji SWZ zaostrzającej wymagania "
        "wobec personelu wykonawcy bez uzasadnienia"),
    9: ("czynności Zamawiającego polegającej na unieważnieniu postępowania",
        "art. 255 pkt 6 Pzp w zw. z art. 16 pkt 1 Pzp – poprzez unieważnienie postępowania, mimo że wada "
        "postępowania nie jest wadą niemożliwą do usunięcia"),
    1: ("czynności Zamawiającego polegającej na odrzuceniu oferty Odwołującego",
        "art. 226 ust. 1 pkt 5 Pzp – poprzez bezpodstawne odrzucenie oferty Odwołującego jako niezgodnej "
        "z warunkami zamówienia"),
    2: ("czynności wyboru oferty najkorzystniejszej",
        "art. 239 ust. 1 Pzp w zw. z art. 16 pkt 1 Pzp – poprzez wybór oferty, która nie jest ofertą "
        "najkorzystniejszą wskutek błędnej oceny ofert w kryterium jakościowym"),
    3: ("czynności Zamawiającego polegającej na wykluczeniu Odwołującego z postępowania",
        "art. 109 ust. 1 pkt 5 Pzp – poprzez bezpodstawne wykluczenie Odwołującego z postępowania"),
}  # fmt: skip
OTHER_ZARZUTY = [
    "art. 16 pkt 1–3 Pzp – poprzez naruszenie zasad uczciwej konkurencji, równego traktowania wykonawców, "
    "przejrzystości i proporcjonalności",
    "art. 99 ust. 1 Pzp w zw. z art. 431 Pzp – poprzez nieuwzględnienie okoliczności mogących mieć wpływ na "
    "sporządzenie oferty",
    "art. 18 ust. 1–3 Pzp – poprzez zaniechanie udostępnienia dokumentów postępowania",
]
EXTRA_FILLER = [
    "Odwołujący podnosi, że zaskarżona czynność pozbawia go realnej możliwości uzyskania zamówienia, a "
    "uwzględnienie odwołania pozwoli na przywrócenie konkurencyjnych warunków postępowania.",
    "Zamawiający nie przedstawił w dokumentacji postępowania żadnych analiz ani uzasadnienia, które "
    "pozwalałyby uznać przyjęte rozwiązanie za niezbędne do zaspokojenia jego rzeczywistych potrzeb.",
    "Ugruntowane orzecznictwo Krajowej Izby Odwoławczej wskazuje, że zamawiający nie może kształtować "
    "wymagań w sposób, który bez obiektywnego uzasadnienia eliminuje część wykonawców z rynku.",
    "Na wypadek nieuwzględnienia powyższych argumentów Odwołujący wnosi o dopuszczenie dowodów wskazanych "
    "w uzasadnieniu, na okoliczności w nim opisane.",
]


def assign(i: int, pel_slot: int) -> tuple[set[str], str | None, str, int]:
    """Pułapki dla sprawy nr i: odwołanie, pełnomocnictwo, przelew, rodzaj czynności.

    Dwie pułapki odwołania z przesuniętych cykli (każda ~2/9 spraw); pełnomocnictwo kolejno po sprawach, które
    je mają (``pel_slot``), żeby pułapki pełnomocnictw rozkładały się równo mimo spraw z ``organ_rep``.
    """
    odw = {TRAPS_ODW[i % len(TRAPS_ODW)], TRAPS_ODW[(i + 4) % len(TRAPS_ODW)]}
    if "organ_rep" in odw:
        odw.discard("two_lawyers")
    pel = None if "organ_rep" in odw else TRAPS_PEL[pel_slot % len(TRAPS_PEL)]
    if pel == "consortium_signers":
        odw.discard("short_name")
    return odw, pel, TRAPS_PRZ[i % len(TRAPS_PRZ)], CZYN[i % len(CZYN)]


def company(g: Gen, form: str | None = None) -> dict:
    form = form or g.r.choice(["sa", "zoo"])
    stem = f"{g.r.choice(STEMS)} {g.r.choice(TRADE_WORDS)}"
    full, gen_, short = LEGAL[form]
    addr, city = g.address()
    return {"kind": "spolka", "stem": stem, "full": f"{stem} {full}", "genitive": f"{stem} {gen_}",
            "short": f"{stem} {short}", "addr": addr, "city": city[0], "city_loc": city[2],
            "krs": g.krs(), "nip": g.nip(), "regon": g.regon()}  # fmt: skip


def sole_trader(g: Gen) -> dict:
    p = g.person()
    firm = f"{g.r.choice(STEMS).upper()}-{g.r.choice(['SERWIS', 'TECH', 'BUD', 'MED'])} {p.name}"
    addr, city = g.address()
    return {"kind": "jdg", "owner": p, "full": firm, "short": firm, "genitive": firm, "addr": addr,
            "city": city[0], "city_loc": city[2], "krs": None, "nip": g.nip(), "regon": g.regon()}  # fmt: skip


def zamawiajacy(g: Gen, town, commercial: bool = False) -> dict:
    if commercial:
        name, krs = f"{g.r.choice(STEMS)} {g.r.choice(COMMERCIAL_ZAM)} sp. z o.o.", g.krs()
    else:
        name, krs = g.r.choice([
            (f"Gmina {town[0]}", None), (f"Szpital Powiatowy w {town[1]}", None),
            (f"Ośrodek Sportu i Rekreacji w {town[1]}", None), (f"Zespół Szkół nr 2 w {town[1]}", None),
            (f"Zakład Gospodarki Komunalnej w {town[1]} sp. z o.o.", g.krs()),
        ])  # fmt: skip
    street = f"ul. {g.r.choice(STREETS)} {g.r.randint(1, 60)}"
    return {"nazwa": name, "addr": f"{street}, {g.r.randint(10, 99)}-{g.r.randint(100, 999)} {town[0]}",
            "krs": krs, "nip": g.nip(), "regon": g.regon(), "mail": f"przetargi@{g.r.choice(STEMS).lower()}.example"}  # fmt: skip


def make_case(g: Gen, i: int, n: int, pel_slot: int) -> dict:
    r = g.r
    odw_traps, pel_trap, prz_trap, czyn = assign(i, pel_slot)
    if pel_trap == "jdg_ja":
        odw = sole_trader(g)
    elif pel_trap == "genitive":
        odw = company(g)
    else:
        odw = company(g)
    partner = company(g) if pel_trap == "consortium_signers" else None
    town = r.choice(TOWNS)
    zams = [zamawiajacy(g, town, commercial="zam_spolka_first" in odw_traps)]
    lider = 0
    if "two_zam" in odw_traps:
        zams.append(zamawiajacy(g, r.choice([t for t in TOWNS if t != town])))
        lider = r.choice([0, 1])  # lider bywa wymieniony jako drugi
    lawyers = (
        []
        if "organ_rep" in odw_traps
        else [g.person() for _ in range(2 if "two_lawyers" in odw_traps else r.choice([1, 2]))]
    )
    law_city = r.choice(CITIES)
    l1 = lawyers[0].last if lawyers else "Nowak"
    law_firm = r.choice([
        f"Kancelaria Radcy Prawnego {lawyers[0].name}" if lawyers else "",
        f"{l1} i Wspólnicy Kancelaria Adwokacka sp.k.",
        f"Kancelaria Prawna {l1} & Partnerzy",
    ])  # fmt: skip
    dom = r.choice(["kancelaria", "lex", "legal", "adwokaci"])
    tr = str.maketrans("ąćęłńóśźż", "acelnoszz")
    mails = [f"{p.first[0].lower()}.{p.last.lower()}@{dom}.example".translate(tr) for p in lawyers]
    organ = None
    if "organ_rep" in odw_traps:
        organ = (
            g.person(),
            r.choice(
                ["Prezes Zarządu", "Członek Zarządu", "Prokurent samoistny", "Wiceprezes Zarządu"]
            ),
        )
    ogl = date(2026, 1, 1) + timedelta(days=r.randint(15, 280))
    czyn_date = ogl if czyn in (11, 12, 4) else ogl + timedelta(days=r.randint(8, 40))
    header = czyn_date + timedelta(days=r.randint(4, 9))
    t = r.choice(TITLES).format(town=town[0], town_loc=town[1], k=r.randint(2, 40))
    ref_no = r.choice([f"ZP.271.{r.randint(1, 90)}.2026", f"DZP.382.PN.{r.randint(1, 40)}.2026",
                       f"{r.randint(100, 400)}/2026", f"GOS.50.{r.randint(1, 30)}.2026", f"AD/ZP/{r.randint(10, 99)}/26"])  # fmt: skip
    bzp = f"2026/BZP {r.randint(999000, 999999):08d}"
    return {
        "n": n, "odw_traps": odw_traps, "pel_trap": pel_trap, "prz_trap": prz_trap, "czyn": czyn,
        "odw": odw, "partner": partner, "zams": zams, "lider": lider, "lawyers": lawyers, "mails": mails,
        "law_firm": law_firm, "law_city": law_city, "law_ids": (g.krs(), g.nip(), g.regon()), "organ": organ,
        "ogl": ogl, "czyn_date": czyn_date, "header": header, "title": t, "ref_no": ref_no, "bzp": bzp,
        "bzp_change": f"2026/BZP {r.randint(999000, 999999):08d}/01", "winner": f"{r.choice(STEMS)} Serwis sp. z o.o.",
    }  # fmt: skip


# ---------------------------------------------------------------- odwołanie


def write_odwolanie(g: Gen, c: dict, out: Path, font: Path) -> dict:
    r, T = g.r, c["odw_traps"]
    o, lawyers = c["odw"], c["lawyers"]
    name_block = o["short"] if "short_name" in T else o["full"]
    pdf = Pdf(footer=r.choice(["", f"Odwołanie – postępowanie {c['ref_no']}"]))
    if "letterhead" in T or "short_name" in T:
        if lawyers and "short_name" not in T:  # papier firmowy kancelarii z jej własnymi numerami
            krs, nip, regon = c["law_ids"]
            pdf.line(f"{c['law_firm']} | {g.address(c['law_city'])[0]}")
            pdf.line(
                f"KRS: {krs} REGON: {regon} NIP: {nip_fmt(nip, True)} | www.{r.choice(STEMS).lower()}.example"
            )
        else:  # papier firmowy Odwołującego: pełna nazwa i KRS bez zer wiodących
            pdf.line(o["full"])
            krs_short = (o["krs"] or "").lstrip("0") or "—"
            pdf.line(
                f"Sąd Rejonowy dla m.st. Warszawy, KRS {krs_short}, NIP {nip_fmt(o['nip'], True)}, kapitał zakładowy 5 000 000 zł"
            )
        pdf.gap()
    city = c["law_city"][0] if lawyers else o["city"]
    pdf.line(
        f"{city}, {r.choice(['dnia ', ''])}{pl_date(c['header'], r.choice(['long', 'dots', 'roku']))}"
    )
    pdf.gap()
    pdf.lines("Prezes Krajowej Izby Odwoławczej\nul. Postępu 17a, 02-676 Warszawa")
    pdf.gap()

    def ids(e, dashed=False):
        parts = ([f"KRS: {e['krs']}"] if e.get("krs") else []) + [
            f"NIP: {nip_fmt(e['nip'], dashed)}",
            f"REGON: {e['regon']}",
        ]
        return ", ".join(parts)

    def block_odw():
        if c["partner"]:
            pdf.line("Odwołujący: wykonawcy wspólnie ubiegający się o udzielenie zamówienia")
            pdf.line(f"1) Lider: {o['full']}, {o['addr']}")
            pdf.line(ids(o))
            pdf.line(f"2) Partner: {c['partner']['full']}, {c['partner']['addr']}")
            pdf.line(ids(c["partner"]))
        else:
            pdf.line("Odwołujący:")
            if o["kind"] == "jdg":
                w = o["owner"]
                pdf.line(
                    f"{w.name}, prowadząc{'a' if w.female else 'y'} działalność gospodarczą pod firmą {o['full']}"
                )
            else:
                pdf.line(name_block)
            pdf.line(o["addr"])
            pdf.line(ids(o, dashed=r.random() < 0.4))
        if c["organ"]:
            p, role = c["organ"]
            pdf.para(r.choice([f"reprezentowany przez {role} – {p.acc}",
                               f"Spółkę reprezentuje {p.name} – {role}, uprawniony do samodzielnej reprezentacji.",
                               f"w imieniu którego działa {role} {p.name} (zgodnie z odpisem z KRS)"]))  # fmt: skip
            pdf.line(f"e-mail: biuro@{o['stem'].split()[0].lower()}.example")
        elif "two_lawyers" in T:
            pdf.line("reprezentowany przez:")
            for p, m in zip(lawyers, c["mails"], strict=True):
                pdf.line(f"{r.choice(['adw.', 'r. pr.'])} {p.acc}")
                pdf.line(f"e-mail: {m}")
            pdf.para(f"adres do korespondencji: {c['law_firm']}, {g.address(c['law_city'])[0]}")
        else:
            titles = [r.choice(["adw.", "r. pr."]) for _ in lawyers]
            pdf.para(
                "reprezentowany przez: "
                + ", ".join(f"{t} {p.name}" for t, p in zip(titles, lawyers, strict=True))
            )
            pdf.para(f"adres do korespondencji: {c['law_firm']}, {g.address(c['law_city'])[0]}")
            pdf.line(f"e-mail: {c['mails'][0]}")

    def block_zam():
        zams = c["zams"]
        if len(zams) == 1:
            z = zams[0]
            pdf.line("Zamawiający:")
            pdf.line(z["nazwa"])
            pdf.line(z["addr"])
            pdf.line(ids(z))
            pdf.line(f"e-mail: {z['mail']}")
            return
        pdf.line("Zamawiający (wspólne przeprowadzenie postępowania na podstawie art. 38 Pzp):")
        for k, z in enumerate(zams, start=1):
            label = (r.choice(["Zamawiający – Lider, prowadzący postępowanie", "Zamawiający upoważniony do przeprowadzenia postępowania (Lider)"])
                     if k - 1 == c["lider"] else r.choice(["Zamawiający – Partner", "Zamawiający – uczestnik wspólnego zamówienia"]))  # fmt: skip
            pdf.line(f"{k}) {label}:")
            pdf.line(z["nazwa"])
            pdf.line(z["addr"])
            pdf.line(ids(z))

    order = (
        [block_zam, block_odw]
        if ("zam_spolka_first" in T or r.random() < 0.4)
        else [block_odw, block_zam]
    )
    for b in order:
        b()
        pdf.gap()

    bzp_txt = f"{c['bzp']}/01" if "bzp_suffix" in T else c["bzp"]
    dot = f"Dotyczy: postępowania o udzielenie zamówienia publicznego pn. „{c['title']}”, znak sprawy: {c['ref_no']}"
    if "bzp_late" not in T:
        dot += f", ogłoszenie o zamówieniu nr {bzp_txt} z dnia {pl_date(c['ogl'], 'dots')}"
    pdf.para(dot)
    if "bzp_suffix" in T and c["czyn"] == 5:
        pdf.line(
            f"Ogłoszenie o zmianie ogłoszenia: {c['bzp_change']} z {pl_date(c['czyn_date'], 'long')}"
        )
    if "czyn_date" in T:
        pdf.line(f"Data wniesienia odwołania: {pl_date(c['header'], 'dots')}")
        pdf.line(f"Data przekazania kopii odwołania Zamawiającemu: {pl_date(c['header'], 'dots')}")
    pdf.gap()
    pdf.line("ODWOŁANIE")
    pdf.gap()
    intro, zarzut1 = CZYN_TEXT[c["czyn"]]
    who = f"Konsorcjum: {o['full']} oraz {c['partner']['full']}" if c["partner"] else name_block
    d = pl_date(c["czyn_date"], r.choice(["long", "roku"]))
    when = {
        11: f"Ogłoszenie o zamówieniu zostało opublikowane w Biuletynie Zamówień Publicznych w dniu {d}, tego samego dnia Zamawiający udostępnił SWZ wraz z załącznikami.",
        12: f"SWZ wraz z projektowanymi postanowieniami umowy została udostępniona na stronie internetowej prowadzonego postępowania w dniu {d}.",
        4: f"Ogłoszenie o zamówieniu opublikowano w dniu {d}, a SWZ zamieszczono na stronie internetowej postępowania tego samego dnia.",
        5: f"Ogłoszenie o zamówieniu opublikowano w dniu {pl_date(c['ogl'], 'long')}. Zmiany SWZ, których dotyczy odwołanie, Zamawiający opublikował w dniu {d}.",
        9: f"Pismem z dnia {d} Zamawiający poinformował wykonawców o unieważnieniu postępowania; otwarcie ofert nastąpiło w dniu {pl_date(c['ogl'] + timedelta(days=5), 'long')}.",
        1: f"O odrzuceniu oferty Odwołującego Zamawiający poinformował w dniu {d}.",
        2: f"Informację o wyborze oferty najkorzystniejszej – oferty wykonawcy {c['winner']} – Zamawiający przekazał wykonawcom w dniu {d}.",
        3: f"Pismem z dnia {d} Zamawiający zawiadomił o wykluczeniu Odwołującego z postępowania.",
    }[c["czyn"]]  # fmt: skip
    if "czyn_date" in T:  # zdanie o czynności później, po terminach; bez „Zamawiający w dniu …”
        pdf.para(f"Działając w imieniu {who} (dalej: „Odwołujący”), na podstawie art. 505 ust. 1 i art. 513 pkt 1 "
                 f"ustawy Prawo zamówień publicznych (dalej: „Pzp”), wnoszę odwołanie wobec {intro}.")  # fmt: skip
        pdf.gap()
        pdf.para(f"Termin na wniesienie odwołania został zachowany: odwołanie wnoszone jest w dniu "
                 f"{pl_date(c['header'], 'long')}, a jego kopia została przekazana Zamawiającemu tego samego dnia. {when}")  # fmt: skip
    else:
        pdf.para(f"Działając w imieniu {who} (dalej: „Odwołujący”), na podstawie art. 505 ust. 1 i art. 513 pkt 1 "
                 f"ustawy Prawo zamówień publicznych (dalej: „Pzp”), wnoszę odwołanie wobec {intro}. {when}")  # fmt: skip
    pdf.gap()
    pdf.line("Odwołujący zarzuca Zamawiającemu naruszenie:")
    for k, z in enumerate([zarzut1, *r.sample(OTHER_ZARZUTY, 2)], start=1):
        pdf.para(f"{k}. {z};")
    pdf.gap()
    pdf.line("W związku z powyższym wnoszę o:")
    pdf.para("1. uwzględnienie odwołania w całości; 2. nakazanie Zamawiającemu dokonania zmian dokumentacji albo "
             "unieważnienia zaskarżonej czynności; 3. zasądzenie kosztów postępowania odwoławczego.")  # fmt: skip
    pdf.gap()
    pdf.line("UZASADNIENIE")
    pool = FILLER + EXTRA_FILLER
    k = 0
    while ("bzp_late" in T and len(pdf.pages) < 4) or k < 5:
        pdf.para(pool[k % len(pool)])
        pdf.gap()
        k += 1
    pdf.line("WARUNKI FORMALNE")
    if "bzp_late" in T:
        pdf.para(
            f"1. Ogłoszenie o zamówieniu zostało opublikowane w Biuletynie Zamówień Publicznych pod numerem {bzp_txt}."
        )
    pdf.para("2. Wpis od odwołania został uiszczony na rachunek Urzędu Zamówień Publicznych.")
    pdf.para(
        "3. Kopia odwołania została przekazana Zamawiającemu przed upływem terminu na wniesienie odwołania."
    )
    pdf.gap()
    pdf.line("....................................")
    if c["organ"]:
        pdf.line(f"{c['organ'][0].name} – {c['organ'][1]}")
    else:
        pdf.line(lawyers[0].name)
    if "letterhead" in T and lawyers:  # stopka papieru firmowego na końcu
        pdf.line(f"{c['law_firm']} | NIP {nip_fmt(c['law_ids'][1], True)}")
    pdf.save(out, font)

    labels = {e["key"]: e["value"] for e in yaml.safe_load(DICT.read_text("utf-8"))["entries"]}
    pel = ({"imie_nazwisko": lawyers[0].name, "nazwa": c["law_firm"], "mail": c["mails"][0]} if lawyers
           else {"imie_nazwisko": None, "nazwa": None, "mail": None})  # fmt: skip
    two = len(c["zams"]) > 1
    return {
        "OdwolanieKIO": {"data": c["header"].isoformat(), "czynnosc_dzien": c["czyn_date"].isoformat(),
                         "czynnosc_powod_id": c["czyn"], "czynnosc_opis": labels[c["czyn"]], "miejscowosc": city},
        "Odwolujacy": [{"krs": o["krs"], "nazwa": o["full"] if c["partner"] else name_block, "nip": o["nip"],
                        "regon": o["regon"], "przez-pelnomocnika": 1 if lawyers else 0, "pelnomocnik": pel}],
        "Zamawiajacy": [{"krs": z["krs"], "nazwa": z["nazwa"], "nip": z["nip"], "regon": z["regon"],
                         "prowadzacy_postepowanie": (1 if k == c["lider"] else 0) if two else None}
                        for k, z in enumerate(c["zams"])],
        # numer jak w dokumencie, z sufiksem „/01”, jeśli dokument go podaje (konwencja zespołu, README 3.4)
        "ZamowieniePubliczne": {"numer_bzp": bzp_txt.replace(" ", ""), "numer_postepowania": c["ref_no"],
                                "numer_ted": None, "tytul": c["title"]},
    }  # fmt: skip


# ---------------------------------------------------------------- pełnomocnictwo


def write_pelnomocnictwo(g: Gen, c: dict, out: Path, font: Path) -> dict:
    r, trap = g.r, c["pel_trap"]
    o, lawyers = c["odw"], c["lawyers"]
    mocodawcy = [o] + ([c["partner"]] if c["partner"] else [])
    roles = ["Prezes Zarządu", "Wiceprezes Zarządu", "Członek Zarządu", "Prokurent"]
    signers = {}
    for k, m in enumerate(mocodawcy):
        if m["kind"] == "jdg":
            signers[k] = [m["owner"]]
        else:
            signers[k] = [
                g.person()
                for _ in range(
                    r.choice([2, 3])
                    if (trap == "consortium_signers" and k == 1)
                    else r.choice([1, 2])
                )
            ]
    pdf = Pdf(footer=None)
    pdf.line(
        f"{o['city']}, dnia {pl_date(c['header'] - timedelta(days=r.randint(1, 4)), r.choice(['long', 'dots']))}"
    )
    pdf.gap()
    pdf.line(r.choice(["PEŁNOMOCNICTWO", "Pełnomocnictwo"]))
    pdf.gap()
    scope = (f"do reprezentowania Mocodawcy w postępowaniu o udzielenie zamówienia publicznego pn. „{c['title']}”, "
             f"znak postępowania: {c['ref_no']}, prowadzonym przez {c['zams'][c['lider']]['nazwa']}, w szczególności do "
             "wniesienia odwołania do Prezesa Krajowej Izby Odwoławczej, udziału w posiedzeniach i rozprawach oraz "
             "składania pism procesowych.")  # fmt: skip
    krs_in_text = trap == "krs_pod_nr" or r.random() < 0.5
    nip_in_text = trap not in ("esign", "genitive") and r.random() < 0.7

    def ids(m):
        s = []
        if m.get("krs") and krs_in_text:
            s.append(
                f"wpisanej do rejestru przedsiębiorców Krajowego Rejestru Sądowego pod nr {m['krs']}"
                if trap == "krs_pod_nr"
                else f"KRS {m['krs']}"
            )
        if nip_in_text:
            s.append(f"NIP {m['nip']}")
        return (", " + ", ".join(s)) if s else ""

    if trap == "jdg_ja":
        w = o["owner"]
        pdf.para(f"Ja, niżej podpisan{'a' if w.female else 'y'} {w.name}, prowadząc{'a' if w.female else 'y'} działalność "
                 f"gospodarczą pod firmą {o['full']}, {o['addr']}, NIP {o['nip']}, REGON {o['regon']}, wpisan{'a' if w.female else 'y'} "
                 "do Centralnej Ewidencji i Informacji o Działalności Gospodarczej (dalej: „Mocodawca”), niniejszym udzielam "
                 "pełnomocnictwa: " + ", ".join(f"adw. {p.name}" for p in lawyers) + " " + scope)  # fmt: skip
        nip_in_text = True
    elif trap == "consortium_signers":
        pdf.para("Wykonawcy wspólnie ubiegający się o udzielenie zamówienia (Konsorcjum): "
                 + "; ".join(f"{k}) {m['full']}, {m['addr']}, KRS {m['krs']}, NIP {m['nip']}" for k, m in enumerate(mocodawcy, 1))
                 + " (dalej łącznie: „Mocodawca”), reprezentowani przez osoby podpisane poniżej, udzielają pełnomocnictwa: "
                 + ", ".join(f"r. pr. {p.name}" for p in lawyers) + " " + scope)  # fmt: skip
        krs_in_text = nip_in_text = True
    elif trap == "genitive":
        pdf.para(f"Działając w imieniu {o['genitive']} z siedzibą w {o['city_loc']}{ids(o)}, niniejszym ustanawiam "
                 + ("pełnomocnikami " if len(lawyers) > 1 else "pełnomocnikiem ")
                 + ", ".join(f"radcę prawnego {p.acc}" for p in lawyers) + ", " + scope)  # fmt: skip
    elif trap == "uppercase":
        pdf.para(f"Działając w imieniu {o['full']} z siedzibą w {o['city_loc']}{ids(o)} (dalej jako: „Wykonawca”), "
                 "niniejszym udzielam niżej wymienionym osobom:")  # fmt: skip
        pdf.gap()
        for p in lawyers:
            pdf.line(p.name.upper())
            pdf.line(
                f"radca prawny wpisany na listę radców prawnych pod numerem WA-{r.randint(1000, 19999)}"
            )
            pdf.gap()
        pdf.para("pełnomocnictwa " + scope)
    else:  # esign, krs_pod_nr
        pdf.para(
            f"Działając w imieniu {o['full']} z siedzibą w {o['city_loc']}{ids(o)}, zwanej dalej „Spółką”, ustanawiam niniejszym:"
        )
        for p in lawyers:
            pdf.line(f"adwokata {p.acc}" if not p.female else f"adw. {p.acc}")
        pdf.line("(każdego z osobna)")
        pdf.para(("pełnomocnikami " if len(lawyers) > 1 else "pełnomocnikiem ") + scope)
    pdf.gap()
    if trap == "esign":
        pdf.line(
            "Dokument podpisany kwalifikowanym podpisem elektronicznym przez osoby uprawnione do reprezentacji Spółki."
        )
        pdf.line("……………………………………          ……………………………………")
        signers = {k: [] for k in signers}
    else:
        for k, m in enumerate(mocodawcy):
            if len(mocodawcy) > 1:
                pdf.line(f"W imieniu {m['full']}:")
            elif m["kind"] != "jdg":
                pdf.line("Za Mocodawcę:")
            for p in signers[k]:
                pdf.line("............................................")
                pdf.line(p.name)
                pdf.line("właściciel" if m["kind"] == "jdg" else r.choice(roles))
        if trap in ("consortium_signers", "jdg_ja") or r.random() < 0.5:
            pdf.line("Pełnomocnictwo przyjmuję:")
            for p in lawyers:
                pdf.line("............................................")
                pdf.line(f"r. pr. {p.name}")
    pdf.save(out, font)
    return {
        "mocodawca": [{
            "data": {"imie_nazwisko": m["owner"].name if m["kind"] == "jdg" else None,
                     "krs": m["krs"] if (m["krs"] and krs_in_text) else None, "nazwa": m["full"],
                     "nip": m["nip"] if nip_in_text else None,
                     "typ": "osoba_fizyczna" if m["kind"] == "jdg" else "osoba_prawna"},
            "podpisujacy": [{"imie_nazwisko": p.name} for p in signers[k]],
        } for k, m in enumerate(mocodawcy)],
        "pelnomocnicy": [{"imie_nazwisko": p.name, "pesel": None} for p in lawyers],
    }  # fmt: skip


# ---------------------------------------------------------------- przelew


def write_przelew(g: Gen, c: dict, out: Path, font: Path) -> dict:
    r, trap, o = g.r, c["prz_trap"], c["odw"]
    wpis = r.random() < 0.6 or not c["lawyers"]
    src, dst = g.account(), g.account()
    op = c["header"] - timedelta(days=r.randint(0, 1))
    pdf = Pdf(footer=None)
    payer = o["full"].upper() if trap == "title_then_field" else o["full"]
    if wpis:
        amount, recipient = 7500.0, "Urząd Zamówień Publicznych"
        title = f"wpis od odwołania {o['short']} w postęp. {c['zams'][c['lider']]['nazwa']}, {c['ref_no']}"
    else:
        amount, recipient = 17.0 * len(c["lawyers"]), "URZĄD MIASTA STOŁECZNEGO WARSZAWY"
        title = f"OPŁ SKARB OD PEŁN UDZIEL {c['lawyers'][0].last.upper()} PRZEZ {o['short'].upper()} WS. ODW. {c['ref_no']}"
    if trap == "wrapped_title":
        title = title.upper()
        chunks = [title[i : i + 35] for i in range(0, len(title), 35)]
        title_ref = "".join(chunks)
        grouped = lambda a: " ".join([a[:2]] + [a[i : i + 4] for i in range(2, 26, 4)])  # noqa: E731
        pdf.lines(
            "Powszechny Bank Fikcyjny SA\nwww.bank.example • tel 800 000 000*\n* informacje dostępne po zalogowaniu"
        )
        pdf.line(f"właściciel: {o['full'].upper()}")
        pdf.line(
            f"data wydruku: {(op + timedelta(days=r.randint(0, 3))).isoformat()} g.12:{r.randint(10, 59)}"
        )
        pdf.line("Przelew z rachunku Szczegóły transakcji zleconej do realizacji")
        pdf.line(f"Numer rachunku {grouped(src)}")
        pdf.line(f"Data waluty {op.isoformat()}")
        pdf.line(f"Data operacji {op.isoformat()}")
        pdf.line("Opis Rachunek odbiorcy :")
        pdf.line(" ")
        pdf.line(grouped(dst))
        pdf.line(" ")
        pdf.line("Nazwa odbiorcy :")
        pdf.line(recipient.upper())
        pdf.line("Tytuł :")
        for ch in chunks:
            pdf.line(" ")
            pdf.line(ch)
        pdf.line("Typ transakcji Przelew z rachunku")
        pdf.line(f"Kwota -{amount:,.2f} PLN".replace(",", " ").replace(".", ","))
        pdf.line(
            "Dokument elektroniczny sporządzony na podstawie art. 7 Ustawy Prawo Bankowe. Nie wymaga pieczątki ani podpisu."
        )
        trn = None
    else:
        cut = title.rfind(" ", 0, 60)
        t1, t2 = title[:cut], title[cut + 1 :]
        title_ref = f"{t1} {t2}"
        trn = "".join(str(r.randint(0, 9)) for _ in range(23))
        pdf.lines(
            "Bank Fikcyjny Millenium S.A.\nul. Bankowa 1, 00-001 Warszawa\nPotwierdzenie wykonania operacji"
        )
        pdf.line(f"Dzienny numer transakcji {r.randint(2, 60)}")
        pdf.line(f"Data księgowania {op.isoformat()}")
        pdf.line(f"Data waluty {op.isoformat()}")
        pdf.line(f"Kwota -{amount:,.2f} PLN".replace(",", " ").replace(".", ","))
        pdf.line(f"Odbiorca {recipient}")
        pdf.line(f"Na rachunek {dst}")
        pdf.line(f"Nadawca {payer}")
        pdf.line(f"Z rachunku {src}")
        pdf.line(f"Tytuł operacji {t1}")
        pdf.line(t2)
        pdf.line("Rodzaj operacji PRZELEW NATYCHMIASTOWY WYCHODZĄCY")
        pdf.line(f"Identyfikator transakcji/EndToEndId {trn}")
        pdf.line(f"Klucz identyfikacyjny TA{r.randint(10**15, 10**16 - 1)}")
        pdf.line(f"Data wystawienia dokumentu: {pl_date(op, 'dots').removesuffix(' r.')}")
    pdf.save(out, font)
    return {"przelew_bankowy": {"data_operacji": op.isoformat(), "kwota": amount, "na_rachunek": dst,
                                "numer_transakcji": trn, "tytul": title_ref, "z_rachunku": src}}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("data/synthetic_hard"))
    ap.add_argument("--cases", type=int, default=30)
    ap.add_argument("--first", type=int, default=201)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    font, g = find_font(), Gen(args.seed)
    if args.out.exists():
        shutil.rmtree(args.out)
    summary, docs, pel_slot = {}, 0, 0
    for i in range(args.cases):
        n = args.first + i
        c = make_case(g, i, n, pel_slot)
        pel_slot += bool(c["pel_trap"])
        d = args.out / f"przyklad_{n}"
        d.mkdir(parents=True)
        refs = {"odwolanie.json": write_odwolanie(g, c, d / "odwolanie.pdf", font)}
        if c["pel_trap"]:
            refs["pelnomocnictwo.json"] = write_pelnomocnictwo(g, c, d / "pelnomocnictwo.pdf", font)
        refs["przelew.json"] = write_przelew(g, c, d / "potwierdzenie_przelewu.pdf", font)
        for name, ref in refs.items():
            (d / name).write_text(json.dumps(ref, ensure_ascii=False, indent=2) + "\n", "utf-8")
        traps = {"odwolanie": [*sorted(c["odw_traps"]), f"czyn:{c['czyn']}"],
                 "pelnomocnictwo": [c["pel_trap"]] if c["pel_trap"] else [], "przelew": [c["prz_trap"]]}  # fmt: skip
        (d / "traps.json").write_text(
            json.dumps(traps, ensure_ascii=False, indent=1) + "\n", "utf-8"
        )
        summary[d.name] = traps
        docs += len(refs)
    (args.out / "traps_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", "utf-8"
    )
    print(f"{args.cases} spraw, {docs} dokumentów w {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
