"""Historial de ITR generados (`itr_report_runs`) y su retención
(docs/specs/done/itr-programado.md). Funciones sobre una sesión: las usan el job
mensual, el job diario de retención y los endpoints.
"""

from __future__ import annotations

import gzip
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ItrReportRun, ItrSchedule

_DAYS_PER_MONTH = 30.4375
# las corridas con error no guardan HTML; su fila (sólo texto) se purga a los 90 días
ERROR_ROWS_DAYS = 90
MB = 1024 * 1024


def compress_html(html: str) -> bytes:
    return gzip.compress(html.encode("utf-8"), compresslevel=6)


def decompress_html(data: bytes) -> bytes:
    return gzip.decompress(data)


async def save_manual_run(
    session: AsyncSession,
    *,
    tenant_id: str,
    period: str,
    html: str,
    requested_by: str,
    duration_s: float,
) -> str:
    """Guarda un ITR generado a mano desde el botón (trigger `manual`) y
    devuelve su id. No hace commit: lo hace quien llama."""
    html_gz = compress_html(html)
    run_id = uuid.uuid4().hex
    session.add(
        ItrReportRun(
            id=run_id,
            tenant_id=tenant_id,
            period=period,
            status="ok",
            trigger="manual",
            html_gz=html_gz,
            size_bytes=len(html_gz),
            requested_by=requested_by,
            duration_s=round(duration_s, 1),
            created_at=datetime.now(UTC),
        )
    )
    return run_id


async def get_schedule(session: AsyncSession) -> ItrSchedule:
    """La fila única de configuración; si no existe todavía, un default sin
    persistir (apagado, día 2)."""
    row = await session.get(ItrSchedule, 1)
    return row or ItrSchedule(id=1, enabled=False, day_of_month=2)


async def used_bytes(session: AsyncSession) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(ItrReportRun.size_bytes), 0)).where(
            ItrReportRun.status == "ok"
        )
    )
    return int(total or 0)


@dataclass
class PurgeResult:
    by_age: int = 0
    by_count: int = 0
    by_cap: int = 0
    error_rows: int = 0
    freed_bytes: int = 0

    @property
    def total(self) -> int:
        return self.by_age + self.by_count + self.by_cap


async def purge(
    session: AsyncSession,
    *,
    months: int,
    keep_per_tenant: int,
    max_total_mb: int,
    now: datetime | None = None,
) -> PurgeResult:
    """Aplica los tres límites en orden (antigüedad, cantidad por tenant, tope
    total). 0 = sin ese límite. Nunca borra el último `ok` de cada tenant."""
    now = now or datetime.now(UTC)
    result = PurgeResult()

    ok_rows = (
        await session.execute(
            select(
                ItrReportRun.id,
                ItrReportRun.tenant_id,
                ItrReportRun.size_bytes,
                ItrReportRun.created_at,
            )
            .where(ItrReportRun.status == "ok")
            .order_by(ItrReportRun.created_at.desc(), ItrReportRun.id)
        )
    ).all()

    # el más reciente de cada tenant (las filas vienen de más nueva a más vieja)
    protected: set[str] = set()
    seen_tenants: set[str] = set()
    for r in ok_rows:
        if r.tenant_id not in seen_tenants:
            seen_tenants.add(r.tenant_id)
            protected.add(r.id)

    doomed: dict[str, str] = {}  # id -> motivo
    sizes = {r.id: r.size_bytes for r in ok_rows}

    if months > 0:
        cutoff = now - timedelta(days=_DAYS_PER_MONTH * months)
        for r in ok_rows:
            created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=UTC)
            if r.id not in protected and created < cutoff:
                doomed[r.id] = "age"

    if keep_per_tenant > 0:
        rank: dict[str, int] = {}
        for r in ok_rows:
            rank[r.tenant_id] = rank.get(r.tenant_id, 0) + 1
            if rank[r.tenant_id] > keep_per_tenant and r.id not in protected:
                doomed.setdefault(r.id, "count")

    if max_total_mb > 0:
        cap = max_total_mb * MB
        remaining = sum(r.size_bytes for r in ok_rows if r.id not in doomed)
        # de la más vieja a la más nueva
        for r in reversed(ok_rows):
            if remaining <= cap:
                break
            if r.id in doomed or r.id in protected:
                continue
            doomed[r.id] = "cap"
            remaining -= r.size_bytes

    if doomed:
        await session.execute(delete(ItrReportRun).where(ItrReportRun.id.in_(list(doomed))))
    for reason in doomed.values():
        if reason == "age":
            result.by_age += 1
        elif reason == "count":
            result.by_count += 1
        else:
            result.by_cap += 1
    result.freed_bytes = sum(sizes[i] for i in doomed)

    err_cutoff = now - timedelta(days=ERROR_ROWS_DAYS)
    err = await session.execute(
        delete(ItrReportRun).where(
            ItrReportRun.status == "error", ItrReportRun.created_at < err_cutoff
        )
    )
    result.error_rows = err.rowcount or 0
    await session.commit()
    return result
