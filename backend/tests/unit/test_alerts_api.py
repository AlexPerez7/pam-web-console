"""GET /alerts: filtrado por tenant accesible, estado, candidatos del
debounce ocultos y auditoría de la lectura. Ver docs/specs/alertas-pagina.md."""

from __future__ import annotations

import datetime as dt

import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.alerts import router as alerts_router
from app.core import alert_settings, security
from app.core.deps import current_operator
from app.db import get_session
from app.models import (
    AlertSilence,
    AlertState,
    AuditLog,
    Deployment,
    Operator,
    OperatorRole,
    RoleAssignment,
    Tenant,
)

NOW = dt.datetime(2026, 10, 16, 12, 0, tzinfo=dt.UTC)


def _alert(rule: str, tenant_id: str | None, target: str, **kw) -> AlertState:
    base = {
        "rule": rule,
        "tenant_id": tenant_id,
        "target": target,
        "summary": f"{rule} {target}",
        "detail": {},
        "opened_at": NOW,
        "last_notified_at": NOW,
        "confirmed_at": NOW,
    }
    return AlertState(**(base | kw))


@pytest_asyncio.fixture
async def env(session):
    for tid in ("a", "b"):
        session.add(
            Tenant(
                id=tid,
                name=tid.upper(),
                client=tid,
                deployment=Deployment.privilege_cloud,
                pvwa_url="https://x",
                secret_ref=tid,
            )
        )
    ops = {
        "viewer": Operator(
            username="viewer", password_hash=security.hash_password("x"), role=OperatorRole.viewer
        ),
        "op": Operator(
            username="op", password_hash=security.hash_password("x"), role=OperatorRole.viewer
        ),
        "pa": Operator(
            username="pa",
            password_hash=security.hash_password("x"),
            role=OperatorRole.platform_admin,
        ),
    }
    session.add_all(ops.values())
    await session.flush()
    session.add(
        RoleAssignment(operator_id=ops["viewer"].id, tenant_id="a", role=OperatorRole.viewer)
    )
    # "op": operator en el tenant a, viewer en b
    session.add_all(
        [
            RoleAssignment(operator_id=ops["op"].id, tenant_id="a", role=OperatorRole.operator),
            RoleAssignment(operator_id=ops["op"].id, tenant_id="b", role=OperatorRole.viewer),
        ]
    )
    session.add_all(
        [
            _alert("component_down", "a", "CPM", detail={"connected": 0, "total": 2}),
            _alert("component_down", "b", "PSM"),
            _alert("vendor_status", None, "n1", detail={"type": "incident"}),
            _alert("approval_pending", "a", "x1", resolved_at=NOW),
            # candidato del debounce: no se muestra
            _alert("component_down", "a", "AIM", confirmed_at=None),
        ]
    )
    await session.flush()

    app = FastAPI()
    app.include_router(alerts_router)
    current = {"op": ops["viewer"]}

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[current_operator] = lambda: current["op"]

    def as_(name: str) -> TestClient:
        current["op"] = ops[name]
        return TestClient(app)

    return {"as": as_, "session": session}


def _targets(r) -> set[str]:
    return {a["target"] for a in r.json()["alerts"]}


def test_viewer_ve_solo_sus_tenants_y_las_globales(env):
    r = env["as"]("viewer").get("/alerts")
    assert r.status_code == 200
    assert _targets(r) == {"CPM", "n1"}


def test_platform_admin_ve_todo_lo_abierto_sin_candidatos(env):
    r = env["as"]("pa").get("/alerts")
    assert _targets(r) == {"CPM", "PSM", "n1"}


def test_severidad_y_nombre_de_tenant(env):
    alerts = {a["target"]: a for a in env["as"]("pa").get("/alerts").json()["alerts"]}
    assert alerts["CPM"]["severity"] == "critical"  # 0 conectadas
    assert alerts["CPM"]["tenant_name"] == "A"
    assert alerts["n1"]["severity"] == "critical"  # incidente del fabricante
    assert alerts["n1"]["tenant_name"] is None


def test_resueltas(env):
    r = env["as"]("pa").get("/alerts", params={"state": "resolved"})
    assert _targets(r) == {"x1"}


def test_filtros_por_regla_y_tenant(env):
    c = env["as"]("pa")
    assert _targets(c.get("/alerts", params={"rule": "vendor_status"})) == {"n1"}
    assert _targets(c.get("/alerts", params={"tenant_id": "b"})) == {"PSM"}


async def test_la_lectura_se_audita(env):
    env["as"]("viewer").get("/alerts")
    rows = (
        (await env["session"].execute(select(AuditLog).where(AuditLog.action == "alert.list")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].operator == "viewer"


# --- configuración (corte 3) ------------------------------------------------


def test_la_configuracion_exige_platform_admin(env):
    c = env["as"]("viewer")
    assert c.get("/alerts/settings").status_code == 403
    assert c.put("/alerts/settings/silent_rules", json={"value": []}).status_code == 403


def test_configuracion_parte_con_los_valores_del_entorno(env):
    body = env["as"]("pa").get("/alerts/settings").json()
    st = body["settings"]
    assert st["renotify_after_hours"]["overridden"] is False
    assert st["renotify_after_hours"]["value"] == st["renotify_after_hours"]["default"]
    assert "unmanaged_account" in body["rules"]


async def test_un_ajuste_guardado_pisa_al_entorno_y_se_audita(env):
    c = env["as"]("pa")
    r = c.put("/alerts/settings/renotify_after_hours", json={"value": 12})
    assert r.status_code == 200
    st = r.json()["settings"]["renotify_after_hours"]
    assert (st["value"], st["overridden"], st["updated_by"]) == (12, True, "pa")

    eff = await alert_settings.effective(env["session"])
    assert eff.renotify_after_hours == 12

    (row,) = (
        (
            await env["session"].execute(
                select(AuditLog).where(AuditLog.action == "alert.settings.update")
            )
        )
        .scalars()
        .all()
    )
    assert row.target == "renotify_after_hours"
    assert row.detail["after"] == 12
    assert row.detail["before"] != 12


async def test_apagar_y_silenciar_reglas(env):
    c = env["as"]("pa")
    assert (
        c.put("/alerts/settings/disabled_rules", json={"value": ["safe_without_cpm"]}).status_code
        == 200
    )
    eff = await alert_settings.effective(env["session"])
    assert eff.disabled_rules == {"safe_without_cpm"}


def test_valores_invalidos_se_rechazan(env):
    c = env["as"]("pa")
    put = c.put
    assert put("/alerts/settings/renotify_after_hours", json={"value": 0}).status_code == 422
    assert put("/alerts/settings/renotify_after_hours", json={"value": "x"}).status_code == 422
    assert put("/alerts/settings/renotify_after_hours", json={"value": True}).status_code == 422
    assert put("/alerts/settings/silent_rules", json={"value": ["nada"]}).status_code == 422
    assert put("/alerts/settings/vendor", json={"value": 1}).status_code == 404


async def test_value_null_vuelve_al_entorno(env):
    c = env["as"]("pa")
    c.put("/alerts/settings/stale_instance_days", json={"value": 30})
    r = c.put("/alerts/settings/stale_instance_days", json={"value": None})
    assert r.json()["settings"]["stale_instance_days"]["overridden"] is False
    eff = await alert_settings.effective(env["session"])
    assert eff.stale_instance_days == alert_settings.env_defaults()["stale_instance_days"]


# --- reconocer y silenciar (docs/specs/alertas-reconocer-silenciar.md) -------


async def _alert_id(env, target: str) -> int:
    return (
        await env["session"].execute(select(AlertState.id).where(AlertState.target == target))
    ).scalar_one()


async def test_operator_reconoce_y_se_ve_en_la_lista_y_en_el_audit(env):
    aid = await _alert_id(env, "CPM")
    c = env["as"]("op")
    assert c.post(f"/alerts/{aid}/ack").status_code == 200
    a = {x["target"]: x for x in c.get("/alerts").json()["alerts"]}["CPM"]
    assert a["acked_by"] == "op" and a["ack_until"] is not None
    row = (
        await env["session"].execute(select(AuditLog).where(AuditLog.action == "alert.ack"))
    ).scalar_one()
    assert row.target == "CPM" and row.tenant_id == "a"


async def test_quitar_el_reconocimiento(env):
    aid = await _alert_id(env, "CPM")
    c = env["as"]("op")
    c.post(f"/alerts/{aid}/ack")
    assert c.delete(f"/alerts/{aid}/ack").status_code == 200
    a = {x["target"]: x for x in c.get("/alerts").json()["alerts"]}["CPM"]
    assert a["acked_by"] is None


async def test_reconocer_exige_operator_y_acceso_al_tenant(env):
    aid_a, aid_b = await _alert_id(env, "CPM"), await _alert_id(env, "PSM")
    assert env["as"]("viewer").post(f"/alerts/{aid_a}/ack").status_code == 403
    assert env["as"]("op").post(f"/alerts/{aid_b}/ack").status_code == 403  # viewer en b
    assert env["as"]("op").post("/alerts/9999/ack").status_code == 404


async def test_no_se_reconoce_una_resuelta_ni_un_candidato(env):
    resolved = await _alert_id(env, "x1")
    candidate = await _alert_id(env, "AIM")
    c = env["as"]("pa")
    assert c.post(f"/alerts/{resolved}/ack").status_code == 409
    assert c.post(f"/alerts/{candidate}/ack").status_code == 404


def _silence_body(**kw) -> dict:
    return {"rule": "component_down", "tenant_id": "a", "hours": 2, "reason": "mantenimiento"} | kw


async def test_silenciar_exige_approver(env):
    assert env["as"]("op").post("/alerts/silences", json=_silence_body()).status_code == 403
    assert env["as"]("viewer").post("/alerts/silences", json=_silence_body()).status_code == 403


async def test_silencio_creado_aparece_en_la_alerta_y_se_audita(env):
    c = env["as"]("pa")
    r = c.post("/alerts/silences", json=_silence_body(target="CPM"))
    assert r.status_code == 201 and r.json()["status"] == "active"
    a = {x["target"]: x for x in c.get("/alerts").json()["alerts"]}
    assert a["CPM"]["silenced_until"] is not None
    assert a["PSM"]["silenced_until"] is None
    row = (
        await env["session"].execute(
            select(AuditLog).where(AuditLog.action == "alert.silence.create")
        )
    ).scalar_one()
    assert row.detail["reason"] == "mantenimiento" and row.tenant_id == "a"


async def test_validaciones_del_silencio(env):
    c = env["as"]("pa")
    post = lambda **kw: c.post("/alerts/silences", json=_silence_body(**kw)).status_code  # noqa: E731
    assert post(reason="x") == 422  # motivo muy corto
    assert post(hours=0) == 422
    assert post(hours=721) == 422  # más de 30 días
    assert post(rule="nada") == 422
    assert post(tenant_id=None) == 422  # regla de tenant sin tenant
    assert post(rule="vendor_status") == 422  # fabricante con tenant
    assert post(tenant_id="zzz") == 404


async def test_silenciar_aviso_del_fabricante_es_global_y_solo_platform_admin(env):
    body = {"rule": "vendor_status", "hours": 1, "reason": "ya lo sabemos"}
    assert env["as"]("op").post("/alerts/silences", json=body).status_code == 403
    assert env["as"]("pa").post("/alerts/silences", json=body).status_code == 201


async def test_cancelar_un_silencio(env):
    c = env["as"]("pa")
    sid = c.post("/alerts/silences", json=_silence_body()).json()["id"]
    assert c.delete(f"/alerts/silences/{sid}").status_code == 200
    assert c.delete(f"/alerts/silences/{sid}").status_code == 409  # ya cancelado
    assert c.delete("/alerts/silences/9999").status_code == 404
    listed = c.get("/alerts/silences").json()["silences"]
    assert listed[0]["status"] == "cancelled" and listed[0]["cancelled_by"] == "pa"
    assert env["as"]("op").delete(f"/alerts/silences/{sid}").status_code in (403, 409)


async def test_listar_silencios_solo_de_tenants_accesibles(env):
    now = NOW
    env["session"].add_all(
        [
            AlertSilence(
                rule="component_down",
                tenant_id=t,
                reason="motivo",
                created_by="pa",
                created_at=now,
                until=now + dt.timedelta(days=1),
            )
            for t in ("a", "b")
        ]
    )
    await env["session"].flush()
    got = env["as"]("viewer").get("/alerts/silences").json()["silences"]
    assert {s["tenant_id"] for s in got} == {"a"}


async def test_palabras_ignoradas_se_normalizan_y_validan(env):
    c = env["as"]("pa")
    put = lambda v: c.put("/alerts/settings/vendor_ignored_keywords", json={"value": v})  # noqa: E731
    r = put([" EPM ", "EPM", "", "Aurora"])
    assert r.status_code == 200
    assert r.json()["settings"]["vendor_ignored_keywords"]["value"] == ["EPM", "Aurora"]
    eff = await alert_settings.effective(env["session"])
    assert eff.vendor_ignored_keywords == ("EPM", "Aurora")
    assert put(["x"]).status_code == 422  # muy corta
    assert put("EPM").status_code == 422  # no es lista
    assert put([f"palabra{i}" for i in range(21)]).status_code == 422
