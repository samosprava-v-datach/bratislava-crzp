"""Synthetic records in the exact format of the city's open data."""

import json
from datetime import datetime, timezone

CITY = ("603481", "Hlavné mesto Slovenskej republiky Bratislava")  # the source leaves out the zeros
FIRM = ("44102771", "TT-IT, s.r.o.")
WASTE = ("31449697", "FCC Bratislava, s.r.o.")
MINISTRY = ("50349287", "Ministerstvo investícií SR")


def day(text, hour=0):
    """Milliseconds of midnight in UTC. `hour` -2 and -1 give midnight in Slovakia."""
    return None if text is None else int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() + hour * 3600) * 1000


def body(*rows):
    return json.dumps(rows, ensure_ascii=False).encode()


def contract(number, buyer, supplier, subject, amount=0.0, published="2026-03-03", amendment="0", signed="2026-03-02"):
    return {
        "IDENTIFIKÁTOR_ZMLUVY": number, "NÁZOV_OBJEDNÁVATEĽA": buyer[1], "IČO_OBJEDNÁVATEĽA": buyer[0],
        "NÁZOV_DODÁVATEĽA": supplier[1], "IČO_DODÁVATEĽA": supplier[0], "PREDMET_ZMLUVY": subject,
        "ODKAZ_NA_ZVEREJNENÚ_ZMLUVU": f"https://zverejnovanie.bratislava.sk/bratislava/zmluvy/{number}",
        "DODATOK_K_EXISTUJÚCEJ_ZMLUVE": amendment, "CELKOVÁ_SUMA_V_EUR": amount,
        "DÁTUM_PODPISU": day(signed), "DÁTUM_ZVEREJNENIA": day(published),
    }


def order(number, supplier, subject, amount, date="2026-01-10", person="false", currency="EUR"):
    return {
        "IDENTIFIKÁTOR_OBJEDNÁVKY": number, "NÁZOV_DODÁVATEĽA": supplier[1], "IČO_DODÁVATEĽA": f"{supplier[0]:<15}",
        "DODÁVATEĽ___FO": person, "POPIS_OBJEDNANÉHO_PLNENIA": subject, "CELKOVÁ_SUMA_OBJEDNÁVKY": amount,
        "MENA": currency, "DÁTUM_DOKLADU_OBJEDNÁVKY": day(date, -1),
    }


def invoice(number, supplier, subject, amount, date="2026-01-15", person="false", currency="EUR"):
    return {
        "IDENTIFIKÁTOR_FAKTÚRY": number, "NÁZOV_DODÁVATEĽA": supplier[1], "IČO_DODÁVATEĽA": f"{supplier[0]:<15}",
        "DODÁVATEĽ___FO": person, "POPIS_FAKTUROVANÉHO_PLNENIA": subject, "CELKOVÁ_SUMA_FAKTÚRY": amount,
        "MENA": currency, "DÁTUM_DORUČENIA_FAKTÚRY": day(date, -1),
    }


CONTRACTS = body(
    contract("MAG1", CITY, WASTE, "Oprava chodníka na Hlavnej", 12000.0),
    contract("MAG1D", CITY, WASTE, "Dodatok č. 1 k zmluve o oprave chodníka", 12500.0, amendment="1"),
    contract("MAG2", ("", "Vzorová Jana, Ing."), CITY, "Nájomná zmluva k bytu; Nájomca: Jana Vzorová", published="2026-03-06"),
    contract("MAG3", MINISTRY, CITY, "Zmluva o NFP obnova parku", 500000.0, published="2026-03-08"),
    contract("MAG4", FIRM, CITY, "Zmluva o spolupráci =HYPERLINK 100% \"súťaž\"", 900.0, published="2025-02-02"),
    contract("MAG4", FIRM, CITY, "Zmluva o spolupráci =HYPERLINK 100% \"súťaž\"", 900.0, published="2025-02-02"),
)
ORDERS = body(
    order("OBB1", FIRM, "Údržba siete", 1000.0),
    order("OBB2", WASTE, "Odvoz odpadu", 200.0, date="2026-01-11"),
)
INVOICES = body(
    invoice("1", FIRM, "Údržba počítačovej siete január", 1000.0),
    invoice("2", WASTE, "=Dobropis odpad <b>x</b>", -50.0, date="2026-02-20"),
    invoice("3", ("8001011234", "Peter Skúšobný"), "Prednáška P. Skúšobný", 80.0, date="2026-02-21"),
    invoice("4", (FIRM[0], "TT-IT, s. r. o."), "Kabeláž", 300.0, date="2025-01-15"),
)
BODIES = {"contracts": CONTRACTS, "orders": ORDERS, "invoices": INVOICES}
