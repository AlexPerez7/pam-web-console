"""ITR mensual programado (docs/specs/done/itr-programado.md).

`run_itr_monthly` (cron, días 1 a 5): si el job está activado y hoy es el día
configurado o posterior, genera el ITR con Sesiones de cada tenant activo que
todavía no lo tenga para el período (el mes anterior) y avisa al chat de Teams
al terminar. `run_itr_now` es la corrida manual ("Generar ahora"): período en
curso, todos los tenants, sin saltar ninguno.

Atribuido a `system` en el audit (sin operador detrás). No usa
`tenant_client` (levanta HTTPException): arma el cliente a mano como
`app/jobs/inventory.py`, y un tenant que falla no aborta a los demás.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.itr import build_for_tenant, fetch_raw
from app.config import get_settings
from app.core import audit, notify
from app.core.secrets import SecretStoreError, get_secret
from app.cyberark import CyberArkClient, CyberArkError, build_client
from app.cyberark.auth import AuthError
from app.db import SessionLocal
from app.itr import export, runs
from app.models import Deployment, ItrReportRun, Tenant

logger = logging.getLogger(__name__)

AUDIT_ACTION = "report.itr.generate"
EXPORT_AUDIT_ACTION = "report.itr.export_file"
_ERR_MAX = 500


def _now_local() -> datetime:
    return datetime.now(ZoneInfo(get_settings().alerts_timezone))


def previous_period(now_local: datetime) -> str:
    if now_local.month > 1:
        year, month = now_local.year, now_local.month - 1
    else:
        year, month = now_local.year - 1, 12
    return f"{year:04d}-{month:02d}"


def current_period(now_local: datetime) -> str:
    return f"{now_local.year:04d}-{now_local.month:02d}"


async def _export_file(tenant_id: str, period: str, trigger: str, html: str) -> str | None:
    """Deja la copia del informe en la carpeta de exportación y la audita.
    Nunca lanza: el informe ya está guardado. Devuelve el motivo si falló."""
    name = export.filename(tenant_id, period, trigger)
    size = 0
    error: str | None = None
    try:
        size = await asyncio.to_thread(
            export.write_report, Path(get_settings().itr_export_dir), name, html
        )
    except OSError as e:
        logger.warning("itr export: no se pudo escribir %s: %s", name, e)
        error = f"{type(e).__name__}: {e}"[:_ERR_MAX]
    try:
        async with SessionLocal() as session:
            await audit.record(
                session,
                operator="system",
                role="system",
                action=EXPORT_AUDIT_ACTION,
                result="error" if error else "ok",
                tenant_id=tenant_id,
                target=name,
                detail={
                    "period": period,
                    "trigger": trigger,
                    "size_bytes": size,
                    **({"error": error} if error else {}),
                },
            )
            await session.commit()
    except Exception:  # un fallo al auditar no debe abortar a los demás tenants
        logger.exception("itr export: no se pudo auditar %s", name)
        error = error or "no se pudo auditar la exportación"
    return error


async def _generate_one(tenant: Tenant, period: str, trigger: str) -> dict[str, Any]:
    """Genera y guarda el ITR de un tenant. Nunca lanza. Devuelve
    `{tenant, status, size_bytes, error}`."""
    s = get_settings()
    started = time.monotonic()
    run_id = uuid.uuid4().hex
    html_gz: bytes | None = None
    error: str | None = None
    stats: dict[str, Any] = {}

    async with SessionLocal() as session:
        try:
            try:
                secret = await asyncio.to_thread(get_secret, tenant.secret_ref)
            except SecretStoreError as e:
                raise RuntimeError(f"secret store: {e}") from e
            client: CyberArkClient = build_client(
                tenant,
                secret,
                max_concurrency=s.cyberark_max_concurrency,
                token_cache_seconds=s.cyberark_token_cache_seconds,
            )
            try:
                await client.authenticate()
                raw = await fetch_raw(client, include_sessions=True)
            finally:
                await client.close()
            html, stats = await build_for_tenant(session, tenant, raw, excluded_tabs=set())
            html_gz = await asyncio.to_thread(runs.compress_html, html)
        except AuthError as e:
            error = f"auth: {e}"
        except CyberArkError as e:
            error = str(e)
        except Exception as e:  # ancho a propósito, igual que app/jobs/inventory.py
            logger.exception("itr mensual: %s falló con un error no previsto", tenant.id)
            error = f"{type(e).__name__}: {e}"

        duration = round(time.monotonic() - started, 1)
        status = "error" if error else "ok"
        size = len(html_gz) if html_gz else 0
        session.add(
            ItrReportRun(
                id=run_id,
                tenant_id=tenant.id,
                period=period,
                status=status,
                trigger=trigger,
                html_gz=html_gz,
                size_bytes=size,
                error=error[:_ERR_MAX] if error else None,
                duration_s=duration,
                created_at=datetime.now(UTC),
            )
        )
        try:
            await session.flush()
        except IntegrityError:
            # otro job ya guardó este tenant/mes: nada que hacer
            await session.rollback()
            return {"tenant": tenant.id, "status": "duplicate"}
        await audit.record(
            session,
            operator="system",
            role="system",
            action=AUDIT_ACTION,
            result=status,
            tenant_id=tenant.id,
            detail={
                "scheduled": trigger == "scheduled",
                "trigger": trigger,
                "period": period,
                "include_sessions": True,
                "duration_s": duration,
                "size_bytes": size,
                **({"error": error} if error else stats),
            },
        )
        await session.commit()

    export_error: str | None = None
    if status == "ok" and s.itr_export_dir:
        export_error = await _export_file(tenant.id, period, trigger, html)

    logger.info("itr mensual: %s %s (%s) en %.1fs", tenant.id, status, period, duration)
    return {
        "export_error": export_error,
        "tenant": tenant.id,
        "name": tenant.name,
        "status": status,
        "size_bytes": size,
        "duration_s": duration,
        "error": error,
    }


def _short(error: str, limit: int = 80) -> str:
    return error if len(error) <= limit else error[: limit - 1] + "…"


def _itr_path(results: list[dict[str, Any]]) -> str:
    """Página de ITR guardados; si el aviso es de un solo tenant, ya con ese
    tenant elegido (la página lee `?tenant=` y `?tab=`)."""
    tenants = {r["tenant"] for r in results}
    query = f"tenant={next(iter(tenants))}&tab=saved" if len(tenants) == 1 else "tab=saved"
    return f"/reports/itr?{query}"


def _fmt_duration(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 60 else f"{int(seconds // 60)} min"


def _fmt_size(size_bytes: int) -> str:
    return f"{size_bytes / runs.MB:.1f} MB"


async def _notify_summary(
    period: str, results: list[dict[str, Any]], elapsed_s: float, used: int, trigger: str
) -> None:
    s = get_settings()
    ok = [r for r in results if r["status"] == "ok"]
    failed = [r for r in results if r["status"] == "error"]
    facts: list[tuple[str, str]] = [
        ("Período", period),
        ("Origen", "Programado" if trigger == "scheduled" else "Manual"),
        ("Generados", f"{len(ok)} de {len(ok) + len(failed)}"),
    ]
    # una línea por tenant: quién salió, cuánto pesa y cuánto tardó
    for r in results:
        label = f"{r.get('name') or r['tenant']} ({r['tenant']})"
        if r["status"] == "ok":
            facts.append(
                (label, f"OK, {_fmt_size(r['size_bytes'])}, {_fmt_duration(r['duration_s'])}")
            )
        else:
            facts.append((label, f"Falló: {_short(r['error'] or '')}"))
    if failed:
        facts.append(("Reintento", "automático, el día siguiente"))
    not_exported = [r for r in ok if r.get("export_error")]
    for r in not_exported:
        facts.append((f"Sin copia en carpeta ({r['tenant']})", _short(r["export_error"])))
    facts.append(("Duración total", _fmt_duration(elapsed_s)))
    if s.itr_report_max_total_mb > 0:
        facts.append(
            ("Espacio usado", f"{used / runs.MB:.0f} MB de {s.itr_report_max_total_mb} MB")
        )
        if used >= 0.8 * s.itr_report_max_total_mb * runs.MB:
            facts.append(
                ("Aviso", "el historial supera el 80% del tope; se borrarán los más viejos")
            )
    with_problems = bool(failed or not_exported)
    suffix = " (con fallas)" if with_problems else ""
    await notify.send(
        notify.with_actions(
            notify.ui_actions(_itr_path(results), "Abrir el ITR en PAM Web Console"),
            title=f"[PAM Web Console] ITR mensual {period}{suffix}",
            severity="warning" if with_problems else "good",
            facts=facts,
            footer="Generado automáticamente por PAM Web Console, ver /audit (acción report.itr.generate).",
        )
    )


async def _run(
    period: str, trigger: str, *, skip_done: bool, only_tenant: str | None = None
) -> dict[str, Any]:
    started = time.monotonic()
    async with SessionLocal() as session:
        stmt = (
            select(Tenant)
            .where(Tenant.deployment == Deployment.privilege_cloud, Tenant.enabled.is_(True))
            .order_by(Tenant.id)
        )
        if only_tenant:
            stmt = stmt.where(Tenant.id == only_tenant)
        tenants = (await session.execute(stmt)).scalars().all()
        done: set[str] = set()
        if skip_done:
            done = set(
                (
                    await session.execute(
                        select(ItrReportRun.tenant_id).where(
                            ItrReportRun.period == period,
                            ItrReportRun.status == "ok",
                            ItrReportRun.trigger == "scheduled",
                        )
                    )
                )
                .scalars()
                .all()
            )
    pending = [t for t in tenants if t.id not in done]
    logger.info("itr mensual: %s, %d tenants por generar (%s)", period, len(pending), trigger)

    results = [await _generate_one(t, period, trigger) for t in pending]
    results = [r for r in results if r["status"] != "duplicate"]
    if results:
        async with SessionLocal() as session:
            used = await runs.used_bytes(session)
        await _notify_summary(period, results, time.monotonic() - started, used, trigger)
    return {
        "period": period,
        "generated": sum(1 for r in results if r["status"] == "ok"),
        "failed": sum(1 for r in results if r["status"] == "error"),
    }


async def run_itr_monthly(ctx: dict[str, Any]) -> dict[str, Any]:
    """Cron de los días 1 a 5. Decide por dentro si hoy toca generar."""
    async with SessionLocal() as session:
        schedule = await runs.get_schedule(session)
    if not schedule.enabled:
        return {"skipped": "disabled"}
    now_local = _now_local()
    if now_local.day < schedule.day_of_month:
        return {"skipped": "not_due_yet"}
    return await _run(previous_period(now_local), "scheduled", skip_done=True)


async def run_itr_now(ctx: dict[str, Any], tenant_id: str | None = None) -> dict[str, Any]:
    """Corrida manual ("Generar ahora"): período en curso, todos los tenants o,
    con `tenant_id`, solo ese (prueba del aviso a Teams, `manage.py run-itr-now`)."""
    now_local = _now_local()
    return await _run(current_period(now_local), "manual", skip_done=False, only_tenant=tenant_id)
