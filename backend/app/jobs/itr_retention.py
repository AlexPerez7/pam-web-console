"""Retención diaria del historial de ITR (docs/specs/done/itr-programado.md, req.
7). Los límites viven en `PAM_ITR_REPORT_*`; la lógica, en `app.itr.runs`."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.core import audit
from app.db import SessionLocal
from app.itr import export, runs

logger = logging.getLogger(__name__)


async def purge_itr_reports(ctx: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    async with SessionLocal() as session:
        r = await runs.purge(
            session,
            months=s.itr_report_retention_months,
            keep_per_tenant=s.itr_report_keep_per_tenant,
            max_total_mb=s.itr_report_max_total_mb,
        )
        if r.total or r.error_rows:
            await audit.record(
                session,
                operator="system",
                role="system",
                action="report.itr.retention",
                result="ok",
                detail={
                    "deleted_by_age": r.by_age,
                    "deleted_by_count": r.by_count,
                    "deleted_by_cap": r.by_cap,
                    "error_rows_deleted": r.error_rows,
                    "freed_mb": round(r.freed_bytes / runs.MB, 1),
                },
            )
            await session.commit()
    logger.info("retención de ITR: %s borrados (%s filas de error)", r.total, r.error_rows)
    export_files = await _purge_export_dir()
    return {"deleted": r.total, "error_rows": r.error_rows, "export_files": export_files}


async def _purge_export_dir() -> int:
    """Limpia las copias vencidas de la carpeta de exportación
    (docs/specs/done/itr-export-carpeta.md, req. 6)."""
    s = get_settings()
    if not s.itr_export_dir:
        return 0
    deleted = 0
    error: str | None = None
    try:
        deleted = await asyncio.to_thread(
            export.purge_dir, Path(s.itr_export_dir), s.itr_export_keep_days
        )
    except OSError as e:
        logger.warning("retención de ITR: no se pudo limpiar la carpeta de exportación: %s", e)
        error = f"{type(e).__name__}: {e}"
    if deleted or error:
        async with SessionLocal() as session:
            await audit.record(
                session,
                operator="system",
                role="system",
                action="report.itr.retention",
                result="error" if error else "ok",
                detail={
                    "export_files_deleted": deleted,
                    "keep_days": s.itr_export_keep_days,
                    **({"error": error} if error else {}),
                },
            )
            await session.commit()
    return deleted
