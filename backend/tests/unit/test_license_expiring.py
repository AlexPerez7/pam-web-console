"""Regla `license_expiring`: licencia por vencer a 30 y 15 días, y vencida."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.core.license_refresh import clear_expiration, set_manual_expiration
from app.domain.alerts import (
    RULE_LICENSE_EXPIRING,
    SEVERITY_CRITICAL,
    SEVERITY_WARNING,
    license_expiring_problems,
    severity_of,
    worsened,
)

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


def _problems(days: float | None, name: str = "Globex"):
    exp = None if days is None else NOW + timedelta(days=days)
    return license_expiring_problems([("globex", name, exp)], NOW)


def test_lejos_del_vencimiento_no_hay_problema():
    assert _problems(31) == []
    assert _problems(200) == []


def test_sin_fecha_no_hay_problema():
    assert _problems(None) == []


def test_fecha_de_relleno_del_lab_se_ignora():
    # la licencia de lab sale 1963: no es un vencimiento real
    lab = datetime(1963, 11, 24, 14, 31, 44)
    assert license_expiring_problems([("lab", "el MSP", lab)], NOW) == []


def test_a_30_dias_es_aviso():
    (p,) = _problems(29.5)
    assert p.rule == RULE_LICENSE_EXPIRING
    assert p.tenant_id == "globex" and p.detail["stage"] == 30
    assert p.severity == SEVERITY_WARNING
    assert "vence en 29 días" in p.summary and "Globex" in p.summary


def test_a_15_dias_es_critico():
    (p,) = _problems(14.2)
    assert p.detail["stage"] == 15 and p.severity == SEVERITY_CRITICAL


def test_vencida_es_etapa_cero_y_critica():
    (p,) = _problems(-3)
    assert p.detail["stage"] == 0 and p.severity == SEVERITY_CRITICAL
    assert "venció" in p.summary


def test_un_dia_en_singular():
    (p,) = _problems(1.5)
    assert "vence en 1 día " in p.summary


def test_cruzar_de_etapa_cuenta_como_empeorar():
    assert worsened({"stage": 30}, {"stage": 15})
    assert worsened({"stage": 15}, {"stage": 0})
    assert not worsened({"stage": 15}, {"stage": 15})
    assert not worsened({"stage": 15}, {"stage": 30})  # la renovó: no es empeorar


def test_severidad_sin_detalle_es_aviso():
    assert severity_of(RULE_LICENSE_EXPIRING, "licencia", {}) == SEVERITY_WARNING


def test_fecha_manual_marca_el_origen_y_no_deja_tabla_del_vault():
    t = SimpleNamespace(license_vault_types=[{"name": "x"}])
    set_manual_expiration(t, datetime(2027, 1, 4), "alex")  # type: ignore[arg-type]
    assert t.license_source == "manual"
    assert t.license_expiration == datetime(2027, 1, 4)
    assert t.license_vault_types is None
    assert t.license_captured_by == "alex" and t.license_captured_at is not None


def test_quitar_la_fecha_limpia_todo():
    t = SimpleNamespace()
    set_manual_expiration(t, datetime(2027, 1, 4), "alex")  # type: ignore[arg-type]
    clear_expiration(t)  # type: ignore[arg-type]
    assert t.license_expiration is None and t.license_source is None
    assert t.license_captured_at is None and t.license_captured_by is None
