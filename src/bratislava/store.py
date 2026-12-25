"""Build the database behind the site. Private names stop here: only labels are written."""

import json
import tempfile
from collections.abc import Callable
from pathlib import Path

import duckdb

from bratislava import CITY_ICO
from bratislava.normalise import Party

_TABLES = {
    "records": {
        "kind": "VARCHAR", "id": "VARCHAR", "year": "INTEGER", "number": "VARCHAR", "date": "DATE",
        "signed": "DATE", "published": "DATE", "subject": "VARCHAR", "party": "VARCHAR",
        "amount": "DECIMAL(14,2)", "type": "VARCHAR", "direction": "VARCHAR", "amendment": "BOOLEAN", "link": "VARCHAR",
        "topic": "VARCHAR",
    },
    "parties": {"kind": "VARCHAR", "id": "VARCHAR", "ico": "VARCHAR", "name": "VARCHAR"},
    "suppliers": {"ico": "VARCHAR", "name": "VARCHAR"},
    "imports": {"source": "VARCHAR", "finished": "VARCHAR", "rows": "BIGINT", "error": "VARCHAR"},
}


def _record(kind: str, row: dict, parties: list[Party], when) -> dict:
    labels = list(dict.fromkeys(p.label for p in parties))
    out = {key: row.get(key) for key in _TABLES["records"]}
    out |= {"kind": kind, "date": when, "party": ", ".join(labels)}
    return out


def _tables(contracts: list[dict], orders: list[dict], invoices: list[dict], imports: list[dict]) -> dict:
    """`privacy.protect` has already hidden the persons in the contracts, orders and invoices."""
    records, parties = [], []
    newest: dict[str, tuple] = {}

    def add(kind: str, row: dict, members: list[Party], when) -> None:
        records.append(_record(kind, row, members, when))
        for party in members:
            parties.append({"kind": kind, "id": row["id"], "ico": party.ico, "name": party.label})
            if party.ico and party.ico != CITY_ICO:
                seen = (str(when or ""), party.name)
                newest[party.ico] = max(newest.get(party.ico, ("", "")), seen)

    for row in contracts:
        add("zmluva", row, row["parties"], row["published"] or row["signed"])
    for kind, rows in (("objednavka", orders), ("faktura", invoices)):
        for row in rows:
            add(kind, row, [row["party"]], row["date"])
    suppliers = [{"ico": ico, "name": name} for ico, (_, name) in newest.items()]
    return {"records": records, "parties": parties, "suppliers": suppliers, "imports": imports}


def build(path: Path, contracts: list[dict], orders: list[dict], invoices: list[dict], imports: list[dict]) -> None:
    tables = _tables(contracts, orders, invoices, imports)
    con = duckdb.connect(str(path))
    try:
        with tempfile.TemporaryDirectory() as folder:
            for name, columns in _TABLES.items():
                source = Path(folder) / f"{name}.json"
                with source.open("w", encoding="utf-8") as out:
                    out.writelines(json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in tables[name])
                spec = ", ".join(f'"{column}" {type_}' for column, type_ in columns.items())
                con.execute(f"CREATE TABLE {name} ({spec})")
                if tables[name]:
                    con.execute(
                        f"INSERT INTO {name} SELECT * FROM read_json(?, format='newline_delimited', columns=?)",
                        [str(source), columns],
                    )
    finally:
        con.close()


def current(root: Path) -> Path | None:
    path = root / "bratislava.duckdb"
    return path if path.exists() else None


def publish(root: Path, build_into: Callable[[Path], None]) -> Path:
    """Build a new file, then replace the last good one in one step."""
    partial = root / "bratislava.duckdb.tmp"
    partial.unlink(missing_ok=True)
    build_into(partial)
    return partial.replace(root / "bratislava.duckdb")
