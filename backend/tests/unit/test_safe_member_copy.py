"""safe.member.copy — copiar las membresías directas de un usuario a otros.
Ver docs/specs/safe-member-copy.md (R1 a R12)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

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
from app.domain.safe_permissions import ALL_KEYS, PRESETS
from app.domain.safes import (
    COPY_STATUS_DIFFERENT,
    COPY_STATUS_EXPIRED,
    COPY_STATUS_OK,
    COPY_STATUS_SAME,
    build_member_copy_row,
    direct_memberships,
    explain_member_add_error,
)
from app.models import AuditLog, Deployment, Operator, OperatorRole, RoleAssignment, Tenant

REASON = "pedido del cliente, ticket OPS-123"
SOURCE = "jorigen@cliente.example"
T1 = {"member_name": "alice@cliente.example"}
T2 = {"member_name": "mallory@cliente.example"}

USE = dict(PRESETS["read_only"])
CUSTOM = {k: k in ("listAccounts", "retrieveAccounts") for k in ALL_KEYS}
ADMIN = dict(PRESETS["full"])


def _m(name: str, perms: dict[str, bool], **extra: Any) -> dict[str, Any]:
    return {"memberName": name, "permissions": dict(perms), **extra}


class FakeClient:
    def __init__(self) -> None:
        self.members: dict[str, list[dict[str, Any]]] = {
            "SAFE-A": [_m(SOURCE, USE)],
            "SAFE-B": [_m("JORIGEN@cliente.example", CUSTOM)],  # mayúsculas distintas
            "SAFE-C": [_m("PAM-Operadores", USE)],  # heredada por rol
            "SAFE-D": [_m("Auditoria", USE)],  # heredada por grupo
            "SAFE-E": [_m("otro", USE)],
        }
        self.adds: list[tuple[str, dict[str, Any]]] = []
        self.forbidden: set[str] = set()

    async def list_safes(self) -> list[dict[str, Any]]:
        return [{"safeUrlId": sid, "safeName": sid} for sid in self.members]

    async def safe_members(self, safe_id: str) -> list[dict[str, Any]]:
        if safe_id not in self.members:
            raise NotFound("safe no existe")
        return [dict(m) for m in self.members[safe_id]]

    async def list_users(self, search: str | None = None) -> list[dict[str, Any]]:
        return [{"username": SOURCE, "groupsMembership": [{"groupName": "Auditoria"}]}]

    async def identity_find_user(self, username: str) -> dict[str, Any] | None:
        return {"ID": "u1"}

    async def identity_user_roles(self, user_id: str) -> list[str]:
        return ["PAM-Operadores"]

    async def add_safe_member(self, safe_id: str, body: dict[str, Any]) -> dict[str, Any]:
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


PREVIEW = "/tenants/lab/safes/members/copy/preview"
EXEC = "/tenants/lab/safes/members/copy"


def _body(targets=(T1, T2), **extra):
    return {"source_member": SOURCE, "targets": list(targets), **extra}


def _exec(safe_ids, targets=(T1, T2), **extra):
    return _body(targets, safe_ids=safe_ids, reason=REASON, confirm=SOURCE, **extra)


# --- dominio ---------------------------------------------------------------- #


def test_direct_memberships_ignora_mayusculas_y_heredadas():
    fake = FakeClient()
    direct = direct_memberships(SOURCE, fake.members)
    assert sorted(direct) == ["SAFE-A", "SAFE-B"]


def test_row_mismos_permisos_y_distintos():
    src = _m(SOURCE, USE)
    same = build_member_copy_row(
        [src, _m("alice@cliente.example", USE)], src, T1, copy_expiration=False, now=0
    )
    assert same["status"] == COPY_STATUS_SAME and same["ok"] is False
    diff = build_member_copy_row(
        [src, _m("ALICE@cliente.example", CUSTOM)], src, T1, copy_expiration=False, now=0
    )
    assert diff["status"] == COPY_STATUS_DIFFERENT
    assert {d["field"] for d in diff["diff"]} == {"Use"}


def test_row_ok_copia_permisos_exactos_como_custom():
    src = _m(SOURCE, CUSTOM)
    row = build_member_copy_row([src], src, T1, copy_expiration=False, now=0)
    assert row["status"] == COPY_STATUS_OK and row["ok"] is True
    assert row["changes"]["preset"] == "custom"
    assert row["changes"]["permissions"] == CUSTOM


def test_row_vencimiento_solo_si_se_pide_y_vencido_invalido():
    src = _m(SOURCE, USE, membershipExpirationDate=1_000)
    sin = build_member_copy_row([src], src, T1, copy_expiration=False, now=5_000)
    assert sin["ok"] and "membership_expiration_date" not in sin["changes"]
    vencido = build_member_copy_row([src], src, T1, copy_expiration=True, now=5_000)
    assert vencido["status"] == COPY_STATUS_EXPIRED
    vigente = build_member_copy_row([src], src, T1, copy_expiration=True, now=500)
    assert vigente["ok"] and vigente["changes"]["membership_expiration_date"] == 1_000


# --- preview ---------------------------------------------------------------- #


def test_preview_pares_y_heredadas(env):
    r = env["client"].post(PREVIEW, json=_body())
    assert r.status_code == 200
    body = r.json()
    # R1: 2 safes directas por 2 destinos
    assert body["total"] == 4 and body["valid"] == 4
    assert {(row["safe_id"], row["target"]) for row in body["rows"]} == {
        ("SAFE-A", "alice@cliente.example"),
        ("SAFE-A", "mallory@cliente.example"),
        ("SAFE-B", "alice@cliente.example"),
        ("SAFE-B", "mallory@cliente.example"),
    }
    # R3: heredadas listadas aparte, no en los pares
    vias = {row["safe_id"]: row["via"] for row in body["inherited"]}
    assert vias == {"SAFE-C": ["Rol de Identity: PAM-Operadores"], "SAFE-D": ["Grupo: Auditoria"]}
    assert body["over_cap"] is False
    assert env["fake"].adds == []


def test_preview_destino_ya_miembro(env):
    env["fake"].members["SAFE-A"].append(_m("alice@cliente.example", USE))
    env["fake"].members["SAFE-B"].append(_m("alice@cliente.example", USE))
    body = env["client"].post(PREVIEW, json=_body(targets=[T1])).json()
    status = {row["safe_id"]: row["status"] for row in body["rows"]}
    assert status == {"SAFE-A": COPY_STATUS_SAME, "SAFE-B": COPY_STATUS_DIFFERENT}
    assert body["valid"] == 0 and body["skipped"] == 2


def test_preview_filtra_safe_ids(env):
    body = env["client"].post(PREVIEW, json=_body(safe_ids=["SAFE-B", "SAFE-E"])).json()
    assert {row["safe_id"] for row in body["rows"]} == {"SAFE-B"}


def test_preview_aviso_admin(env):
    env["fake"].members["SAFE-A"] = [_m(SOURCE, ADMIN)]
    body = env["client"].post(PREVIEW, json=_body(targets=[T1])).json()
    assert any("SAFE-A" in w and "manageSafe" in w for w in body["warnings"])


def test_preview_origen_sin_membresias_directas(env):
    env["fake"].members = {"SAFE-C": [_m("PAM-Operadores", USE)]}
    body = env["client"].post(PREVIEW, json=_body()).json()
    assert body["total"] == 0 and body["rows"] == []
    assert [row["safe_id"] for row in body["inherited"]] == ["SAFE-C"]


def test_preview_avisa_tope_sin_fallar(env, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "member_copy_cap", 3)
    body = env["client"].post(PREVIEW, json=_body()).json()
    assert body["over_cap"] is True and body["cap"] == 3


async def test_preview_audita(env):
    env["client"].post(PREVIEW, json=_body())
    rows = (await env["session"].execute(select(AuditLog))).scalars().all()
    prev = [r for r in rows if r.action == "safe.member.copy.preview"]
    assert len(prev) == 1 and prev[0].detail["pairs"] == 4


def test_origen_igual_a_destino_422(env):
    r = env["client"].post(
        PREVIEW, json=_body(targets=[{"member_name": "JOrigen@cliente.example"}])
    )
    assert r.status_code == 422
    r = env["client"].post(EXEC, json=_exec(["SAFE-A"], targets=[{"member_name": SOURCE}]))
    assert r.status_code == 422
    assert env["fake"].adds == []


# --- ejecución -------------------------------------------------------------- #


async def test_ejecucion_copia_permisos_exactos_y_audita(env):
    r = env["client"].post(EXEC, json=_exec(["SAFE-A", "SAFE-B"]))
    assert r.status_code == 200
    out = r.json()
    assert len(out["added"]) == 4 and out["failed"] == [] and out["skipped"] == []
    by_pair = {(sid, b["memberName"]): b for sid, b in env["fake"].adds}
    assert by_pair[("SAFE-B", "mallory@cliente.example")]["permissions"] == CUSTOM
    assert by_pair[("SAFE-A", "alice@cliente.example")]["permissions"]["useAccounts"] is True

    rows = (await env["session"].execute(select(AuditLog))).scalars().all()
    por_par = [r for r in rows if r.action == "safe.member.add"]
    resumen = [r for r in rows if r.action == "safe.member.copy"]
    assert len(por_par) == 4
    assert all(r.detail["copy"] is True and r.detail["source_member"] == SOURCE for r in por_par)
    assert len(resumen) == 1 and resumen[0].detail["added"] == 4


def test_ejecucion_saltea_destinos_que_ya_son_miembros(env):
    env["fake"].members["SAFE-A"].append(_m("alice@cliente.example", CUSTOM))
    out = env["client"].post(EXEC, json=_exec(["SAFE-A"])).json()
    assert [a["target"] for a in out["added"]] == ["mallory@cliente.example"]
    assert out["skipped"][0]["target"] == "alice@cliente.example"
    assert "otros permisos" in out["skipped"][0]["reason"]


def test_falla_parcial_no_aborta_el_lote(env):
    env["fake"].forbidden = {"SAFE-A"}
    out = env["client"].post(EXEC, json=_exec(["SAFE-A", "SAFE-B"])).json()
    assert {a["safe_id"] for a in out["added"]} == {"SAFE-B"}
    assert {f["safe_id"] for f in out["failed"]} == {"SAFE-A"} and len(out["failed"]) == 2


def test_explain_member_add_error():
    sfws11 = 'POST /API/Safes/S/Members -> 403: {"ErrorCode":"SFWS0011"}'
    assert "Manage Safe Members" in explain_member_add_error(sfws11)
    assert sfws11 in explain_member_add_error(sfws11)  # conserva el original
    sfws22 = 'POST /API/Safes/S/Members -> 403: {"ErrorCode":"SFWS0022"}'
    assert "rol de Privilege Cloud" in explain_member_add_error(sfws22)
    assert "Buscar en" in explain_member_add_error("POST /API/Safes/S/Members -> 404")
    assert explain_member_add_error("otro error") == "otro error"


def test_falla_explica_el_error_de_cyberark(env):
    env["fake"].forbidden = {"SAFE-A"}  # Forbidden("sin Manage Safe Members"): sin código
    out = env["client"].post(EXEC, json=_exec(["SAFE-A"], targets=[T1])).json()
    assert out["failed"][0]["error"] == "sin Manage Safe Members"


def test_origen_deja_de_ser_miembro_entre_preview_y_ejecucion(env):
    env["fake"].members["SAFE-A"] = [_m("otro", USE)]
    out = env["client"].post(EXEC, json=_exec(["SAFE-A", "SAFE-B"])).json()
    assert {a["safe_id"] for a in out["added"]} == {"SAFE-B"}
    assert all("ya no es miembro" in f["error"] for f in out["failed"])


async def test_confirm_incorrecto_422_y_denied(env):
    body = _exec(["SAFE-A"])
    body["confirm"] = "otro"
    r = env["client"].post(EXEC, json=body)
    assert r.status_code == 422
    assert env["fake"].adds == []
    rows = (await env["session"].execute(select(AuditLog))).scalars().all()
    assert any(
        r.action == "safe.member.copy"
        and r.result == "denied"
        and r.detail["reason"] == "confirm_mismatch"
        for r in rows
    )


def test_razon_corta_422(env):
    body = _exec(["SAFE-A"])
    body["reason"] = "corta"
    assert env["client"].post(EXEC, json=body).status_code == 422


def test_tope_sobre_pares_409(env, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "member_copy_cap", 3)
    r = env["client"].post(EXEC, json=_exec(["SAFE-A", "SAFE-B"]))  # 4 pares
    assert r.status_code == 409
    assert env["fake"].adds == []
    r = env["client"].post(EXEC, json=_exec(["SAFE-A"]))  # 2 pares
    assert r.status_code == 200


def test_viewer_403(env):
    env["app"].dependency_overrides[current_operator] = lambda: env["viewer"]
    assert env["client"].post(PREVIEW, json=_body()).status_code == 403
    assert env["client"].post(EXEC, json=_exec(["SAFE-A"])).status_code == 403
