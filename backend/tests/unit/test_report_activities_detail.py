"""`account-activities-detail` -- funciones puras
(docs/specs/account-activities-detail.md)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.reports.account_activities_detail import (
    MODE_CONTAINS,
    MODE_WHOLE_WORD,
    compute_activities_detail,
    match_accounts,
    report,
)

ACCOUNTS = [
    {"id": "1", "name": "adm-br01", "address": "BR-SRV01", "safeName": "S1", "userName": "root"},
    {"id": "2", "name": "adm-bra", "address": "brasil-db", "safeName": "S1", "userName": "sa"},
    {"id": "3", "name": "adm-ar", "address": "ARG-SRV02", "safeName": "S2", "userName": "root"},
    {"id": "4", "name": "x", "address": "10.0.0.1", "safeName": "BR_Linux", "userName": "u"},
]


def _ids(rows: list[dict[str, Any]]) -> set[str]:
    return {r["id"] for r in rows}


def test_match_contiene():
    assert _ids(match_accounts(ACCOUNTS, ["BR"], mode=MODE_CONTAINS)) == {"1", "2", "4"}


def test_match_sigla_completa():
    # "brasil-db" y "adm-bra" no tienen BR como palabra entera; "BR_Linux" sí
    assert _ids(match_accounts(ACCOUNTS, ["BR"], mode=MODE_WHOLE_WORD)) == {"1", "4"}


def test_match_campos_y_varios_patrones():
    rows = match_accounts(ACCOUNTS, ["BR"], mode=MODE_WHOLE_WORD, fields={"address"})
    assert _ids(rows) == {"1"}
    rows = match_accounts(ACCOUNTS, ["ARG", "BR"], mode=MODE_WHOLE_WORD, fields={"address"})
    assert _ids(rows) == {"1", "3"}


def test_compute_filas_categorias_orden_y_periodo():
    activities = {
        "1": [
            {"Action": "PSM Connect", "Date": 300, "User": "ana", "Reason": "ticket 1"},
            {"Action": "Show Password", "Date": 200, "User": "luis"},
            {"Action": "CPM Change Password", "Date": 100, "User": "CPM"},
        ],
        "2": None,  # sin datos: no rompe
    }
    rows = compute_activities_detail(ACCOUNTS[:2], activities)
    # descendente; la fecha sale como texto en la zona pedida (UTC por defecto)
    assert [r["date"] for r in rows] == [
        "1970-01-01 00:05:00",
        "1970-01-01 00:03:20",
        "1970-01-01 00:01:40",
    ]
    assert [r["category"] for r in rows] == ["Conexión PSM", "Retiro de credencial", "Otro"]
    assert rows[0]["actor"] == "ana" and rows[0]["address"] == "BR-SRV01"

    rows = compute_activities_detail(ACCOUNTS[:2], activities, since_epoch=150, until_epoch=300)
    assert [r["date"] for r in rows] == [
        "1970-01-01 00:03:20"
    ]  # hasta es exclusivo (el endpoint suma 1 día)


def test_run_sin_patron_falla():
    with pytest.raises(ValueError, match="patrón"):
        asyncio.run(report.run(None, {"patron": " , "}))  # type: ignore[arg-type]


def test_run_fecha_invalida_falla():
    class _Client:
        async def list_accounts(self) -> list[dict[str, Any]]:
            return ACCOUNTS

    with pytest.raises(ValueError, match="AAAA-MM-DD"):
        asyncio.run(report.run(_Client(), {"patron": "BR", "desde": "26/11/2026"}))  # type: ignore[arg-type]


def test_match_por_plataforma():
    accounts = [
        {"id": "9", "name": "a", "address": "10.1.1.1", "platformId": "BR-WinDomain"},
        {"id": "8", "name": "b", "address": "10.1.1.2", "platformId": "WinDomain"},
    ]
    rows = match_accounts(accounts, ["BR"], mode=MODE_WHOLE_WORD)
    assert _ids(rows) == {"9"}
    rows = match_accounts(accounts, ["BR"], mode=MODE_WHOLE_WORD, fields={"address"})
    assert rows == []


def test_fecha_en_hora_local_y_sin_columna_tipo_cliente():
    from zoneinfo import ZoneInfo

    from app.reports.account_activities_detail import _columns

    tz = ZoneInfo("America/Santiago")
    acts = {"1": [{"Action": "PSM Connect", "Date": 1_700_000_000, "ClientType": "PSM"}]}
    rows = compute_activities_detail(ACCOUNTS[:1], acts, tz=tz)
    # 2023-11-14 22:13:20 UTC -> 19:13:20 en Santiago (UTC-3)
    assert rows[0]["date"] == "2023-11-14 19:13:20"
    assert "clientType" not in rows[0]
    cols = _columns(tz)
    assert cols[0].label == "Fecha y hora (America/Santiago)"
    assert all(c.key != "clientType" for c in cols)
