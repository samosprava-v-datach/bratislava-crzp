import json

import duckdb
import pytest
import samples as s

from bratislava import importer, link, store
from bratislava.normalise import Party


@pytest.mark.parametrize(("expected", "side", "partner", "subject"), [
    # Wording of real contracts.
    ("spending", "buyer", "Odvoz a likvidácia odpadu a.s.", "Zabezpečenie zberu a pepravy KO"),
    ("spending", "buyer", "Divadlo bez domova", "Zmluva o poskytnutí dotácie na základe dotačnej výzvy"),
    ("income", "supplier", "Ministerstvo dopravy Slovenskej republiky", "Zmluva o PNFP pre projekt Nová električková trať"),
    ("income", "supplier", "SATUR TRAVEL a.s.", "Zmluva o nájme priestoru - Krátkodobý nájom"),
    ("income", "supplier", "Fyzická osoba", "Zmluva o prevode spoluvlastníckeho podielu na pozemku"),
    # A pledge states the value of the secured claim. Nobody pays it.
    ("neither", "supplier", "Peris a.s.", "Zmluva o ZP k Zmluve o spolupráci č. OKVZoSFP0001"),
    ("neither", "supplier", "Mlynárka Land Development s.r.o.", "Zmluva o zriadení záložného práva k nehnuteľnostiam"),
    ("neither", "supplier", "F & P, a.s.", "Zmluva o bezodplatnom prevode SO 53 Prekládka verejného osvetlenia"),
    ("neither", "buyer", "What architects s.r.o.", "Dohoda o ukončení zmluvy o dielo"),
    # A developer promises works of this value.
    ("unclear", "supplier", "Smart City Office I s. r. o.", "Zmluva o investičnej činnosti č. OKVZoSFP0052"),
    ("unclear", "supplier", "Mlynárka Land Development s.r.o.", "Zmluva o budúcej zmluve o prevode"),
])
def test_direction(expected, side, partner, subject):
    assert link.direction(subject, [Party(None, partner, False)], side) == expected


def dump(path):
    con = duckdb.connect(str(path), read_only=True)
    try:
        tables = [t for (t,) in con.execute("SELECT table_name FROM information_schema.tables").fetchall()]
        return {t: con.execute(f'SELECT * FROM "{t}"').fetchall() for t in tables}
    finally:
        con.close()


def test_import_counts_and_no_private_name_in_any_table(tmp_path):
    assert importer.run(tmp_path, fetch=s.BODIES.__getitem__) == []
    tables = dump(store.current(tmp_path))
    kinds = [r[0] for r in tables["records"]]
    assert [kinds.count(k) for k in ("zmluva", "objednavka", "faktura")] == [5, 2, 4]
    text = repr(tables).lower()
    for secret in ("vzorov", "skúšobn", "8001011234", "k bytu", "mag2"):
        assert secret not in text


def test_sole_trader_is_named_without_the_address(tmp_path):
    partner = s.body(s.order("OBB9", (s.FIRM[0], "Eva Obchodná, Tajná 7, Bratislava"), "Kurz Eva Obchodná", 1.0))

    def registers(folder, icos):
        folder.mkdir()
        (folder / "companies.json").write_text(json.dumps({s.FIRM[0]: {"form": "101"}}), encoding="utf-8")

    importer.run(tmp_path, fetch=(s.BODIES | {"orders": partner}).__getitem__, sync_registers=registers)
    text = repr(dump(store.current(tmp_path)))
    assert "'Eva Obchodná'" in text and "Kurz Eva Obchodná" in text and "Tajná" not in text


def test_failed_download_keeps_last_good_data(tmp_path):
    importer.run(tmp_path, fetch=s.BODIES.__getitem__)

    def fetch(kind):
        if kind == "invoices":
            return s.INVOICES[:-300]
        if kind == "orders":
            raise OSError("down")
        return s.BODIES[kind]

    assert importer.run(tmp_path, fetch=fetch) == ["orders", "invoices"]
    tables = dump(store.current(tmp_path))
    assert len(tables["records"]) == 11
    status = {r[0]: r for r in tables["imports"]}
    assert status["invoices"][-1] and not status["contracts"][-1]  # error text only where it failed


def test_first_import_without_any_data_publishes_nothing(tmp_path):
    def down(kind):
        raise OSError("down")

    with pytest.raises(SystemExit):
        importer.run(tmp_path, fetch=down)
    assert store.current(tmp_path) is None


def test_supplier_uses_newest_name_and_the_city_is_no_supplier(tmp_path):
    importer.run(tmp_path, fetch=s.BODIES.__getitem__)
    names = {r[0]: r[1] for r in dump(store.current(tmp_path))["suppliers"]}
    assert names["44102771"] == "TT-IT, s.r.o." and "00603481" not in names


def test_private_name_is_hidden_in_other_records_too(tmp_path):
    orders = s.body(
        s.order("OBB9", s.FIRM, "Oprava - Vzorová Jana, jubileum", 1.0),
        s.order("OBB10", s.FIRM, "Vzorová škola a Jana Nová", 1.0))
    importer.run(tmp_path, fetch=(s.BODIES | {"orders": orders}).__getitem__)
    subjects = {r[1]: r for r in dump(store.current(tmp_path))["records"]}
    assert "Oprava - [skryté], jubileum" in subjects["OBB9"]
    assert "Jana" not in repr(subjects["OBB10"])
