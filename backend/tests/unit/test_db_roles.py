from __future__ import annotations

import pytest

from app.db_roles import APP_ROLE, build_statements

PASSWORD = "a" * 64


def test_audit_log_queda_sin_update_delete_ni_truncate():
    sql = " ".join(build_statements(PASSWORD))
    assert (
        f"REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON audit_log FROM {APP_ROLE}" in sql
    )


def test_el_revoke_de_audit_log_va_despues_del_grant_general():
    stmts = build_statements(PASSWORD)
    grant = next(i for i, s in enumerate(stmts) if "ON ALL TABLES" in s)
    revoke = next(i for i, s in enumerate(stmts) if "ON audit_log" in s)
    assert revoke > grant


def test_el_rol_no_es_superusuario_ni_crea_roles():
    sql = " ".join(build_statements(PASSWORD))
    assert "NOSUPERUSER NOCREATEDB NOCREATEROLE" in sql


@pytest.mark.parametrize(
    "bad", ["", "corta", "con espacio " + "a" * 20, "x'; DROP TABLE audit_log; --" + "a" * 20]
)
def test_password_invalida_se_rechaza(bad):
    with pytest.raises(ValueError):
        build_statements(bad)
