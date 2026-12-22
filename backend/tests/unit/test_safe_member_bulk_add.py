"""safe.member.add.bulk — agregar el MISMO miembro a VARIAS safes. Ver
docs/specs/safe-member-bulk-add.md."""

from __future__ import annotations

from contextlib import asynccontextmanager

import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.api.writes as writes_mod
from app.api.writes import router as writes_router
from app.core import security, writeop
from app.core.deps import current_operator
from app.cyberark import Forbidden, NotFound
from app.db import get_session
from app.models import AuditLog, Deployment, Operator, OperatorRole, RoleAssignment, Tenant

REASON = "onboarding del grupo de auditoría, ticket OPS-9"
CHANGES = {"member_name": "PAM-Auditors", "member_type": "Group", "preset": "read_only"}


class FakeClient:
    def __init__(self) -> None:
        self.members: dict[str, list[dict]] = {
            "S1": [{"memberName": "otro"}],
            "S2": [{"memberName": "PAM-Auditors"}],  # ya es miembro
            "S3": [],
            "S4": [],
        }
        self.adds: list[tuple[str, dict]] = []
        self.forbidden: set[str] = set()

    async def safe_members(self, safe_id: str) -> list:
        if safe_id not in self.members:
            raise NotFound("safe no existe")
        return list(self.members[safe_id])

    async def add_safe_member(self, safe_id: str, body: dict) -> dict:
        if safe_id in self.forbidden:
            raise Forbidden("sin Manage Safe Members")
        self.adds.append((safe_id, body))
        return {"memberName": body["memberName"]}


@pytest_asyncio.fixture
async def env(session, monkeypatch):
    fake = FakeClient()

    @asynccontextmanager
    async def fake_tc(tenant_id: str, sess, *, access: str = "read"):
        yield (None, fake)

    monkeypatch.setattr(writeop, "tenant_client", fake_tc)
    monkeypatch.setattr(writes_mod, "tenant_client", fake_tc)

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
    viewer = Operator(
        username="vi", password_hash=security.hash_password("x"), role=OperatorRole.viewer
    )
    session.add_all([operator_op, viewer])
    await session.flush()
    session.add_all(
        [
            RoleAssignment(operator_id=operator_op.id, tenant_id="lab", role=OperatorRole.operator),
            RoleAssignment(operator_id=viewer.id, tenant_id="lab", role=OperatorRole.viewer),
        ]
    )
    await session.flush()

    app = FastAPI()
    app.include_router(writes_router)

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[current_operator] = lambda: operator_op
    return {
        "app": app,
        "client": TestClient(app),
        "fake": fake,
        "viewer": viewer,
        "session": session,
    }


PREVIEW = "/tenants/lab/safes/members/bulk-add/preview"
EXEC = "/tenants/lab/safes/members/bulk-add"


def _body(safe_ids, **extra):
    return {"safe_ids": safe_ids, "changes": CHANGES, **extra}


def test_preview_marca_las_que_ya_son_miembro(env):
    r = env["client"].post(PREVIEW, json=_body(["S1", "S2", "S3"]))
    assert r.status_code == 200
    body = r.json()
    assert (body["total"], body["valid"], body["invalid"]) == (3, 2, 1)
    rows = {row["safe_id"]: row for row in body["rows"]}
    assert rows["S2"]["ok"] is False and "ya es miembro" in rows["S2"]["error"]
    assert rows["S1"]["ok"] is True
    assert env["fake"].adds == []  # el preview nunca escribe


def test_preview_safe_inexistente_y_dedupe(env):
    r = env["client"].post(PREVIEW, json=_body(["S1", "S1", "NOPE"]))
    body = r.json()
    assert body["total"] == 2
    assert {row["safe_id"]: row["ok"] for row in body["rows"]} == {"S1": True, "NOPE": False}


def test_ejecucion_agrega_solo_a_las_validas_y_audita_por_safe(env):
    r = env["client"].post(
        EXEC, json=_body(["S1", "S2", "S3"], reason=REASON, confirm="PAM-Auditors")
    )
    assert r.status_code == 200
    out = r.json()
    assert [a["safe_id"] for a in out["added"]] == ["S1", "S3"]
    assert out["failed"] == [{"safe_id": "S2", "error": "ya es miembro"}]
    assert [sid for sid, _ in env["fake"].adds] == ["S1", "S3"]
    assert env["fake"].adds[0][1]["MemberType"] == "Group"


async def test_audit_una_fila_por_safe_mas_resumen(env):
    env["client"].post(EXEC, json=_body(["S1", "S3"], reason=REASON, confirm="PAM-Auditors"))
    rows = (await env["session"].execute(select(AuditLog))).scalars().all()
    por_safe = [r for r in rows if r.action == "safe.member.add"]
    resumen = [r for r in rows if r.action == "safe.member.add.bulk"]
    assert sorted(r.target for r in por_safe) == ["S1", "S3"]
    assert all(r.detail["bulk"] is True and r.detail["reason"] == REASON for r in por_safe)
    assert len(resumen) == 1 and resumen[0].detail["added"] == 2


def test_falla_parcial_no_aborta_el_lote(env):
    env["fake"].forbidden = {"S1"}
    r = env["client"].post(EXEC, json=_body(["S1", "S3"], reason=REASON, confirm="PAM-Auditors"))
    out = r.json()
    assert [a["safe_id"] for a in out["added"]] == ["S3"]
    assert out["failed"][0]["safe_id"] == "S1"


async def test_confirm_incorrecto_422_y_denied(env):
    r = env["client"].post(EXEC, json=_body(["S3"], reason=REASON, confirm="otro-nombre"))
    assert r.status_code == 422
    assert env["fake"].adds == []
    rows = (await env["session"].execute(select(AuditLog))).scalars().all()
    assert any(
        r.action == "safe.member.add.bulk"
        and r.result == "denied"
        and r.detail["reason"] == "confirm_mismatch"
        for r in rows
    )


def test_razon_corta_422(env):
    r = env["client"].post(EXEC, json=_body(["S3"], reason="corta", confirm="PAM-Auditors"))
    assert r.status_code == 422


def test_tope_por_lote_409(env, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "write_object_cap", 1)
    r = env["client"].post(PREVIEW, json=_body(["S1", "S3"]))
    assert r.status_code == 409
    r = env["client"].post(EXEC, json=_body(["S1", "S3"], reason=REASON, confirm="PAM-Auditors"))
    assert r.status_code == 409
    assert env["fake"].adds == []


def test_viewer_403(env):
    env["app"].dependency_overrides[current_operator] = lambda: env["viewer"]
    assert env["client"].post(PREVIEW, json=_body(["S3"])).status_code == 403
    r = env["client"].post(EXEC, json=_body(["S3"], reason=REASON, confirm="PAM-Auditors"))
    assert r.status_code == 403
