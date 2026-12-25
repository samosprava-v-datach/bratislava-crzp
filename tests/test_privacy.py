import json
from collections import Counter

import pytest
import samples as s

from bratislava import importer, privacy, site
from bratislava.normalise import WITHHELD, Party

FIRM, TRADER, UNKNOWN, CLUB = "31449697", "44102771", "36277215", "35697270"
COMPANIES = {FIRM: {"form": "112"}, TRADER: {"form": "101"}, CLUB: {"form": "701"}}


@pytest.mark.parametrize("party, named", [
    (Party(FIRM, "Vzor, s.r.o.", False), True),
    (Party(TRADER, "Ján Vzorový - Elektro", False), True),  # a sole trader has an IČO
    (Party(None, "Vzor GmbH", False), True),
    (Party(None, "Jana Vzorová", True), False),
])
def test_everyone_with_an_ico_is_named_and_other_persons_are_not(party, named):
    assert privacy.may_be_named(party, set()) is named


def test_a_company_can_be_hidden_on_request(tmp_path):
    (tmp_path / "blocked.txt").write_text(f"# asked in May\n{FIRM}  # letter\n", encoding="utf-8")
    assert not privacy.may_be_named(Party(FIRM, "Vzor, s.r.o.", False), privacy.blocked(tmp_path))
    assert privacy.blocked(tmp_path / "missing") == set()


@pytest.mark.parametrize("text", [
    "Prednáška Ing. arch. Vzorová, PhD.", "Nájom - p. Vzorová", "pre pani Vzorovú", "Kvety Vzorová Jana", "Odmena Jánovi Vzorovému",
    "Kontakt vzorova@example.sk", "tel. 0905 123 456", "+421 905 123 456", "r. č. 800101/1234", "účet 1234567890/0900",
    "SK31 1200 0000 1987 4263 7541", "účet_SK3112000000198742637541", "účtu: SKSK31 1200 0000 1987 4263 7541", "Mgr. Vzorová a Mgr. Vzorová",
])
def test_persons_and_contacts_are_removed_from_a_text(text):
    out = privacy.scrub(text, set())
    assert "vzorov" not in out.lower() and not any(part in out for part in ("905", "0101", "567", "4263"))


@pytest.mark.parametrize("text", [
    "Oprava chodníka na Ulici Jána Smreka", "ZŠ Jána Smreka 27", "letenka Viedeň, Brusel", "Zmluva č. 123456/2026", "parc. č. 520/3",
    "Š. p. Bratislava", "Údržba siete január 2026", "Mesto Trnava", "Dodávka plynu", "https://bratislava.sk/", "",
])
def test_ordinary_texts_stay(text):
    assert privacy.scrub(text, set()) == text


@pytest.mark.parametrize("text, expected", [
    ("Úhrada - Vzorová, Skúšobný - účasť na seminári", "Úhrada - [skryté] - účasť na seminári"),  # surnames alone
    ("zastupovanie vo veci Xenia Vzorová c/a Mesto Trnava", "zastupovanie vo veci [skryté] c/a Mesto Trnava"),
    ("vystúpenie V. Vzorovej", "vystúpenie [skryté]"),
    ("VZOROVÁ - nájom", "[skryté] - nájom"),
    ("škola a Jana", "škola a [skryté]"),
    ("Kollárova, Kollárová", "[skryté]"),  # nothing shows that the first one is a street
    ("školenie 3xMAG (Zelená, Vzorová, Mesto)", "školenie 3xMAG [skryté]"),
    ("letenka Zelená, Vzorová", "letenka [skryté]"),
    ("servis BA 123 XY", "servis [skryté]"),
    ("servis BA-XY 123", "servis [skryté]"),
    ("servis BA-X 123", "servis [skryté]"),
    ("letenky Tománkova 8.-12.10.2018", "letenky [skryté] 8.-12.10.2018"),
    ("kópia jana.vzorova plocha", "kópia [skryté] plocha"),
    ("kópia file:///C:/Users/jana.vzorova/plocha", "kópia [skryté]"),
    (r"kópia C:\Users\vzorova3\plocha", "kópia [skryté]"),
])
def test_an_unknown_capitalised_word_is_hidden(text, expected):
    unknown = Counter()
    assert privacy.scrub(text, set(), unknown=unknown) == expected


@pytest.mark.parametrize("text", [
    "deratizácia - Hany Meličkovej 11", "voda, H.Meličkovej 17-19", "oprava ul. Ľ. Fullu", "oprava, Kopčianska 90", "Staré Mesto",
    "Hodžovo námestie", "oprava na Račianskej ulici",
])
def test_streets_of_bratislava_stay(text):
    assert privacy.scrub(text, set()) == text


@pytest.mark.parametrize("text, secret", [
    ("nájom bytu - Meličkovej", "Meličkovej"),  # the surname without the first name of the street
    ("pre pani Meličkovú", "Meličkov"),
    ("nájomca Eva Meličková, H. Meličkovej 11", "Eva Meličková"),
    ("nájomca Fulla", "Fulla"),
    ("p. Tománková, Tománkova 5", "Tománková"),
    ("nájomca Peter Skúšobný Hany Meličkovej 11", "Skúšobný"),
    ("Sobota Ján", "Sobota"),
])
def test_a_person_with_the_surname_of_a_street_is_hidden(text, secret):
    assert secret not in privacy.scrub(text, set())


def test_words_of_the_organisation_stay():
    assert privacy.scrub("Servis Xylonit", set(), "Xylonit, s.r.o.") == "Servis Xylonit"


def test_a_known_person_is_removed_in_other_forms():
    known = privacy.pairs(["Ing. Eva Skúšobná - Elektro"])
    assert "Skúšob" not in privacy.scrub("Dohoda s Evou Skúšobnou", known)


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """Suppliers with an IČO stay, persons without one do not."""
    root = tmp_path_factory.mktemp("data")
    trader, firm, unknown = (TRADER, "Živnostník Elektro, Tajná 7, Bratislava"), (FIRM, "Vzor, s.r.o."), (UNKNOWN, "Elektro Neznámy")
    club = (CLUB, "Kapela, Ján Vzorový, Tajná 40, Bratislava")
    contracts = s.body(
        s.contract("T501", s.CITY, trader, "Oprava jeden", 111.11),
        s.contract("F502", s.CITY, firm, "Oprava strechy, Ján Vzorový", 222.22),
        s.contract("T503", ("", "Jana Vzorová"), s.CITY, "Nájomná zmluva k bytu; Tajný nájomca", 333.33),
        s.contract("T504", s.CITY, unknown, "Oprava tri", 444.44),
        s.contract("T505", s.CITY, ("", ""), "Tajný predmet štyri", 555.55))
    orders = s.body(
        s.order("77001", trader, "Odvoz odpadu", 10.0), s.order("77002", firm, "Odvoz odpadu", 20.0), s.order("77003", club, "Koncert", 40.0))
    invoices = s.body(
        s.invoice("88001", trader, "Odvoz odpadu", 10.0), s.invoice("88002", firm, "Odvoz odpadu", 20.0),
        s.invoice("88003", ("", "Ján Vzorový"), "Tajný odpad", 30.0, person="true"),
        s.invoice("88004", firm, "Neplatné skončenie - Tajný", 50.0), s.invoice("88005", firm, "Tajný odpad", 60.0),
        s.invoice("88008", firm, "Oprava kotla v byte Vzorová", 90.0), s.invoice("88007", firm, "Trovy EX 12/2020 - Vzorová", 80.0), s.invoice("88006", firm, "Odvoz tajomna", 70.0))

    def registers(folder, icos):
        folder.mkdir()
        (folder / "companies.json").write_text(json.dumps(COMPANIES), encoding="utf-8")

    (root / "hide.txt").write_text("# asked in May\nfaktura 88005\nfaktura 88006 tajomna\n", encoding="utf-8")
    importer.run(root, sync_registers=registers, fetch={"contracts": contracts, "orders": orders, "invoices": invoices}.__getitem__)
    out = tmp_path_factory.mktemp("web") / "site"
    site.build(root, out)
    return out


def everything(pages):
    return {p.relative_to(pages).as_posix(): p.read_text(encoding="utf-8") for p in pages.rglob("*") if p.is_file() and p.suffix != ".woff2"}


def test_nothing_about_a_person_is_published(pages):
    for name, text in everything(pages).items():
        for secret in ("Vzorov", "Tajn", "tajomn", "88003", "88004", "88005", "88007", "88008", "T503", "T505"):
            assert secret not in text, (name, secret)


def test_a_hidden_record_keeps_its_amount_type_and_topic(pages):
    rows = json.loads((pages / "data" / "2026.json").read_text(encoding="utf-8"))
    hidden = [r for r in rows if r[4] == WITHHELD]
    assert sorted(r[5] for r in hidden) == [3000, 5000, 6000, 8000, 9000, 33333, 55555]
    assert all(r[1].startswith("s-") and r[2] == "" for r in hidden)
    assert [r[8] for r in hidden if r[0] == 2] .count({"topic": "odpad"}) == 2
    assert not any(r[8].get("link") for r in hidden)


def test_a_company_keeps_its_records_and_source(pages):
    rows = {r[1]: r for r in json.loads((pages / "data" / "2026.json").read_text(encoding="utf-8"))}
    assert rows["F502"][4] == "Oprava strechy, [skryté]" and rows["F502"][8]["link"] == "F502"
    assert "noindex" in (pages / "dodavatel" / FIRM / "index.html").read_text(encoding="utf-8")


def test_a_sole_trader_is_named_without_the_address(pages):
    assert "<h1>Živnostník Elektro</h1>" in (pages / "dodavatel" / TRADER / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("year, text, shown", [
    (2016, "letenka Ivo Nesrovnal", True), (2016, "letenka p. Nesrovnala", True), (2020, "letenka Nesrovnal", False),
    (2016, "letenka Nesrovnalová", False), (2024, "cesta M. Vallo, Vzorová", True),
])
def test_a_mayor_is_named_only_in_office(year, text, shown):
    row = {"id": "1", "number": "1", "year": year, "subject": text, "party": Party(FIRM, "Vzor, s.r.o.", False)}
    privacy.protect([], [row], [], COMPANIES, set(), b"key", Counter())
    assert ("Nesrovnal" in row["subject"] or "Vallo" in row["subject"]) is shown and "Vzorov" not in row["subject"]


def test_an_association_is_named_without_its_contact_person(pages):
    assert "<h1>Kapela</h1>" in (pages / "dodavatel" / CLUB / "index.html").read_text(encoding="utf-8")


def test_the_site_judges_nobody(pages):
    for name, text in everything(pages).items():
        for word in ("upozorneni", "Oplatí sa preveriť", "dlžník", "spoľahliv", "Sociálna poisťovňa", "Finančná správa", "zánik"):
            assert word not in text, (name, word)


HELD = privacy.review_code("objednavka", "1", "Oprava strechy, [skryté]")
PLAIN = privacy.review_code("objednavka", "1", "Oprava strechy")


@pytest.mark.parametrize("subject, decided, visible, waits", [
    ("Oprava strechy, Vzorová", {}, False, True),
    ("Oprava strechy, Vzorová", {HELD: "publish"}, True, False),
    ("Oprava strechy, Vzorová", {HELD: "withhold"}, False, False),
    ("Oprava okna, Vzorová", {HELD: "publish"}, False, True),  # another text needs its own decision
    ("Oprava strechy", {}, True, False),
    ("Oprava strechy", {PLAIN: "withhold"}, False, False),
    ("Oprava strechy, Vzorová", None, True, False),
])
def test_a_record_with_a_hidden_word_waits_for_a_decision(subject, decided, visible, waits):
    row = {"id": "1", "number": "1", "year": 2026, "subject": subject, "party": Party(FIRM, "Vzor, s.r.o.", False)}
    held = privacy.protect([], [row], [], COMPANIES, set(), b"key", Counter(), decided=decided)
    assert (row["subject"] != WITHHELD) is visible and row["id"].startswith("s-") is not visible
    assert bool(held) is waits and "Vzorov" not in row["subject"]


def test_decisions_are_read_from_the_private_file(tmp_path):
    assert privacy.decisions(tmp_path) is None
    (tmp_path / "reviewed.txt").write_text("abc publish\nabc withhold\n", encoding="utf-8")
    assert privacy.decisions(tmp_path) == {"abc": "withhold"}  # the last one counts
