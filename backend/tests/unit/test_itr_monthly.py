"""ITR mensual programado: job (idempotencia, fallas por tenant, día
configurado), retención y endpoints. Ver docs/specs/done/itr-programado.md."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.jobs.itr_monthly as job
from app.api.itr_runs import router as runs_router
from app.core import security
from app.core.deps import current_operator
from app.cyberark import CyberArkError
from app.db import get_session
from app.itr import export, runs
from app.models import (
    AuditLog,
    Base,
    Deployment,
    ItrReportRun,
    ItrSchedule,
    Operator,
    OperatorRole,
    RoleAssignment,
    Tenant,
)


class FakeClient:
    async def authenticate(self) -> None:
        pass

    async def close(self) -> None:
        pass


def _tenant(tid: str, enabled: bool = True) -> Tenant:
    return Tenant(
        id=tid,
        name=tid,
        client=tid,
        deployment=Deployment.privilege_cloud,
        pvwa_url="https://x",
        secret_ref=tid,
        enabled=enabled,
    )


@pytest_asyncio.fixture
async def env(monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr(job, "SessionLocal", maker)

    fails: dict[str, str] = {}
    sent: list = []

    monkeypatch.setattr(job, "get_secret", lambda ref: {"client_id": "x"})
    monkeypatch.setattr(job, "build_client", lambda tenant, secret, **kw: FakeClient())

    async def fake_fetch_raw(client, *, include_sessions):
        assert include_sessions is True
        return {"tenant_marker": True}

    async def fake_build(session, tenant, raw, *, excluded_tabs, cache_hit=False):
        if fails.get(tenant.id) == "cyberark":
            raise CyberArkError("502 Bad Gateway")
        if fails.get(tenant.id) == "bug":
            raise KeyError("campo")
        return f"<html>{tenant.id}</html>", {"accounts": 3}

    async def fake_send(n):
        sent.append(n)
        return True

    monkeypatch.setattr(job, "fetch_raw", fake_fetch_raw)
    monkeypatch.setattr(job, "build_for_tenant", fake_build)
    monkeypatch.setattr(job.notify, "send", fake_send)
    # 2 de noviembre de 2026 -> período reportado: 2026-10
    monkeypatch.setattr(job, "_now_local", lambda: datetime(2026, 11, 2, 3, 0))

    async with maker() as s:
        s.add_all([_tenant("globex"), _tenant("acme"), _tenant("apagado", enabled=False)])
        s.add(ItrSchedule(id=1, enabled=True, day_of_month=2))
        await s.commit()
    yield {"maker": maker, "fails": fails, "sent": sent, "monkeypatch": monkeypatch}
    await engine.dispose()


async def _runs(maker) -> list[ItrReportRun]:
    async with maker() as s:
        return list((await s.execute(select(ItrReportRun))).scalars().all())


async def test_genera_un_itr_por_tenant_activo_y_avisa(env):
    result = await job.run_itr_monthly({})
    assert result == {"period": "2026-10", "generated": 2, "failed": 0}

    rows = await _runs(env["maker"])
    assert {r.tenant_id for r in rows} == {"globex", "acme"}
    assert all(r.status == "ok" and r.trigger == "scheduled" for r in rows)

    async with env["maker"]() as s:
        full = (await s.execute(select(ItrReportRun))).scalars().all()
        html = runs.decompress_html(await s.scalar(select(ItrReportRun.html_gz).limit(1)) or b"")
    assert len(full) == 2
    assert html.decode().startswith("<html>")

    assert len(env["sent"]) == 1
    assert env["sent"][0].severity == "good"
    assert ("Generados", "2 de 2") in env["sent"][0].facts
    assert ("Origen", "Programado") in env["sent"][0].facts

    async with env["maker"]() as s:
        logs = (
            (await s.execute(select(AuditLog).where(AuditLog.action == "report.itr.generate")))
            .scalars()
            .all()
        )
    assert len(logs) == 2
    assert all(entry.operator == "system" for entry in logs)


async def test_segunda_corrida_del_mes_no_repite_tenants_ya_hechos(env):
    await job.run_itr_monthly({})
    env["sent"].clear()
    result = await job.run_itr_monthly({})
    assert result == {"period": "2026-10", "generated": 0, "failed": 0}
    assert len(await _runs(env["maker"])) == 2
    assert env["sent"] == []  # nada nuevo, nada que avisar


async def test_tenant_con_error_no_aborta_y_se_reintenta_al_dia_siguiente(env):
    env["fails"]["globex"] = "cyberark"
    result = await job.run_itr_monthly({})
    assert result == {"period": "2026-10", "generated": 1, "failed": 1}

    rows = {r.tenant_id: r for r in await _runs(env["maker"])}
    assert rows["globex"].status == "error"
    assert "502" in (rows["globex"].error or "")
    assert rows["acme"].status == "ok"
    assert env["sent"][0].severity == "warning"

    # al día siguiente Globex ya responde: sólo ese tenant se genera
    env["fails"].clear()
    env["monkeypatch"].setattr(job, "_now_local", lambda: datetime(2026, 11, 3, 3, 0))
    result = await job.run_itr_monthly({})
    assert result == {"period": "2026-10", "generated": 1, "failed": 0}


async def test_error_inesperado_tambien_queda_como_error(env):
    env["fails"]["acme"] = "bug"
    result = await job.run_itr_monthly({})
    assert result["failed"] == 1 and result["generated"] == 1


async def test_desactivado_no_hace_nada(env):
    async with env["maker"]() as s:
        (await s.get(ItrSchedule, 1)).enabled = False
        await s.commit()
    assert await job.run_itr_monthly({}) == {"skipped": "disabled"}
    assert await _runs(env["maker"]) == []


async def test_antes_del_dia_configurado_no_corre(env):
    async with env["maker"]() as s:
        (await s.get(ItrSchedule, 1)).day_of_month = 4
        await s.commit()
    assert await job.run_itr_monthly({}) == {"skipped": "not_due_yet"}


async def test_run_now_usa_el_mes_en_curso_y_no_salta_tenants(env):
    await job.run_itr_monthly({})
    result = await job.run_itr_now({})
    assert result == {"period": "2026-11", "generated": 2, "failed": 0}
    rows = await _runs(env["maker"])
    assert sum(1 for r in rows if r.trigger == "manual") == 2


async def test_run_now_de_un_solo_tenant(env):
    result = await job.run_itr_now({}, tenant_id="globex")
    assert result == {"period": "2026-11", "generated": 1, "failed": 0}
    assert [r.tenant_id for r in await _runs(env["maker"])] == ["globex"]
    assert len(env["sent"]) == 1  # un solo aviso a Teams
    facts = dict(env["sent"][0].facts)
    assert facts["Origen"] == "Manual"
    assert facts["Generados"] == "1 de 1"
    (line,) = [v for k, v in facts.items() if k.endswith("(globex)")]
    assert line.startswith("OK, ") and " MB, " in line
    assert not any(k.endswith("(acme)") for k in facts)  # el otro tenant no entra
    assert job._itr_path([{"tenant": "globex"}]) == "/reports/itr?tenant=globex&tab=saved"
    assert job._itr_path([{"tenant": "a"}, {"tenant": "b"}]) == "/reports/itr?tab=saved"


def test_periodos():
    assert job.previous_period(datetime(2026, 1, 3)) == "2025-12"
    assert job.previous_period(datetime(2026, 11, 2)) == "2026-10"
    assert job.current_period(datetime(2026, 11, 2)) == "2026-11"


# ---- copia en carpeta (docs/specs/done/itr-export-carpeta.md) ----


def _use_export_dir(env, path) -> None:
    env["monkeypatch"].setattr(job.get_settings(), "itr_export_dir", str(path))


async def _export_logs(maker) -> list[AuditLog]:
    async with maker() as s:
        stmt = select(AuditLog).where(AuditLog.action == "report.itr.export_file")
        return list((await s.execute(stmt)).scalars().all())


async def test_export_desactivado_no_audita(env):
    _use_export_dir(env, "")
    await job.run_itr_monthly({})
    assert await _export_logs(env["maker"]) == []


async def test_export_programado_y_manual_usan_nombres_distintos(env, tmp_path):
    _use_export_dir(env, tmp_path)
    await job.run_itr_monthly({})
    await job.run_itr_now({}, tenant_id="globex")
    assert {p.name for p in tmp_path.iterdir()} == {
        "itr_report_globex_2026-10.html",
        "itr_report_acme_2026-10.html",
        "itr_report_globex_2026-11_manual.html",
    }
    content = (tmp_path / "itr_report_acme_2026-10.html").read_text(encoding="utf-8")
    assert content == "<html>acme</html>"
    logs = await _export_logs(env["maker"])
    assert len(logs) == 3
    assert all(entry.operator == "system" and entry.result == "ok" for entry in logs)


async def test_export_fallido_no_invalida_el_informe_y_avisa(env, tmp_path):
    _use_export_dir(env, tmp_path / "no-montada")
    result = await job.run_itr_monthly({})
    assert result == {"period": "2026-10", "generated": 2, "failed": 0}
    assert all(r.status == "ok" for r in await _runs(env["maker"]))
    assert [e.result for e in await _export_logs(env["maker"])] == ["error", "error"]
    assert env["sent"][0].severity == "warning"
    assert any(k.startswith("Sin copia en carpeta") for k, _ in env["sent"][0].facts)
    assert not (tmp_path / "no-montada").exists()


def test_limpieza_borra_solo_los_archivos_propios_vencidos(tmp_path):
    now = 100 * 86400.0
    for name, age_days in [
        ("itr_report_a_2026-01.html", 40),
        ("itr_report_a_2026-02.html.tmp", 40),
        ("itr_report_a_2026-03.html", 5),
        ("otro.html", 400),
    ]:
        path = tmp_path / name
        path.write_text("x")
        os.utime(path, (now - age_days * 86400, now - age_days * 86400))

    assert export.purge_dir(tmp_path, 0, now=now) == 0
    assert export.purge_dir(tmp_path, 30, now=now) == 2
    assert {p.name for p in tmp_path.iterdir()} == {"itr_report_a_2026-03.html", "otro.html"}


# ---- retención ----


def _run(rid: str, tenant: str, age_days: int, size_mb: float, status: str = "ok") -> ItrReportRun:
    return ItrReportRun(
        id=rid,
        tenant_id=tenant,
        period="2026-01",
        status=status,
        trigger="manual",
        html_gz=b"x" if status == "ok" else None,
        size_bytes=int(size_mb * runs.MB) if status == "ok" else 0,
        created_at=datetime.now(UTC) - timedelta(days=age_days),
    )


async def _ids(session) -> set[str]:
    return set((await session.execute(select(ItrReportRun.id))).scalars().all())


async def test_retencion_por_antiguedad_conserva_el_ultimo_de_cada_tenant(session):
    session.add_all([_run("a_viejo", "a", 400, 1), _run("b_viejo", "b", 300, 1)])
    session.add(_run("a_nuevo", "a", 10, 1))
    await session.commit()
    r = await runs.purge(session, months=6, keep_per_tenant=0, max_total_mb=0)
    assert r.by_age == 1
    # b_viejo es el único de b: se conserva aunque supere los 6 meses
    assert await _ids(session) == {"a_nuevo", "b_viejo"}


async def test_retencion_por_cantidad_por_tenant(session):
    session.add_all([_run(f"a{i}", "a", i, 1) for i in range(1, 6)])
    await session.commit()
    r = await runs.purge(session, months=0, keep_per_tenant=2, max_total_mb=0)
    assert r.by_count == 3
    assert await _ids(session) == {"a1", "a2"}


async def test_retencion_por_tope_total_borra_los_mas_viejos(session):
    session.add_all([_run("a1", "a", 1, 40), _run("a2", "a", 20, 40), _run("b1", "b", 10, 40)])
    await session.commit()
    r = await runs.purge(session, months=0, keep_per_tenant=0, max_total_mb=100)
    assert r.by_cap == 1
    assert await _ids(session) == {"a1", "b1"}  # cayó a2, el más viejo
    assert r.freed_bytes == 40 * runs.MB


async def test_retencion_nunca_borra_el_ultimo_ok_aunque_pase_el_tope(session):
    session.add_all([_run("a1", "a", 1, 300), _run("b1", "b", 2, 300)])
    await session.commit()
    await runs.purge(session, months=0, keep_per_tenant=0, max_total_mb=100)
    assert await _ids(session) == {"a1", "b1"}


async def test_retencion_filas_de_error_viejas(session):
    session.add_all(
        [
            _run("e_viejo", "a", 120, 0, status="error"),
            _run("e_nuevo", "a", 5, 0, status="error"),
        ]
    )
    await session.commit()
    r = await runs.purge(session, months=6, keep_per_tenant=6, max_total_mb=500)
    assert r.error_rows == 1
    assert await _ids(session) == {"e_nuevo"}


# ---- endpoints ----


@pytest_asyncio.fixture
async def api(session):
    ta = Operator(
        username="ta", password_hash=security.hash_password("x"), role=OperatorRole.tenant_admin
    )
    op = Operator(
        username="op", password_hash=security.hash_password("x"), role=OperatorRole.operator
    )
    pa = Operator(
        username="pa", password_hash=security.hash_password("x"), role=OperatorRole.platform_admin
    )
    session.add_all([_tenant("lab"), _tenant("otro"), ta, op, pa])
    await session.flush()
    session.add_all(
        [
            RoleAssignment(operator_id=ta.id, tenant_id="lab", role=OperatorRole.tenant_admin),
            RoleAssignment(operator_id=op.id, tenant_id="lab", role=OperatorRole.operator),
        ]
    )
    session.add(
        ItrReportRun(
            id="r1",
            tenant_id="lab",
            period="2026-10",
            status="ok",
            trigger="scheduled",
            html_gz=runs.compress_html("<html>reporte lab</html>"),
            size_bytes=10,
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()

    app = FastAPI()
    app.include_router(runs_router)

    async def _get_session():
        yield session

    app.dependency_overrides[get_session] = _get_session
    state = {"op": ta}
    app.dependency_overrides[current_operator] = lambda: state["op"]
    return {"client": TestClient(app), "state": state, "ta": ta, "op": op, "pa": pa}


async def test_descarga_ok_y_queda_auditada(api, session):
    r = api["client"].get("/tenants/lab/reports/itr/runs/r1/download")
    assert r.status_code == 200
    assert r.text == "<html>reporte lab</html>"
    assert "itr_report_lab_2026-10.html" in r.headers["content-disposition"]
    logs = (
        (await session.execute(select(AuditLog).where(AuditLog.action == "report.itr.download")))
        .scalars()
        .all()
    )
    assert len(logs) == 1 and logs[0].operator == "ta"


async def test_descarga_exige_tenant_admin(api):
    api["state"]["op"] = api["op"]
    assert api["client"].get("/tenants/lab/reports/itr/runs/r1/download").status_code == 403


async def test_descarga_de_otro_tenant_da_404(api):
    api["state"]["op"] = api["pa"]
    assert api["client"].get("/tenants/otro/reports/itr/runs/r1/download").status_code == 404


async def test_listado_no_incluye_html(api):
    r = api["client"].get("/tenants/lab/reports/itr/runs")
    assert r.status_code == 200
    body = r.json()["runs"][0]
    assert body["id"] == "r1" and "html_gz" not in body


async def test_schedule_solo_platform_admin(api):
    assert api["client"].get("/reports/itr/schedule").status_code == 403
    api["state"]["op"] = api["pa"]
    r = api["client"].get("/reports/itr/schedule")
    assert r.status_code == 200
    assert r.json()["enabled"] is False and r.json()["day_of_month"] == 2


async def test_schedule_put_valida_el_dia_y_guarda(api):
    api["state"]["op"] = api["pa"]
    bad = api["client"].put("/reports/itr/schedule", json={"enabled": True, "day_of_month": 9})
    assert bad.status_code == 422
    r = api["client"].put("/reports/itr/schedule", json={"enabled": True, "day_of_month": 3})
    assert r.status_code == 200
    assert r.json()["enabled"] is True and r.json()["day_of_month"] == 3
    assert r.json()["updated_by"] == "pa"


@pytest.mark.parametrize("who", ["ta", "op"])
async def test_run_now_solo_platform_admin(api, who):
    api["state"]["op"] = api[who]
    assert api["client"].post("/reports/itr/schedule/run-now").status_code == 403


async def test_borrar_manual_lo_puede_un_tenant_admin(api, session):
    session.add(
        ItrReportRun(
            id="m1",
            tenant_id="lab",
            period="2026-10",
            status="ok",
            trigger="manual",
            html_gz=b"x",
            size_bytes=1,
            requested_by="ta",
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    assert api["client"].delete("/tenants/lab/reports/itr/runs/m1").status_code == 200
    assert await session.get(ItrReportRun, "m1") is None
    logs = (
        (await session.execute(select(AuditLog).where(AuditLog.action == "report.itr.delete")))
        .scalars()
        .all()
    )
    assert len(logs) == 1


async def test_borrar_programado_solo_platform_admin(api, session):
    assert api["client"].delete("/tenants/lab/reports/itr/runs/r1").status_code == 403
    assert await session.get(ItrReportRun, "r1") is not None
    api["state"]["op"] = api["pa"]
    assert api["client"].delete("/tenants/lab/reports/itr/runs/r1").status_code == 200


async def test_borrar_de_otro_tenant_da_404(api):
    api["state"]["op"] = api["pa"]
    assert api["client"].delete("/tenants/otro/reports/itr/runs/r1").status_code == 404


async def test_borrar_exige_tenant_admin(api):
    api["state"]["op"] = api["op"]
    assert api["client"].delete("/tenants/lab/reports/itr/runs/r1").status_code == 403
