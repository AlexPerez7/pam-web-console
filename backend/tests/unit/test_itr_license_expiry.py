"""Vencimiento de la licencia en el reporte ITR (pestañas Resumen y Usuarios y
hallazgo cuando faltan 30 días o menos)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.itr.report_builder import license_expiry_view
from app.models import Tenant
from tests.unit.test_itr import FakeClient, env  # noqa: F401  (fixture)

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


async def _globex_licenses(self) -> dict:
    return {
        "optionalSummary": {"name": "License consumption", "used": "294", "total": "333"},
        "licensesData": [
            {
                "licencesElements": [
                    {"name": "Privileged External User", "used": "214", "total": "250"},
                    {"name": "Privileged Standard User", "used": "80", "total": "83"},
                ]
            }
        ],
    }


def _view(days: float):
    return license_expiry_view(NOW + timedelta(days=days), now=NOW)


def test_sin_fecha_o_fecha_de_relleno_no_hay_vista():
    assert license_expiry_view(None) is None
    assert license_expiry_view(datetime(1963, 11, 24, 14, 31, 44)) is None


def test_lejos_es_ok_con_los_dias_que_faltan():
    v = _view(135)
    assert v["cls"] == "ok" and v["days"] == 135 and v["text"] == "Faltan 135 días"


def test_a_30_dias_es_warn():
    v = _view(29.6)
    assert v["cls"] == "warn" and v["text"] == "Vence en 29 días"


def test_a_15_dias_es_crit_y_un_dia_va_en_singular():
    assert _view(14.5)["cls"] == "crit"
    assert _view(1.5)["text"] == "Vence en 1 día"


def test_vencida_es_crit():
    v = _view(-3.5)
    assert v["cls"] == "crit" and v["text"].startswith("Vencida hace")


def test_formato_de_fecha_dia_mes_anio():
    v = license_expiry_view(datetime(2027, 4, 1), now=NOW)
    assert v["date"] == "01-04-2027"


@pytest.mark.asyncio
async def test_el_reporte_muestra_el_vencimiento_si_el_tenant_lo_tiene(env, monkeypatch):  # noqa: F811
    t = await env["session"].get(Tenant, "lab")
    t.license_expiration = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=10)
    t.license_source = "manual"
    await env["session"].flush()
    # licencias reales de Globex (REST): la tabla de la sección sale de aquí
    monkeypatch.setattr(
        FakeClient,
        "get_license_report",
        _globex_licenses,
    )

    r = env["client"].post("/tenants/lab/reports/itr/export", json={})
    assert r.status_code == 200
    # sección propia: dice de qué licencia es, con la fecha y los días restantes
    assert 'id="licenseExpiryCard"' in r.text
    assert "licencia de CyberArk Privilege Cloud" in r.text
    assert "contratada con CyberArk para Cliente A" in r.text
    assert "Días restantes" in r.text
    # sin la tabla por tipo: ya la muestran las barras de Licencias
    assert "Disponibles" not in r.text
    # ya no se dice cómo se cargó la fecha
    assert "cargada a mano" not in r.text
    # a 10 días: además del dato, es un hallazgo crítico
    assert "La licencia de Privilege Cloud vence en" in r.text


@pytest.mark.asyncio
async def test_el_reporte_no_muestra_nada_si_no_hay_fecha(env):  # noqa: F811
    r = env["client"].post("/tenants/lab/reports/itr/export", json={})
    assert r.status_code == 200
    assert 'id="licenseExpiryCard"' not in r.text


@pytest.mark.asyncio
async def test_la_fecha_de_relleno_del_lab_no_aparece(env):  # noqa: F811
    t = await env["session"].get(Tenant, "lab")
    t.license_expiration = datetime(1963, 11, 24, 14, 31, 44)
    t.license_source = "vault"
    await env["session"].flush()

    r = env["client"].post("/tenants/lab/reports/itr/export", json={})
    assert r.status_code == 200
    assert 'id="licenseExpiryCard"' not in r.text
    assert "1963" not in r.text
