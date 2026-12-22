"""manage.py audit-tenant-credential — auditoría del alta y del cambio de la
credencial de un tenant hecha por `infra/cambiar-credencial-tenant.py`
(principio 2 de CLAUDE.md: todo se audita, sin guardar nunca la contraseña)."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import manage
from app.models import AuditLog, Base, Deployment, OperatorRole, Tenant

ACTOR = ("aperez", OperatorRole.platform_admin.value)


@pytest.fixture
def db(tmp_path, monkeypatch):
    """SQLite en archivo: las funciones de manage.py cierran el pool al
    terminar, y una base in-memory se perdería."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'pam.db'}")
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async def _schema() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with maker() as s:
            s.add(
                Tenant(
                    id="nuevo",
                    name="Nuevo",
                    client="N",
                    deployment=Deployment.privilege_cloud,
                    pvwa_url="https://x",
                    secret_ref="nuevo",
                )
            )
            await s.commit()
        await engine.dispose()

    asyncio.run(_schema())
    monkeypatch.setattr(manage, "engine", engine)
    monkeypatch.setattr(manage, "SessionLocal", maker)

    def audit_rows() -> list[AuditLog]:
        async def _rows() -> list[AuditLog]:
            async with maker() as s:
                return list((await s.execute(select(AuditLog))).scalars())

        try:
            return asyncio.run(_rows())
        finally:
            asyncio.run(engine.dispose())

    return audit_rows


def test_alta_exitosa_queda_como_create_sin_usuario_anterior(db):
    asyncio.run(manage._audit_tenant_credential("nuevo", "alta", "", "svc-nuevo", ACTOR))
    (row,) = db()
    assert row.action == "secrets.tenant_credential.create"
    assert row.result == "ok"
    assert row.operator == "aperez"
    assert row.tenant_id == "nuevo"
    assert row.detail["client_id_nuevo"] == "svc-nuevo"
    assert row.detail["login_verificado"] is True
    assert "client_id_anterior" not in row.detail
    assert row.detail["via"].endswith("--alta")


def test_alta_rechazada_queda_como_error(db):
    asyncio.run(manage._audit_tenant_credential("nuevo", "alta-rechazado", "", "svc-nuevo", ACTOR))
    (row,) = db()
    assert row.action == "secrets.tenant_credential.create"
    assert row.result == "error"
    assert row.detail["login_verificado"] is False


def test_el_cambio_de_una_credencial_existente_sigue_igual(db):
    asyncio.run(manage._audit_tenant_credential("nuevo", "ok", "viejo", "svc-nuevo", ACTOR))
    (row,) = db()
    assert row.action == "secrets.tenant_credential.update"
    assert row.result == "ok"
    assert row.detail["client_id_anterior"] == "viejo"
    assert row.detail["via"] == "infra/cambiar-credencial-tenant.py"


def test_nunca_se_guarda_una_contrasena(db):
    asyncio.run(manage._audit_tenant_credential("nuevo", "alta", "", "svc-nuevo", ACTOR))
    (row,) = db()
    assert not any("secret" in k or "pass" in k for k in row.detail)


def test_tenant_inexistente_no_audita_nada(db):
    with pytest.raises(SystemExit):
        asyncio.run(manage._audit_tenant_credential("no-existe", "alta", "", "svc", ACTOR))
    assert db() == []


def test_alta_exige_el_tenant_registrado(db):
    asyncio.run(manage._require_tenant_registered("nuevo"))  # no lanza
    with pytest.raises(SystemExit) as e:
        asyncio.run(manage._require_tenant_registered("no-existe"))
    assert e.value.code == 1


def test_test_alert_acepta_exactamente_los_tipos_que_existen_como_muestra():
    # Un tipo de `sample_messages` que no esté en el CLI (o al revés) hace que
    # `manage.py test-alert <tipo>` lo rechace aunque exista.
    from app.jobs.alerts import sample_messages

    assert len(sample_messages("all")) == len(manage.TEST_ALERT_KINDS)
    for kind in manage.TEST_ALERT_KINDS:
        assert len(sample_messages(kind)) == 1, kind


def _miembro(nombre, **permisos):
    return {"memberName": nombre, "permissions": permisos}


def test_resumen_de_permisos_cuenta_solo_las_safes_donde_es_miembro():
    safes = [
        [
            _miembro("svc@t", retrieveAccounts=True, deleteAccounts=False),
            _miembro("otro", addAccounts=True),
        ],
        [_miembro("SVC@T", retrieveAccounts=True, deleteAccounts=True)],
        [_miembro("otro", retrieveAccounts=True)],
        [],
    ]
    miembro_de, concedidos = manage._summarize_service_user_permissions(safes, {"svc@t"})
    assert miembro_de == 2
    assert concedidos == {"retrieveAccounts": 2, "deleteAccounts": 1}


def test_resumen_de_permisos_une_miembro_directo_y_por_nombre_corto():
    safes = [[_miembro("svc", listAccounts=True), _miembro("svc@t", useAccounts=True)]]
    miembro_de, concedidos = manage._summarize_service_user_permissions(safes, {"svc@t", "svc"})
    assert miembro_de == 1
    assert concedidos == {"listAccounts": 1, "useAccounts": 1}


def test_check_tenant_permissions_deja_auditoria_aunque_falle(db, monkeypatch):
    from fastapi import HTTPException

    from app.core import tenants as tenants_mod

    class _Falla:
        async def __aenter__(self):
            raise HTTPException(status_code=502, detail="auth contra CyberArk falló: x")

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(tenants_mod, "tenant_client", lambda tid, s, **kw: _Falla())
    with pytest.raises(SystemExit) as e:
        asyncio.run(manage._check_tenant_permissions("nuevo", ACTOR))
    assert e.value.code == 1
    (row,) = db()
    assert row.action == "tenant.permissions.check"
    assert row.result == "error"
    assert row.tenant_id == "nuevo"
    assert "falló" in row.detail["error"]


def test_resumen_de_permisos_cuenta_el_acceso_por_rol_de_identity():
    safes = [
        [_miembro("Privilege Cloud Administrators", retrieveAccounts=True)],
        [_miembro("otro")],
    ]
    miembro_de, concedidos = manage._summarize_service_user_permissions(
        safes, {"svc@t", "privilege cloud administrators"}
    )
    assert miembro_de == 1
    assert concedidos == {"retrieveAccounts": 1}


def test_permisos_de_mas_de_una_cuenta_de_lectura():
    granted = {"listAccounts": 5, "viewAuditLog": 5, "deleteAccounts": 3, "retrieveAccounts": 3}
    perms, roles = manage._excess_read_permissions(
        granted, ["System Administrator", "global auditor", "Privilege Cloud Reports"]
    )
    assert perms == ["deleteAccounts", "retrieveAccounts"]
    assert roles == ["System Administrator"]


def test_cuenta_de_lectura_limpia_no_tiene_permisos_de_mas():
    granted = {"listAccounts": 5, "viewAuditLog": 5, "viewSafeMembers": 5}
    assert manage._excess_read_permissions(granted, ["Privilege Cloud Reports"]) == ([], [])
