import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
import samples as s

from bratislava import city


def test_contract_row():
    row = city.parse("contracts", s.CONTRACTS)[0]
    assert (row["id"], row["year"], row["amount"], row["city_side"]) == ("MAG1", 2026, Decimal("12000.0"), "buyer")
    assert row["signed"] == date(2026, 3, 2) and [p.ico for p in row["parties"]] == ["31449697"]
    assert row["link"] == "MAG1"


@pytest.mark.parametrize("hour", [0, -1, -2])
def test_midnight_in_any_of_the_used_time_zones_is_the_same_day(hour):
    row = s.invoice("1", s.FIRM, "x", 1.0) | {"DÁTUM_DORUČENIA_FAKTÚRY": s.day("2026-07-01", hour)}
    assert city.parse("invoices", s.body(row))[0]["date"] == date(2026, 7, 1)


def test_impossible_and_missing_dates_are_left_out():
    rows = [s.contract("A", s.CITY, s.FIRM, "x", signed="5024-06-19"), s.contract("B", s.CITY, s.FIRM, "x", signed=None)]
    assert [r["signed"] for r in city.parse("contracts", s.body(*rows))] == [None, None]


def test_zero_means_a_missing_amount_and_credit_notes_stay():
    assert city.parse("contracts", s.CONTRACTS)[2]["amount"] is None
    assert city.parse("invoices", s.INVOICES)[1]["amount"] == Decimal("-50.0")


def test_foreign_currency_is_not_counted_as_euros():
    rows = city.parse("invoices", s.body(
        s.invoice("1", s.FIRM, "x", 2195.41, currency="CZK"), s.invoice("2", s.FIRM, "x", 5.0, currency=" ")))
    assert [r["amount"] for r in rows] == [None, Decimal("5.0")]


def test_repeated_contracts_are_listed_once_and_a_reused_number_keeps_both_records():
    rows = city.parse("contracts", s.CONTRACTS)
    assert [r["id"] for r in rows] == ["MAG1", "MAG1D", "MAG2", "MAG3", "MAG4"]
    other = city.parse("contracts", s.body(s.contract("X", s.CITY, s.FIRM, "nájom"), s.contract("X", s.CITY, s.FIRM, "ukončenie")))
    assert [(r["id"], r["number"]) for r in other] == [("X", "X"), ("X~2", "X")]


def test_amendment_is_recognised_without_the_flag():
    rows = city.parse("contracts", s.body(
        s.contract("A", s.CITY, s.FIRM, "Dodatok č. 2 k ZoD"), s.contract("B", s.CITY, s.FIRM, "ZoD", amendment="True"),
        s.contract("C", s.CITY, s.FIRM, "ZoD", amendment="false")))
    assert [r["amendment"] for r in rows] == [True, True, False]


def test_supplier_marked_as_a_person_is_private_only_without_an_ico():
    named, hidden = city.parse("invoices", s.body(
        s.invoice("1", s.FIRM, "x", 1.0, person="True"), s.invoice("2", ("", "Vzor, s.r.o."), "x", 1.0, person="True")))
    assert not named["party"].is_private and hidden["party"].is_private


@pytest.mark.parametrize("body", [
    s.CONTRACTS[:-200], b"<!DOCTYPE html><html></html>", b'{"error": {"code": 400}}', s.ORDERS, b"", b"[]",
    s.body(s.contract("A", s.MINISTRY, s.FIRM, "x")),
], ids=["truncated", "error page", "error answer", "other dataset", "empty", "no rows", "without the city"])
def test_bad_data_is_rejected(body):
    with pytest.raises(city.Rejected):
        city.check("contracts", body, previous=None)


def test_data_that_shrink_by_more_than_5_percent_are_rejected():
    assert city.check("orders", s.ORDERS, previous=2) == 2
    with pytest.raises(city.Rejected):
        city.check("orders", s.ORDERS, previous=3)


def serve(monkeypatch, answer):
    monkeypatch.setattr(city.httpx, "get", lambda url, params, timeout: httpx.Response(
        200, json=answer(params), request=httpx.Request("GET", url)))


def test_download_reads_every_page_and_only_the_needed_columns(monkeypatch):
    asked = []

    def answer(params):
        if "returnCountOnly" in params:
            return {"count": 2500}
        asked.append(params["outFields"])
        start = params["resultOffset"]
        return {"features": [{"attributes": {"n": n}} for n in range(start, min(start + 1000, 2500))]}

    serve(monkeypatch, answer)
    assert [row["n"] for row in json.loads(city.download("invoices"))] == list(range(2500))
    assert len(asked) == 3 and not any("ULICA" in columns or "PSČ" in columns for columns in asked)


@pytest.mark.parametrize("page", [{"features": []}, {"error": {"message": "busy"}}])
def test_incomplete_download_is_rejected(monkeypatch, page):
    serve(monkeypatch, lambda params: {"count": 5} if "returnCountOnly" in params else page)
    with pytest.raises(city.Rejected):
        city.download("orders")
