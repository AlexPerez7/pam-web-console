"""Historial y configuración del ITR mensual programado
(docs/specs/done/itr-programado.md). Los ITR los genera el worker
(`app/jobs/itr_monthly.py`); aquí se listan, se descargan y se configura
cuándo corre. Descargar exige `tenant_admin+` sobre el tenant y se audita;
configurar y "Generar ahora" son `platform_admin`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.config import get_settings
from app.core import audit
from app.core.arq import get_arq_pool
from app.core.deps import require_role, require_tenant_access
from app.core.rbac import role_meets
from app.db import get_session
from app.itr import runs
from app.models import ItrReportRun, ItrSchedule, Operator, OperatorRole

router = APIRouter(tags=["itr"])

_tenant_admin = require_tenant_access(OperatorRole.tenant_admin)
_platform_admin = require_role(OperatorRole.platform_admin)

_RECENT_LIMIT = 30


def _run_dict(r: ItrReportRun) -> dict[str, Any]:
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "period": r.period,
        "status": r.status,
        "trigger": r.trigger,
        "size_bytes": r.size_bytes,
        "error": r.error,
        "requested_by": r.requested_by,
        "duration_s": r.duration_s,
        "created_at": r.created_at.isoformat(),
    }


async def _audit(
    session: AsyncSession,
    op: Operator,
    request: Request,
    action: str,
    detail: dict[str, Any],
    tenant_id: str | None = None,
) -> None:
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action=action,
        result="ok",
        tenant_id=tenant_id,
        source_ip=request.client.host if request.client else None,
        detail=detail,
    )
    await session.commit()


@router.get("/tenants/{tenant_id}/reports/itr/runs")
async def list_runs(
    tenant_id: str,
    _: Operator = Depends(_tenant_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                select(ItrReportRun)
                .where(ItrReportRun.tenant_id == tenant_id)
                .order_by(ItrReportRun.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    return {"tenant": tenant_id, "runs": [_run_dict(r) for r in rows]}


@router.get("/tenants/{tenant_id}/reports/itr/runs/{run_id}/download")
async def download_run(
    tenant_id: str,
    run_id: str,
    request: Request,
    op: Operator = Depends(_tenant_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    row = (
        await session.execute(
            select(ItrReportRun)
            .options(undefer(ItrReportRun.html_gz))
            .where(ItrReportRun.id == run_id)
        )
    ).scalar_one_or_none()
    if row is None or row.tenant_id != tenant_id or row.status != "ok" or not row.html_gz:
        raise HTTPException(status_code=404, detail="informe no encontrado (puede haberse purgado)")
    html = runs.decompress_html(row.html_gz)
    await _audit(
        session,
        op,
        request,
        "report.itr.download",
        {"run_id": run_id, "period": row.period, "trigger": row.trigger},
        tenant_id,
    )
    filename = f"itr_report_{tenant_id}_{row.period}.html"
    return Response(
        content=html,
        media_type="text/html",
        headers={"content-disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/tenants/{tenant_id}/reports/itr/runs/{run_id}")
async def delete_run(
    tenant_id: str,
    run_id: str,
    request: Request,
    op: Operator = Depends(_tenant_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Borra un ITR guardado para liberar espacio. Un `tenant_admin` borra los
    manuales; los programados (los que arma el worker cada mes) sólo los borra
    un `platform_admin`."""
    row = await session.get(ItrReportRun, run_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="informe no encontrado")
    if row.trigger == "scheduled" and not role_meets(op.role, OperatorRole.platform_admin):
        raise HTTPException(
            status_code=403,
            detail="los informes programados sólo los elimina un administrador de plataforma",
        )
    detail = {
        "run_id": run_id,
        "period": row.period,
        "trigger": row.trigger,
        "size_bytes": row.size_bytes,
    }
    await session.delete(row)
    await session.flush()
    await _audit(session, op, request, "report.itr.delete", detail, tenant_id)
    return {"deleted": run_id}


class ScheduleIn(BaseModel):
    enabled: bool
    day_of_month: int = Field(ge=1, le=5)


async def _schedule_payload(session: AsyncSession) -> dict[str, Any]:
    s = get_settings()
    sch = await runs.get_schedule(session)
    used = await runs.used_bytes(session)
    recent = (
        (
            await session.execute(
                select(ItrReportRun).order_by(ItrReportRun.created_at.desc()).limit(_RECENT_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    return {
        "enabled": sch.enabled,
        "day_of_month": sch.day_of_month,
        "updated_by": sch.updated_by,
        "updated_at": sch.updated_at.isoformat() if sch.updated_at else None,
        "used_bytes": used,
        "max_total_mb": s.itr_report_max_total_mb,
        "retention_months": s.itr_report_retention_months,
        "keep_per_tenant": s.itr_report_keep_per_tenant,
        "recent_runs": [_run_dict(r) for r in recent],
    }


@router.get("/reports/itr/schedule")
async def get_schedule(
    _: Operator = Depends(_platform_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _schedule_payload(session)


@router.put("/reports/itr/schedule")
async def put_schedule(
    body: ScheduleIn,
    request: Request,
    op: Operator = Depends(_platform_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    row = await session.get(ItrSchedule, 1)
    before = {"enabled": row.enabled, "day_of_month": row.day_of_month} if row is not None else None
    if row is None:
        row = ItrSchedule(id=1)
        session.add(row)
    row.enabled = body.enabled
    row.day_of_month = body.day_of_month
    row.updated_by = op.username
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await _audit(
        session,
        op,
        request,
        "report.itr.schedule",
        {"before": before, "after": body.model_dump()},
    )
    return await _schedule_payload(session)


@router.post("/reports/itr/schedule/run-now", status_code=202)
async def run_now(
    request: Request,
    op: Operator = Depends(_platform_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Encola la corrida manual de todos los tenants activos (período en
    curso). El job la audita por tenant como `system`; aquí queda quién la
    pidió."""
    pool = await get_arq_pool()
    job = await pool.enqueue_job("run_itr_now")
    if job is None:
        raise HTTPException(status_code=503, detail="no se pudo encolar el job (¿Redis caído?)")
    await _audit(session, op, request, "report.itr.run_now", {"job_id": job.job_id})
    return {"job_id": job.job_id}
