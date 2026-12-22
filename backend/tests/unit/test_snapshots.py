"""Snapshots previos a operaciones destructivas: se guardan antes de tocar
CyberArk, se listan y se restauran. Ver
docs/specs/snapshot-antes-de-destructivas.md."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.snapshots import router as snapshots_router
from app.api.writes import router as writes_router
from app.core import security, snapshots, writeop
from app.core.deps import current_operator
from app.cyberark import Conflict, NotFound
from app.db import get_session
from app.models import Deployment, ObjectSnapshot, Operator, OperatorRole, RoleAssignment, Tenant

MEMBER = {
    "memberName": "PAM-Auditors",
    "memberType": "Group",
    "permissions": {"useAccounts": True, "retrieveAccounts": True, "listAccounts": True},
}
SAFE = {
    "safeName": "MiSafe",
    "safeUrlId": "MiSafe",
    "description": "safe de prueba",
    "managingCPM": "PasswordManager",
    "numberOfDaysRetention": 7,
    "olacEnabled": False,
}


class FakeClient:
    def __init__(self) -> None:
        self.members: list[dict[str, Any]] = [dict(MEMBER)]
        self.safe: dict[str, Any] | None = dict(SAFE)
        self.calls: list[tuple[str, Any]] = []

    async def safe_members(self, safe_id: str) -> list[dict[str, Any]]:
        return list(self.members)

    async def update_safe_member(self, safe_id: str, name: str, body: dict[str, Any]) -> dict:
        self.calls.append(("update", body))
        for m in self.members:
            if m["memberName"] == name:
                m["permissions"] = body["permissions"]
        return {"memberName": name}

    async def remove_safe_member(self, safe_id: str, name: str) -> None:
        self.calls.append(("remove", name))
        self.members = [m for m in self.members if m["memberName"] != name]

    async def add_safe_member(self, safe_id: str, body: dict[str, Any]) -> dict:
        self.calls.append(("add", body))
        if any(m["memberName"] == body["memberName"] for m in self.members):
            raise Conflict("ya existe")
        self.members.append(
            {
                "memberName": body["memberName"],
                "memberType": body["MemberType"],
                "permissions": body["permissions"],
            }
        )
        return {"memberName": body["memberName"]}

    async def get_safe(self, safe_id: str) -> dict[str, Any]:
        if self.safe is None:
            raise NotFound("no existe")
        return self.safe

    async def accounts_page(self, **_kw: Any) -> tuple[list, int]:
        return [], 0

    async def delete_safe(self, safe_id: str) -> None:
        self.calls.append(("delete_safe", safe_id))
        self.safe = None
        self.members = []

    async def create_safe(self, body: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("create_safe", body))
        self.safe = {"safeName": body["safeName"], "safeUrlId": body["safeName"]}
        return self.safe


@pytest_asyncio.fixture
async def env(session, monkeypatch):
    fake = FakeClient()

    @asynccontextmanager
    async def fake_tc(tenant_id: str, sess, *, access: str = "read"):
        yield (None, fake)

    monkeypatch.setattr(writeop, "tenant_client", fake_tc)

    async def incr(k: str, ttl: int) -> int:
        return 1

    async def no_cache(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(writeop.cache, "incr_with_ttl", incr)
    monkeypatch.setattr("app.api.writes.cache.delete", no_cache)
    monkeypatch.setattr("app.api.snapshots.cache.delete", no_cache)

    session.add(
        Tenant(
            id="lab",
            name="Lab",
            client="A",
            deployment=Deployment.privilege_cloud,
            pvwa_url="https://x",
            secret_ref="lab",
        )
    )
    operator_op = Operator(
        username="op", password_hash=security.hash_password("x"), role=OperatorRole.operator
    )
    approver_op = Operator(
        username="ap", password_hash=security.hash_password("x"), role=OperatorRole.approver
    )
    session.add_all([operator_op, approver_op])
    await session.flush()
    session.add_all(
        [
            RoleAssignment(operator_id=operator_op.id, tenant_id="lab", role=OperatorRole.operator),
            RoleAssignment(operator_id=approver_op.id, tenant_id="lab", role=OperatorRole.approver),
        ]
    )
    await session.flush()

    app = FastAPI()
    app.include_router(writes_router)
    app.include_router(snapshots_router)

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[current_operator] = lambda: approver_op
    return {
        "app": app,
        "client": TestClient(app),
        "fake": fake,
        "operator_op": operator_op,
        "session": session,
    }


def _remove(env, member="PAM-Auditors"):
    return env["client"].request(
        "DELETE",
        f"/tenants/lab/safes/MiSafe/members/{member}",
        json={"dry_run": False, "reason": "sale del equipo OPS-2", "confirm": member},
    )


def _restore(env, snap_id, *, dry_run=False, confirm="PAM-Auditors"):
    return env["client"].post(
        f"/tenants/lab/snapshots/{snap_id}/restore",
        json={"dry_run": dry_run, "reason": "me equivoqué al quitarlo", "confirm": confirm},
    )


def test_quitar_miembro_guarda_snapshot_y_se_restaura(env):
    r = _remove(env)
    assert r.status_code == 200
    snap_id = r.json()["snapshot_id"]
    assert env["fake"].members == []

    listing = env["client"].get("/tenants/lab/snapshots").json()["snapshots"]
    assert [(s["id"], s["kind"], s["target"]) for s in listing] == [
        (snap_id, "safe.member.remove", "MiSafe/PAM-Auditors")
    ]

    dry = _restore(env, snap_id, dry_run=True).json()
    assert dry["dry_run"] is True and dry["confirm_phrase"] == "PAM-Auditors"
    assert env["fake"].members == []  # el dry-run no toca CyberArk

    assert _restore(env, snap_id, confirm="otro").status_code == 422
    ok = _restore(env, snap_id)
    assert ok.status_code == 200
    assert [m["memberName"] for m in env["fake"].members] == ["PAM-Auditors"]
    assert env["fake"].members[0]["permissions"]["useAccounts"] is True

    # no se puede restaurar dos veces
    assert _restore(env, snap_id).status_code == 409


def test_restaurar_miembro_que_ya_existe_da_409(env):
    snap_id = _remove(env).json()["snapshot_id"]
    env["fake"].members.append(dict(MEMBER))  # alguien lo volvió a agregar
    assert _restore(env, snap_id).status_code == 409


def test_editar_miembro_guarda_permisos_viejos_y_se_revierte(env):
    r = env["client"].request(
        "PUT",
        "/tenants/lab/safes/MiSafe/members/PAM-Auditors",
        json={
            "changes": {"preset": "accounts_manager"},
            "dry_run": False,
            "reason": "ajuste de permisos OPS-1",
            "confirm": "PAM-Auditors",
        },
    )
    assert r.status_code == 200
    snap_id = r.json()["snapshot_id"]
    assert env["fake"].members[0]["permissions"].get("addAccounts") is True

    assert _restore(env, snap_id).status_code == 200
    perms = env["fake"].members[0]["permissions"]
    assert perms.get("addAccounts") is not True
    assert perms["useAccounts"] is True


def test_borrar_safe_guarda_configuracion_y_miembros_y_la_recrea(env):
    r = env["client"].request(
        "DELETE",
        "/tenants/lab/safes/MiSafe",
        json={"dry_run": False, "reason": "safe obsoleta OPS-3", "confirm": "MiSafe"},
    )
    assert r.status_code == 200
    snap_id = r.json()["snapshot_id"]
    assert env["fake"].safe is None

    ok = env["client"].post(
        f"/tenants/lab/snapshots/{snap_id}/restore",
        json={"dry_run": False, "reason": "se borró por error", "confirm": "MiSafe"},
    )
    assert ok.status_code == 200
    assert env["fake"].safe is not None
    created = next(b for c, b in env["fake"].calls if c == "create_safe")
    assert created["safeName"] == "MiSafe" and created["managingCPM"] == "PasswordManager"
    assert [m["memberName"] for m in env["fake"].members] == ["PAM-Auditors"]


def test_si_el_snapshot_falla_la_operacion_no_se_ejecuta(env, monkeypatch):
    async def boom(*_a: Any, **_k: Any):
        raise RuntimeError("db caída")

    monkeypatch.setattr(writeop.snapshots, "save_snapshot", boom)
    r = _remove(env)
    assert r.status_code == 500
    assert env["fake"].members != []  # CyberArk no se tocó
    assert not any(c == "remove" for c, _ in env["fake"].calls)


def test_dry_run_no_guarda_snapshot(env):
    r = env["client"].request(
        "DELETE",
        "/tenants/lab/safes/MiSafe/members/PAM-Auditors",
        json={"dry_run": True},
    )
    assert r.status_code == 200
    assert env["client"].get("/tenants/lab/snapshots").json()["snapshots"] == []


def test_operator_no_puede_restaurar(env):
    snap_id = _remove(env).json()["snapshot_id"]
    env["app"].dependency_overrides[current_operator] = lambda: env["operator_op"]
    assert _restore(env, snap_id).status_code == 403


def test_snapshot_de_otro_tenant_da_404(env):
    snap_id = _remove(env).json()["snapshot_id"]
    r = env["client"].post(
        f"/tenants/otro/snapshots/{snap_id}/restore",
        json={"dry_run": True},
    )
    assert r.status_code in (403, 404)


async def test_purge_expired(session):
    session.add(
        Tenant(
            id="lab",
            name="Lab",
            client="A",
            deployment=Deployment.privilege_cloud,
            pvwa_url="https://x",
            secret_ref="lab",
        )
    )
    await session.flush()
    now = datetime.now(UTC)
    for days in (-1, 5):
        session.add(
            ObjectSnapshot(
                tenant_id="lab",
                kind="safe.delete",
                target="S",
                payload={},
                operator="ap",
                reason="x" * 8,
                expires_at=now + timedelta(days=days),
            )
        )
    await session.commit()
    assert await snapshots.purge_expired(session, now=now) == 1
    left = await snapshots.list_snapshots(session, "lab")
    assert len(left) == 1
