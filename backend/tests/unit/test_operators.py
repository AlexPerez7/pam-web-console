"""PATCH /operators/{id}: editar username/display_name/email de un
operador (antes sólo se podía cambiar rol y estado)."""

from __future__ import annotations

import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.operators import router as operators_router
from app.core import security
from app.core.deps import current_operator
from app.db import get_session
from app.models import Operator, OperatorRole


@pytest_asyncio.fixture
async def env(session):
    admin = Operator(
        username="admin",
        password_hash=security.hash_password("x"),
        role=OperatorRole.platform_admin,
    )
    other = Operator(
        username="alice", password_hash=security.hash_password("x"), role=OperatorRole.viewer
    )
    taken = Operator(
        username="bob", password_hash=security.hash_password("x"), role=OperatorRole.viewer
    )
    session.add_all([admin, other, taken])
    await session.flush()

    app = FastAPI()
    app.include_router(operators_router)

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[current_operator] = lambda: admin
    return {
        "client": TestClient(app),
        "admin": admin,
        "other": other,
        "taken": taken,
        "session": session,
    }


def test_patch_username_ok(env):
    r = env["client"].patch(f"/operators/{env['other'].id}", json={"username": "alice2"})
    assert r.status_code == 200
    assert r.json()["username"] == "alice2"


def test_patch_username_duplicado_409(env):
    r = env["client"].patch(f"/operators/{env['other'].id}", json={"username": "bob"})
    assert r.status_code == 409


def test_patch_username_vacio_400(env):
    r = env["client"].patch(f"/operators/{env['other'].id}", json={"username": "   "})
    assert r.status_code == 400


def test_patch_username_sin_cambios_no_rompe(env):
    r = env["client"].patch(f"/operators/{env['other'].id}", json={"username": "alice"})
    assert r.status_code == 200
    assert r.json()["username"] == "alice"


def test_patch_display_name_y_email(env):
    r = env["client"].patch(
        f"/operators/{env['other'].id}",
        json={"display_name": "Alice Smith", "email": "alice@example.com"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["display_name"] == "Alice Smith"
    assert body["email"] == "alice@example.com"
    assert body["username"] == "alice"  # sin tocar


async def test_patch_username_auditado(env, session):
    from sqlalchemy import select

    from app.models import AuditLog

    env["client"].patch(f"/operators/{env['other'].id}", json={"username": "alice2"})
    rows = (
        (await session.execute(select(AuditLog).where(AuditLog.action == "operator.update")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].detail["username"] == {"from": "alice", "to": "alice2"}


async def _super(env):
    s = Operator(
        username="dueno", password_hash=security.hash_password("x"), role=OperatorRole.super_admin
    )
    env["session"].add(s)
    await env["session"].flush()
    return s


async def test_platform_admin_no_toca_a_un_super_admin(env):
    s = await _super(env)
    c = env["client"]
    assert c.patch(f"/operators/{s.id}", json={"is_active": False}).status_code == 403
    assert c.patch(f"/operators/{s.id}", json={"role": "viewer"}).status_code == 403
    assert (
        c.post(
            f"/operators/{s.id}/reset-password", json={"new_password": "Xx1!aaaaaaaaaa"}
        ).status_code
        == 403
    )
    assert c.post(f"/operators/{s.id}/reset-totp").status_code == 403
    assert c.put(f"/operators/{s.id}/assignments", json={"assignments": []}).status_code == 403


async def test_platform_admin_no_asigna_super_admin(env):
    c = env["client"]
    assert c.patch(f"/operators/{env['other'].id}", json={"role": "super_admin"}).status_code == 403
    r = c.post(
        "/operators", json={"username": "x", "password": "Xx1!aaaaaaaaaa", "role": "super_admin"}
    )
    assert r.status_code == 403


async def test_super_admin_si_gestiona_a_otro_super_admin(env):
    s = await _super(env)
    env["client"].app.dependency_overrides[current_operator] = lambda: s
    r = env["client"].patch(f"/operators/{env['other'].id}", json={"role": "super_admin"})
    assert r.status_code == 200


async def test_reset_password_corta_las_sesiones_vigentes(env):
    other = env["other"]
    antes = other.token_version
    r = env["client"].post(
        f"/operators/{other.id}/reset-password", json={"new_password": "Xx1!aaaaaaaaaa"}
    )
    assert r.status_code == 200
    await env["session"].refresh(other)
    assert other.token_version == antes + 1


async def test_username_confundible_se_rechaza(env):
    c = env["client"]
    base = {"password": "Xx1!aaaaaaaaaa", "role": "viewer"}
    c.post("/operators", json={**base, "username": "maria"})
    # mayúsculas, ancho cero y cirílico (U+0430) no pasan
    assert c.post("/operators", json={**base, "username": "Maria"}).status_code == 409
    assert (
        c.post("/operators", json={**base, "username": "mar" + chr(0x200B) + "ia"}).status_code
        == 400
    )
    assert (
        c.post("/operators", json={**base, "username": "m" + chr(0x430) + "ria"}).status_code == 400
    )
    r = c.patch(f"/operators/{env['other'].id}", json={"username": "MARIA"})
    assert r.status_code == 409


# --- DELETE /operators/{id} -------------------------------------------- #


def _desactivar(env, op):
    r = env["client"].patch(f"/operators/{op.id}", json={"is_active": False})
    assert r.status_code == 200


def test_delete_exige_operador_desactivado(env):
    r = env["client"].delete(f"/operators/{env['other'].id}", params={"confirm": "alice"})
    assert r.status_code == 409
    assert "desactive" in r.json()["detail"]


def test_delete_exige_confirmar_el_usuario(env):
    _desactivar(env, env["other"])
    c = env["client"]
    assert c.delete(f"/operators/{env['other'].id}").status_code == 400
    assert c.delete(f"/operators/{env['other'].id}", params={"confirm": "bob"}).status_code == 400
    assert c.delete(f"/operators/{env['other'].id}", params={"confirm": "ALICE"}).status_code == 400


def test_delete_no_permite_borrar_la_propia_cuenta(env):
    r = env["client"].delete(f"/operators/{env['admin'].id}", params={"confirm": "admin"})
    assert r.status_code == 400


def test_delete_404_si_no_existe(env):
    r = env["client"].delete("/operators/99999", params={"confirm": "x"})
    assert r.status_code == 404


async def test_platform_admin_no_elimina_a_un_super_admin(env):
    s = await _super(env)
    s.is_active = False
    r = env["client"].delete(f"/operators/{s.id}", params={"confirm": "dueno"})
    assert r.status_code == 403


async def test_delete_ok_limpia_accesos_audita_y_conserva_aprobaciones(env, session):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.models import ApprovalRequest, AuditLog, RoleAssignment, Tenant

    other = env["other"]
    session.add(
        Tenant(
            id="t1",
            name="T1",
            client="T1",
            deployment="privilege_cloud",
            pvwa_url="https://x",
            secret_ref="t1",
        )
    )
    await session.flush()
    session.add(RoleAssignment(operator_id=other.id, tenant_id="t1", role=OperatorRole.operator))
    now = datetime.now(UTC)

    def _req(rid: str, status: str) -> ApprovalRequest:
        return ApprovalRequest(
            id=rid,
            tenant_id="t1",
            feature="safe.delete",
            target="S",
            method="DELETE",
            path="/x",
            changes_json={},
            body_json={},
            plan_digest="x",
            diff_json=[],
            warnings_json=[],
            requested_by_id=other.id,
            requested_by="alice",
            request_reason="m",
            status=status,
            created_at=now,
            expires_at=now + timedelta(hours=1),
        )

    session.add_all([_req("a" * 32, "pending"), _req("b" * 32, "approved")])
    await session.flush()
    other_id = other.id

    _desactivar(env, other)
    r = env["client"].delete(f"/operators/{other_id}", params={"confirm": "alice"})
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "username": "alice"}

    session.expire_all()
    assert await session.get(Operator, other_id) is None
    asign = (
        (
            await session.execute(
                select(RoleAssignment).where(RoleAssignment.operator_id == other_id)
            )
        )
        .scalars()
        .all()
    )
    assert asign == []

    # la pendiente se cancela y el historial se conserva con el nombre
    reqs = {x.id: x for x in (await session.execute(select(ApprovalRequest))).scalars().all()}
    assert reqs["a" * 32].status == "cancelled"
    assert reqs["b" * 32].status == "approved"
    assert all(x.requested_by_id is None and x.requested_by == "alice" for x in reqs.values())

    row = (
        await session.execute(select(AuditLog).where(AuditLog.action == "operator.delete"))
    ).scalar_one()
    assert row.target == "alice"
    assert row.operator == "admin"
    assert row.detail["assignments"] == {"t1": "operator"}
    assert row.detail["approvals_cancelled"] == 1


async def test_username_eliminado_queda_reservado_si_tiene_historial(env, session):
    from app.core import audit

    other = env["other"]
    await audit.record(
        session, operator="alice", role="viewer", action="tenant.list", result="ok", target="-"
    )
    _desactivar(env, other)
    assert (
        env["client"].delete(f"/operators/{other.id}", params={"confirm": "alice"}).status_code
        == 200
    )
    r = env["client"].post(
        "/operators", json={"username": "Alice", "password": "Xx1!aaaaaaaaaa", "role": "viewer"}
    )
    assert r.status_code == 409
    assert "historial" in r.json()["detail"]
    # renombrar a un nombre con historial tampoco
    r = env["client"].patch(f"/operators/{env['taken'].id}", json={"username": "alice"})
    assert r.status_code == 409


def test_username_sin_historial_se_puede_reutilizar_tras_eliminar(env):
    _desactivar(env, env["other"])
    c = env["client"]
    assert c.delete(f"/operators/{env['other'].id}", params={"confirm": "alice"}).status_code == 200
    r = c.post(
        "/operators", json={"username": "alice", "password": "Xx1!aaaaaaaaaa", "role": "viewer"}
    )
    assert r.status_code == 201
