"""Credenciales de lectura y escritura separadas por tenant
(docs/specs/service-accounts-lectura-escritura.md)."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.core.tenants as tenants_mod
from app.api.writes import router as writes_router
from app.core import audit, security, writeop
from app.core.context import credential_var
from app.core.deps import current_operator
from app.core.secrets import SecretStoreError
from app.core.tenants import credential_for, has_write_credential, tenant_client
from app.cyberark.auth import AuthError
from app.db import get_session
from app.models import AuditLog, Deployment, Operator, OperatorRole, RoleAssignment, Tenant

SEPARADAS = {
    "client_id": "ro@t",
    "client_secret": "ro-secret",
    "write": {"client_id": "rw@t", "client_secret": "rw-secret"},
}
UNICA = {"client_id": "uno@t", "client_secret": "uno-secret"}


# --- credential_for -------------------------------------------------------- #


def test_sin_bloque_write_las_dos_usan_la_raiz():
    assert credential_for(UNICA, "read") is UNICA
    assert credential_for(UNICA, "write") is UNICA
    assert has_write_credential(UNICA) is False


def test_con_bloque_write_cada_una_usa_la_suya():
    assert credential_for(SEPARADAS, "read")["client_id"] == "ro@t"
    w = credential_for(SEPARADAS, "write")
    assert w == {"client_id": "rw@t", "client_secret": "rw-secret"}
    assert has_write_credential(SEPARADAS) is True


def test_lectura_nunca_devuelve_la_de_escritura():
    assert "write" not in credential_for(SEPARADAS, "read") or (
        credential_for(SEPARADAS, "read")["client_id"] == "ro@t"
    )
    assert credential_for(SEPARADAS, "read")["client_secret"] == "ro-secret"


def test_bloque_write_incompleto_es_error_sin_caer_a_lectura():
    roto = {**UNICA, "write": {"client_id": "rw@t"}}
    with pytest.raises(SecretStoreError):
        credential_for(roto, "write")


def test_access_invalido():
    with pytest.raises(ValueError):
        credential_for(UNICA, "admin")  # type: ignore[arg-type]


# --- tenant_client --------------------------------------------------------- #


class _FakeClient:
    def __init__(self, credential: dict[str, Any], fail_auth: bool = False) -> None:
        self.credential = credential
        self.fail_auth = fail_auth
        self.closed = False

    async def authenticate(self) -> None:
        if self.fail_auth:
            raise AuthError("suspendido")

    async def close(self) -> None:
        self.closed = True


@pytest_asyncio.fixture
async def tenant_env(session, monkeypatch):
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
    built: list[_FakeClient] = []
    state = {"secret": SEPARADAS, "fail": set()}

    def fake_build(tenant, credential, **kw):
        c = _FakeClient(dict(credential), fail_auth=credential["client_id"] in state["fail"])
        built.append(c)
        return c

    monkeypatch.setattr(tenants_mod, "build_client", fake_build)
    monkeypatch.setattr(tenants_mod, "get_secret", lambda ref: state["secret"])
    return {"session": session, "built": built, "state": state}


async def test_tenant_client_lectura_por_defecto(tenant_env):
    async with tenant_client("lab", tenant_env["session"]) as (_, client):
        assert client.credential["client_id"] == "ro@t"
    assert credential_var.get() == "read"


async def test_tenant_client_escritura_usa_la_cuenta_de_escritura(tenant_env):
    async with tenant_client("lab", tenant_env["session"], access="write") as (_, client):
        assert client.credential["client_id"] == "rw@t"
    assert credential_var.get() == "write"


async def test_escritura_sin_fallback_si_no_autentica(tenant_env):
    tenant_env["state"]["fail"].add("rw@t")
    with pytest.raises(HTTPException) as e:
        async with tenant_client("lab", tenant_env["session"], access="write"):
            pass
    assert e.value.status_code == 502
    # se intentó una sola vez, con la de escritura: no se cayó a la de lectura
    assert [c.credential["client_id"] for c in tenant_env["built"]] == ["rw@t"]


async def test_tenant_sin_migrar_no_deja_rastro_de_credencial(tenant_env):
    tenant_env["state"]["secret"] = UNICA
    async with tenant_client("lab", tenant_env["session"], access="write") as (_, client):
        assert client.credential["client_id"] == "uno@t"
    assert credential_var.get() is None


async def test_open_write_client_reutiliza_el_de_lectura_con_cuenta_unica(tenant_env):
    from contextlib import AsyncExitStack

    tenant_env["state"]["secret"] = UNICA
    async with (
        AsyncExitStack() as stack,
        tenant_client("lab", tenant_env["session"]) as (_, read),
    ):
        w = await tenants_mod.open_write_client(stack, "lab", tenant_env["session"], read)
        assert w is read
    assert len(tenant_env["built"]) == 1


async def test_audit_registra_la_credencial_usada(tenant_env):
    session = tenant_env["session"]
    async with tenant_client("lab", session, access="write"):
        pass
    await audit.record(
        session, operator="op", role="operator", action="x.y", result="ok", tenant_id="lab"
    )
    row = (await session.execute(select(AuditLog).where(AuditLog.action == "x.y"))).scalar_one()
    assert row.detail["credential"] == "write"


# --- run_write: el dry-run no toca la credencial de escritura --------------- #


class _Account:
    async def get_account(self, account_id: str) -> dict:
        return {"id": account_id, "secretManagement": {"automaticManagementEnabled": True}}


@pytest_asyncio.fixture
async def write_env(tenant_env, session, monkeypatch):
    calls: list[tuple[str, str]] = []  # (método, client_id de la cuenta usada)

    class Recorder(_FakeClient):
        async def get_account(self, account_id: str) -> dict:
            calls.append(("get_account", self.credential["client_id"]))
            return {"id": account_id, "secretManagement": {"automaticManagementEnabled": True}}

        async def verify_account(self, account_id: str) -> dict:
            calls.append(("verify_account", self.credential["client_id"]))
            return {}

    def fake_build(tenant, credential, **kw):
        c = Recorder(dict(credential))
        tenant_env["built"].append(c)
        return c

    monkeypatch.setattr(tenants_mod, "build_client", fake_build)

    async def incr(k: str, ttl: int) -> int:
        return 1

    monkeypatch.setattr(writeop.cache, "incr_with_ttl", incr)

    op = Operator(
        username="op", password_hash=security.hash_password("x"), role=OperatorRole.operator
    )
    session.add(op)
    await session.flush()
    session.add(RoleAssignment(operator_id=op.id, tenant_id="lab", role=OperatorRole.operator))
    await session.flush()

    app = FastAPI()
    app.include_router(writes_router)

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[current_operator] = lambda: op
    return {"client": TestClient(app), "calls": calls, "session": session}


async def test_dry_run_usa_solo_la_cuenta_de_lectura(write_env):
    r = write_env["client"].post("/tenants/lab/accounts/42/verify", json={"dry_run": True})
    assert r.status_code == 200
    assert write_env["calls"] == [("get_account", "ro@t")]


async def test_ejecucion_lee_con_lectura_y_escribe_con_escritura(write_env):
    r = write_env["client"].post(
        "/tenants/lab/accounts/42/verify",
        json={"dry_run": False, "reason": "chequeo de rutina"},
    )
    assert r.status_code == 200
    assert write_env["calls"] == [("get_account", "ro@t"), ("verify_account", "rw@t")]
    row = (
        (
            await write_env["session"].execute(
                select(AuditLog).where(AuditLog.action == "account.verify")
            )
        )
        .scalars()
        .all()[-1]
    )
    assert row.detail["credential"] == "write"


# --- toda operación que escribe o expone un secreto pide la credencial de escritura --- #

_API = Path(__file__).resolve().parents[2] / "app" / "api"

# (archivo, función) cuyo `tenant_client` DEBE pasar access="write"
ESCRITURA = {
    ("writes.py", "safe_member_bulk_add"),
    ("writes.py", "safe_member_copy"),
    ("writes.py", "account_bulk_create"),
    ("writes.py", "account_reveal"),
    ("writes.py", "account_reveal_version"),
    ("writes.py", "platform_bulk_psm_update"),
    ("writes.py", "account_bulk_move"),
    ("writes.py", "account_bulk_delete"),
    ("credentials_backup.py", "credentials_backup_export"),
    ("recordings.py", "_gate_and_fetch_avi"),
    ("inventory.py", "account_password_versions"),
}


def _tenant_client_calls(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for c in ast.walk(fn):
                if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "tenant_client":
                    mode = next(
                        (
                            kw.value.value
                            for kw in c.keywords
                            if kw.arg == "access" and isinstance(kw.value, ast.Constant)
                        ),
                        "read",
                    )
                    yield fn.name, mode


def test_las_operaciones_de_escritura_piden_la_credencial_de_escritura():
    vistos: set[tuple[str, str]] = set()
    for path in sorted(_API.glob("*.py")):
        for fn, mode in _tenant_client_calls(path):
            if (path.name, fn) in ESCRITURA:
                vistos.add((path.name, fn))
                assert mode == "write", f"{path.name}:{fn} debe usar access='write'"
            else:
                assert mode == "read", (
                    f"{path.name}:{fn} usa access='write' sin estar en la lista ESCRITURA de "
                    "este test (¿es una escritura o lee un secreto? Agréguela con motivo)"
                )
    assert vistos == ESCRITURA, f"faltan en el código: {ESCRITURA - vistos}"


def test_solo_core_tenants_lee_el_bloque_write_del_secreto():
    """Los jobs y los fan-out arman el cliente con la raíz del secreto (la cuenta
    de LECTURA). Nadie más que `app/core/tenants.py` debe tocar el bloque
    `write`: así la credencial de escritura no llega a código de lectura."""
    app_dir = Path(__file__).resolve().parents[2] / "app"
    ofensores = []
    for path in sorted(app_dir.rglob("*.py")):
        if path.name == "tenants.py" and path.parent.name == "core":
            continue
        src = path.read_text(encoding="utf-8")
        if '["write"]' in src or '.get("write")' in src or ".get('write')" in src:
            ofensores.append(str(path.relative_to(app_dir)))
    assert ofensores == []
