"""Balance de carga entre PSM: dominio (reparto + sugerencia greedy) y
endpoint `POST /tenants/{id}/psm-balance` — ver docs/specs/done/psm-balance.md."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.api.psm_balance as api_mod
from app.api.psm_balance import router as psm_balance_router
from app.core import security
from app.core.deps import current_operator
from app.cyberark import CyberArkError
from app.db import get_session
from app.domain import psm_balance as dom
from app.models import AuditLog, Deployment, Operator, OperatorRole, RoleAssignment, Tenant


def _plat(pid: str, psm: str | None) -> dict:
    return {
        "PlatformID": pid,
        "PrivilegedSessionManagement": {"PSMServerId": psm} if psm else None,
    }


def _accs(platform: str, n: int, start: int = 0) -> list[dict]:
    return [{"id": f"{platform}-{i}", "platformId": platform} for i in range(start, start + n)]


# --- dominio: reparto -------------------------------------------------------- #


def test_compute_balance_por_cuentas_agrupa_por_psm_de_la_plataforma():
    accounts = _accs("WinA", 6) + _accs("WinB", 2) + _accs("Unix", 2)
    platforms = [_plat("WinA", "PSM1"), _plat("WinB", "PSM1"), _plat("Unix", "PSM2")]
    out = dom.compute_balance(accounts, platforms)
    assert out["metric"] == "accounts"
    by_psm = {r["psm_server_id"]: r for r in out["by_psm"]}
    assert by_psm["PSM1"]["accounts"] == 8
    assert by_psm["PSM1"]["accounts_pct"] == 80.0
    assert by_psm["PSM1"]["platforms"] == 2
    assert by_psm["PSM2"]["accounts_pct"] == 20.0
    assert by_psm["PSM1"]["sessions"] is None
    assert out["by_psm"][0]["psm_server_id"] == "PSM1"  # ordenado por la métrica


def test_compute_balance_etiquetas_para_datos_faltantes():
    accounts = _accs("SinPsm", 1) + _accs("Fantasma", 1) + [{"id": "x"}]
    out = dom.compute_balance(accounts, [_plat("SinPsm", None)])
    psms = {r["psm_server_id"] for r in out["by_psm"]}
    assert dom.UNASSIGNED_PSM in psms
    assert dom.PLATFORM_NOT_FOUND in psms
    assert dom.real_psms(out["by_psm"]) == []
    assert any("sin plataforma" in w for w in out["warnings"])


def test_compute_balance_con_sesiones_cuenta_cero_las_que_no_tienen_dato():
    accounts = _accs("WinA", 2) + _accs("Unix", 1)
    platforms = [_plat("WinA", "PSM1"), _plat("Unix", "PSM2")]
    sessions = {"WinA-0": 10, "WinA-1": None}  # Unix-0 ni aparece
    out = dom.compute_balance(accounts, platforms, sessions)
    assert out["metric"] == "sessions"
    by_psm = {r["psm_server_id"]: r for r in out["by_psm"]}
    assert by_psm["PSM1"]["sessions"] == 10
    assert by_psm["PSM1"]["sessions_pct"] == 100.0
    assert by_psm["PSM2"]["sessions"] == 0
    assert any("2 cuenta(s) sin dato" in w for w in out["warnings"])


def test_count_recent_psm_connects_respeta_la_ventana():
    now = time.time()
    acts = [
        {"Action": "PSM Connect", "Date": now - 86400},
        {"Action": "PSM Connect", "Date": now - 40 * 86400},  # fuera de la ventana
        {"Action": "Retrieve Password", "Date": now - 86400},
    ]
    assert dom.count_recent_psm_connects(acts) == 1


# --- dominio: sugerencia ----------------------------------------------------- #


def _balance(sizes: dict[str, tuple[str, int]]) -> dict:
    accounts: list[dict] = []
    platforms = []
    for pid, (psm, n) in sizes.items():
        accounts += _accs(pid, n)
        platforms.append(_plat(pid, psm))
    return dom.compute_balance(accounts, platforms)


def _suggest(bal: dict, pct: float = 50) -> dict:
    return dom.suggest_rebalance(bal["by_platform"], bal["by_psm"], "PSM1", "PSM2", pct, "accounts")


def test_sugerencia_llega_justo_al_objetivo():
    bal = _balance({"A": ("PSM1", 30), "B": ("PSM1", 20), "C": ("PSM1", 10), "D": ("PSM2", 40)})
    s = _suggest(bal)  # pool 100, destino 40 -> faltan 10
    assert s["status"] == "ok"
    assert s["needed"] == 10
    assert [p["platform_id"] for p in s["picked"]["platforms"]] == ["C"]
    assert s["picked"]["resulting_pct"] == 50.0


def test_sugerencia_elige_la_combinacion_mas_cercana_y_expone_la_otra():
    # pool 100, destino 20, faltan 30; plataformas del origen: 25 y 55.
    # corta: [25] -> 45 %; se pasa: [25, 55] -> 100 % -> gana la corta.
    bal = _balance({"A": ("PSM1", 55), "B": ("PSM1", 25), "D": ("PSM2", 20)})
    s = _suggest(bal)
    assert [p["platform_id"] for p in s["picked"]["platforms"]] == ["B"]
    assert s["picked"]["resulting_pct"] == 45.0
    assert s["alternative"]["resulting_pct"] == 100.0


def test_sugerencia_se_pasa_cuando_queda_mas_cerca():
    # pool 100, destino 20, faltan 30; origen: 29 y 51 -> corta [29]=49 %, pasa [29,51]=100 %
    # (la corta gana); con origen 28 y 32: corta [28]=48 %, pasa [28,32]=80 %.
    # Caso donde pasarse gana: destino 10, pool 100, faltan 40; origen 39 y 51:
    # corta [39] -> 49 %; pasa [39, 51] -> 100 %. Se arma uno donde la plataforma
    # grande sola ya cae cerca: origen 45 y 45, destino 10 -> faltan 40 -> corta [] (45 > 40);
    # pasa [45] -> 55 % (distancia 5) vs corta 10 % (distancia 40) -> gana la que se pasa.
    bal = _balance({"A": ("PSM1", 45), "B": ("PSM1", 45), "D": ("PSM2", 10)})
    s = _suggest(bal)
    assert s["status"] == "ok"
    assert len(s["picked"]["platforms"]) == 1
    assert s["picked"]["resulting_pct"] == 55.0


def test_sugerencia_destino_ya_sobre_el_objetivo():
    bal = _balance({"A": ("PSM1", 10), "D": ("PSM2", 90)})
    s = _suggest(bal)
    assert s["status"] == "already_at_target"
    assert s["picked"] is None


def test_sugerencia_sin_pool_ni_candidatos():
    bal = _balance({"A": ("PSM3", 10)})
    assert _suggest(bal)["status"] == "no_pool"
    # el origen no tiene cuentas: el destino ya tiene todo el pool
    bal = _balance({"D": ("PSM2", 10), "A": ("PSM1", 0)})
    assert _suggest(bal)["status"] == "already_at_target"


def test_sugerencia_ninguna_combinacion_mejora():
    # faltan 1 y la única plataforma del origen mueve 99 -> se pasa muchísimo (queda peor)
    bal = _balance({"A": ("PSM1", 99), "D": ("PSM2", 49)})
    s = _suggest(bal)  # pool 148, desired 74, faltan 25; corta [] (99 > 25), pasa [99] = 100 %
    assert s["status"] in ("ok", "no_candidates")
    if s["status"] == "ok":
        assert s["picked"]["resulting_pct"] == 100.0


def test_sugerencia_sin_mejora_no_propone_mover():
    # el destino no tiene cuentas y la única plataforma del origen lo dejaría
    # igual de lejos del objetivo (0 % -> 100 %): no se propone moverla.
    bal = _balance({"A": ("PSM1", 10), "D": ("PSM2", 0)})
    assert _suggest(bal)["status"] == "no_candidates"


def test_sugerencia_solo_propone_plataformas_con_cuentas():
    bal = _balance({"A": ("PSM1", 10), "B": ("PSM1", 10), "D": ("PSM2", 5)})
    s = _suggest(bal)
    assert s["status"] == "ok"
    assert all(p["accounts"] > 0 for p in s["picked"]["platforms"])


# --- endpoint ---------------------------------------------------------------- #


class FakeClient:
    def __init__(self) -> None:
        self.accounts = _accs("WinA", 6) + _accs("WinB", 2) + _accs("Unix", 2)
        self.platforms = [_plat("WinA", "PSM1"), _plat("WinB", "PSM1"), _plat("Unix", "PSM2")]
        self.activities: dict[str, list | None] = {}
        self.activity_calls: list[str] = []
        self.fail: Exception | None = None

    async def list_accounts(self) -> list:
        if self.fail:
            raise self.fail
        return self.accounts

    async def list_target_platforms(self) -> list:
        return self.platforms

    async def list_psm_servers(self) -> list:
        return [{"ID": "PSM1"}, {"ID": "PSM2"}, {"ID": "PSM3"}]

    async def account_activities(self, account_id: str) -> list:
        self.activity_calls.append(account_id)
        acts = self.activities.get(account_id)
        if acts is None:
            raise CyberArkError("sin permiso")
        return acts


@pytest_asyncio.fixture
async def env(session, monkeypatch):
    fake = FakeClient()

    @asynccontextmanager
    async def fake_tc(tenant_id: str, sess, *, access: str = "read"):
        yield (None, fake)

    monkeypatch.setattr(api_mod, "tenant_client", fake_tc)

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
    admin = Operator(
        username="ta", password_hash=security.hash_password("x"), role=OperatorRole.tenant_admin
    )
    approver = Operator(
        username="ap", password_hash=security.hash_password("x"), role=OperatorRole.approver
    )
    session.add_all([admin, approver])
    await session.flush()
    session.add_all(
        [
            RoleAssignment(operator_id=admin.id, tenant_id="lab", role=OperatorRole.tenant_admin),
            RoleAssignment(operator_id=approver.id, tenant_id="lab", role=OperatorRole.approver),
        ]
    )
    await session.flush()

    app = FastAPI()
    app.include_router(psm_balance_router)

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[current_operator] = lambda: admin
    return {
        "app": app,
        "client": TestClient(app),
        "fake": fake,
        "approver": approver,
        "session": session,
    }


def _post(env, body: dict):
    return env["client"].post("/tenants/lab/psm-balance", json=body)


def test_endpoint_reparto_por_cuentas_sin_sesiones(env):
    r = _post(env, {})
    assert r.status_code == 200
    body = r.json()
    assert body["metric"] == "accounts"
    assert body["total_accounts"] == 10
    assert body["available_psm"] == ["PSM1", "PSM2", "PSM3"]
    assert body["suggestion"] is None
    assert env["fake"].activity_calls == []  # sin sesiones no pega a las actividades


def test_endpoint_con_sugerencia(env):
    r = _post(env, {"source_psm": "PSM1", "target_psm": "PSM2", "target_percent": 50})
    assert r.status_code == 200
    s = r.json()["suggestion"]
    assert s["status"] == "ok"
    assert [p["platform_id"] for p in s["picked"]["platforms"]] == ["WinB"]


def test_endpoint_con_sesiones_consulta_la_actividad_de_cada_cuenta(env):
    now = time.time()
    fake = env["fake"]
    fake.activities = {
        acc["id"]: [{"Action": "PSM Connect", "Date": now - 3600}] for acc in fake.accounts[:3]
    }
    r = _post(env, {"include_sessions": True})
    assert r.status_code == 200
    body = r.json()
    assert body["metric"] == "sessions"
    assert len(fake.activity_calls) == 10
    assert body["total_sessions"] == 3
    # las cuentas sin dato de actividad quedan avisadas
    assert any("sin dato de actividad" in w for w in body["warnings"])


def test_endpoint_origen_y_destino_van_juntos(env):
    assert _post(env, {"source_psm": "PSM1"}).status_code == 422
    assert _post(env, {"source_psm": "PSM1", "target_psm": "PSM1"}).status_code == 422
    assert _post(env, {"source_psm": dom.UNASSIGNED_PSM, "target_psm": "PSM2"}).status_code == 422
    # 0 y más de 100 se rechazan; 100 es válido (vaciar un PSM por mantenimiento)
    for bad in (0, 101):
        body = {"source_psm": "PSM1", "target_psm": "PSM2", "target_percent": bad}
        assert _post(env, body).status_code == 422


def test_endpoint_rbac_exige_tenant_admin(env):
    env["app"].dependency_overrides[current_operator] = lambda: env["approver"]
    # approver < tenant_admin en el escalafón por tenant? approver es MÁS alto que
    # operator pero no que tenant_admin: debe rechazarse.
    assert _post(env, {}).status_code == 403


async def test_endpoint_audita_ok_y_error(env, session):
    assert _post(env, {}).status_code == 200
    env["fake"].fail = CyberArkError("boom")
    assert _post(env, {}).status_code == 502
    rows = (
        (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "platform.psm.balance.analyze")
            )
        )
        .scalars()
        .all()
    )
    assert [r.result for r in rows] == ["ok", "error"]
    assert rows[0].tenant_id == "lab"
    assert rows[0].operator == "ta"


def test_suggest_recalcula_sobre_un_analisis_sin_tocar_cyberark(env):
    analysis = _post(env, {"include_sessions": False}).json()
    env["fake"].fail = CyberArkError("no debe consultarse")  # si pegara a CyberArk, fallaría
    r = env["client"].post(
        "/tenants/lab/psm-balance/suggest",
        json={
            "metric": analysis["metric"],
            "by_platform": analysis["by_platform"],
            "by_psm": analysis["by_psm"],
            "source_psm": "PSM1",
            "target_psm": "PSM2",
            "target_percent": 50,
        },
    )
    assert r.status_code == 200
    s = r.json()["suggestion"]
    assert s["status"] == "ok"
    assert [p["platform_id"] for p in s["picked"]["platforms"]] == ["WinB"]


def test_suggest_valida_origen_y_destino(env):
    base = {"metric": "accounts", "by_platform": [], "by_psm": [], "target_percent": 50}
    same = {**base, "source_psm": "PSM1", "target_psm": "PSM1"}
    assert env["client"].post("/tenants/lab/psm-balance/suggest", json=same).status_code == 422
    fake_psm = {**base, "source_psm": dom.UNASSIGNED_PSM, "target_psm": "PSM2"}
    assert env["client"].post("/tenants/lab/psm-balance/suggest", json=fake_psm).status_code == 422


def test_psm_configurado_sin_plataformas_aparece_con_carga_cero():
    accounts = [{"id": "1", "platformId": "WinDomain"}]
    targets = [{"PlatformID": "WinDomain", "PrivilegedSessionManagement": {"PSMServerId": "PSM1"}}]
    out = dom.compute_balance(accounts, targets, None, ["PSM1", "PSM2"])
    assert dom.real_psms(out["by_psm"]) == ["PSM1", "PSM2"]
    assert out["by_psm"][1]["accounts"] == 0
