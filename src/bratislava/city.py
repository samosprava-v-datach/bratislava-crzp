"""The city's open data: https://data.bratislava.sk/, licence CC BY-NC 4.0.

Every dataset is a table of an ArcGIS service. It is read in pages and stored as one JSON list.
Addresses and the city's employees are not downloaded.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

import httpx

from bratislava import CITY_ICO
from bratislava.normalise import Party, clean, fold, make_party, valid_ico

DATASETS = {
    "contracts": "https://data.bratislava.sk/maps/dec22cd06721435d81161b9067556c3a",
    "orders": "https://data.bratislava.sk/maps/e3a9501c0fb64dbf9ff6de81847e3b9a",
    "invoices": "https://data.bratislava.sk/maps/7f719a610a7b401fac526b15d0682534",
}
_SERVICES = "https://services8.arcgis.com/pRlN1m0su5BYaFAS/arcgis/rest/services/"
_TABLES = {
    "contracts": "Zmluvy_Magistrátu_hlavného_mesta_SR_Bratislava_zverejnené_od_júla_2022",
    "orders": "Objednávky_Magistrátu_hlavného_mesta_SR_Bratislava_od_roku_2011",
    "invoices": "Faktúry_Magistrátu_hlavného_mesta_SR_Bratislava_od_roku_2011",
}
_COLUMNS = {
    "contracts": ["IDENTIFIKÁTOR_ZMLUVY", "NÁZOV_OBJEDNÁVATEĽA", "IČO_OBJEDNÁVATEĽA", "NÁZOV_DODÁVATEĽA", "IČO_DODÁVATEĽA",
                  "PREDMET_ZMLUVY", "ODKAZ_NA_ZVEREJNENÚ_ZMLUVU", "DODATOK_K_EXISTUJÚCEJ_ZMLUVE", "CELKOVÁ_SUMA_V_EUR",
                  "DÁTUM_PODPISU", "DÁTUM_ZVEREJNENIA"],
    "orders": ["IDENTIFIKÁTOR_OBJEDNÁVKY", "NÁZOV_DODÁVATEĽA", "IČO_DODÁVATEĽA", "DODÁVATEĽ___FO",
               "POPIS_OBJEDNANÉHO_PLNENIA", "CELKOVÁ_SUMA_OBJEDNÁVKY", "MENA", "DÁTUM_DOKLADU_OBJEDNÁVKY"],
    "invoices": ["IDENTIFIKÁTOR_FAKTÚRY", "NÁZOV_DODÁVATEĽA", "IČO_DODÁVATEĽA", "DODÁVATEĽ___FO",
                 "POPIS_FAKTUROVANÉHO_PLNENIA", "CELKOVÁ_SUMA_FAKTÚRY", "MENA", "DÁTUM_DORUČENIA_FAKTÚRY"],
}
CONTRACT_URL = "https://zverejnovanie.bratislava.sk/bratislava/zmluvy/"
_PAGE = 1000


class Rejected(Exception):
    """The downloaded data must not replace the last good file."""


def _query(kind: str, **values: str | int) -> dict:
    url = f"{_SERVICES}{quote(_TABLES[kind])}/FeatureServer/0/query"
    response = httpx.get(url, params={"where": "1=1", "f": "json", **values}, timeout=120)
    response.raise_for_status()
    answer = response.json()
    if "error" in answer:  # the service reports errors with status 200
        raise Rejected(f"the service answered: {answer['error'].get('message')}")
    return answer


def download(kind: str) -> bytes:
    count = _query(kind, returnCountOnly="true")["count"]

    def page(offset: int) -> list[dict]:
        found = _query(kind, outFields=",".join(_COLUMNS[kind]), orderByFields="ObjectId",
                       resultOffset=offset, resultRecordCount=_PAGE, returnGeometry="false")
        return [feature["attributes"] for feature in found["features"]]

    with ThreadPoolExecutor(4) as pool:
        rows = [row for found in pool.map(page, range(0, count, _PAGE)) for row in found]
    if len(rows) != count:
        raise Rejected(f"{len(rows)} rows, the service promised {count}")
    return json.dumps(rows, ensure_ascii=False).encode()


def _rows(kind: str, body: bytes) -> list[dict]:
    try:
        rows = json.loads(body)
    except ValueError as error:
        raise Rejected(f"not a complete JSON file: {error}") from error
    if not isinstance(rows, list):
        raise Rejected("not a list of records")
    missing = {column for row in rows for column in _COLUMNS[kind] if column not in row}
    if missing:
        raise Rejected(f"missing columns: {', '.join(sorted(missing))}")
    return rows


def check(kind: str, body: bytes, previous: int | None) -> int:
    """Return the row count, or raise Rejected."""
    count = len(_rows(kind, body))
    if count == 0 or (previous and count < previous * 0.95):
        raise Rejected(f"{count} rows, last good file had {previous or 0}")
    parse(kind, body)
    return count


def _date(milliseconds: int | None) -> date | None:
    """The source stores midnight, in UTC or in Slovak time. Two hours more give the right day for both."""
    if milliseconds is None:
        return None
    try:
        found = datetime(1970, 1, 1) + timedelta(milliseconds=milliseconds, hours=2)
    except OverflowError:
        return None
    return found.date() if found.year <= date.today().year + 1 else None  # 5024 is a mistake in the source


def _amount(value: float | None, currency: str = "EUR") -> Decimal | None:
    """0 means that no amount is stated. Amounts in another currency cannot be added to euros."""
    if not value or currency.strip() not in ("", "EUR"):
        return None
    return Decimal(str(round(value, 2)))


def _text(value: str | None) -> str:
    return clean(value or "")


def _is_true(value: str | None) -> bool:
    return str(value).strip().lower() in ("true", "1")


def _supplier(row: dict) -> Party:
    party = make_party(row["IČO_DODÁVATEĽA"] or "", row["NÁZOV_DODÁVATEĽA"] or "")
    return Party(None, party.name, True) if _is_true(row["DODÁVATEĽ___FO"]) and not party.ico else party


def _contract(row: dict) -> dict:
    buyer = make_party(row["IČO_OBJEDNÁVATEĽA"] or "", row["NÁZOV_OBJEDNÁVATEĽA"] or "")
    supplier = make_party(row["IČO_DODÁVATEĽA"] or "", row["NÁZOV_DODÁVATEĽA"] or "")
    number, subject = _text(row["IDENTIFIKÁTOR_ZMLUVY"]), _text(row["PREDMET_ZMLUVY"])
    published, link = _date(row["DÁTUM_ZVEREJNENIA"]), row["ODKAZ_NA_ZVEREJNENÚ_ZMLUVU"] or ""
    amendment = _is_true(row["DODATOK_K_EXISTUJÚCEJ_ZMLUVE"]) or fold(subject).startswith(("dodatok", "dodotok"))
    return {
        "id": number,
        "year": published.year if published else None,
        "number": number,
        "type": "Dodatok" if amendment else "Zmluva",
        "amendment": amendment,
        "subject": subject,
        "parties": [party for party in (buyer, supplier) if party.ico != CITY_ICO],
        "city_side": "buyer" if buyer.ico == CITY_ICO else "supplier",
        "signed": _date(row["DÁTUM_PODPISU"]),
        "published": published,
        "amount": _amount(row["CELKOVÁ_SUMA_V_EUR"]),
        "link": link.removeprefix(CONTRACT_URL) if link.startswith(CONTRACT_URL) else None,
    }


def _order(row: dict) -> dict:
    issued, number = _date(row["DÁTUM_DOKLADU_OBJEDNÁVKY"]), _text(row["IDENTIFIKÁTOR_OBJEDNÁVKY"])
    return {
        "id": number,
        "year": issued.year if issued else None,
        "number": number,
        "party": _supplier(row),
        "date": issued,
        "subject": _text(row["POPIS_OBJEDNANÉHO_PLNENIA"]),
        "amount": _amount(row["CELKOVÁ_SUMA_OBJEDNÁVKY"], row["MENA"] or ""),
    }


def _invoice(row: dict) -> dict:
    delivered, number = _date(row["DÁTUM_DORUČENIA_FAKTÚRY"]), _text(row["IDENTIFIKÁTOR_FAKTÚRY"])
    return {
        "id": number,
        "year": delivered.year if delivered else None,
        "number": number,
        "party": _supplier(row),
        "date": delivered,
        "subject": _text(row["POPIS_FAKTUROVANÉHO_PLNENIA"]),
        "amount": _amount(row["CELKOVÁ_SUMA_FAKTÚRY"], row["MENA"] or ""),
    }


def parse(kind: str, body: bytes) -> list[dict]:
    """Typed rows without repeated ones. A number used again gets a suffix, so every id is unique."""
    convert = {"contracts": _contract, "orders": _order, "invoices": _invoice}[kind]
    rows = _rows(kind, body)
    if kind == "contracts" and any(
        CITY_ICO not in (valid_ico(r["IČO_OBJEDNÁVATEĽA"] or ""), valid_ico(r["IČO_DODÁVATEĽA"] or "")) for r in rows
    ):
        raise Rejected("a contract without the city")
    found, seen, used = [], set(), {}
    for row in map(convert, rows):
        same = repr(row)
        if kind == "contracts" and same in seen:  # the city's list repeats some contracts
            continue
        seen.add(same)
        used[row["id"]] = used.get(row["id"], 0) + 1
        if used[row["id"]] > 1:
            row["id"] = f"{row['id']}~{used[row['id']]}"
        found.append(row)
    return found
