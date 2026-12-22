"""Alertas de Fase 5 (`AlertState`), solo lectura: lo abierto ahora y el
historial de las resueltas. Las crea y resuelve el job
`app/jobs/alerts.py::check_alert_rules`; aquí solo se listan. Ver
docs/specs/alertas-pagina.md.

Cada operador ve las alertas de los tenants a los que tiene acceso, más las
globales (`tenant_id` NULL, ej. avisos del fabricante). Los candidatos del
debounce (`confirmed_at` NULL) no se muestran: todavía no se avisaron ni se
auditaron. La lectura se audita como `alert.list`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import alert_settings, audit, rbac
from app.core.deps import current_operator, require_role
from app.core.validation import DbId
from app.db import get_session
from app.domain.alerts import (
    RULE_VENDOR_STATUS,
    Silence,
    ack_active,
    ack_until,
    matching_silence,
    severity_of,
)
from app.models import (
    AlertSetting,
    AlertSilence,
    AlertState,
    Operator,
    OperatorRole,
    Tenant,
)

router = APIRouter(prefix="/alerts", tags=["alerts"])

MAX_ROWS = 500
_platform_admin = require_role(OperatorRole.platform_admin)


def _row_out(
    row: AlertState,
    tenant_names: dict[str, str],
    silences: list[Silence],
    now: datetime,
) -> dict[str, Any]:
    open_ = row.resolved_at is None
    acked = open_ and ack_active(row.acked_at, now)
    silence = (
        matching_silence(row.rule, row.tenant_id, row.target, silences, now) if open_ else None
    )
    return {
        "id": row.id,
        "rule": row.rule,
        "tenant_id": row.tenant_id,
        "tenant_name": tenant_names.get(row.tenant_id) if row.tenant_id else None,
        "target": row.target,
        "summary": row.summary,
        "severity": severity_of(row.rule, row.target, row.detail),
        "detail": row.detail,
        "opened_at": row.confirmed_at or row.opened_at,
        "last_notified_at": row.last_notified_at,
        "resolved_at": row.resolved_at,
        "notify_count": row.notify_count,
        "pending_notify": row.pending_notify,
        "acked_by": row.acked_by if acked else None,
        "acked_at": row.acked_at if acked else None,
        "ack_until": ack_until(row.acked_at) if acked else None,
        "silenced_until": silence.until if silence else None,
        "silence_id": silence.id if silence else None,
    }


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def _live_silences(session: AsyncSession, now: datetime) -> list[Silence]:
    rows = (
        (
            await session.execute(
                select(AlertSilence).where(
                    AlertSilence.cancelled_at.is_(None), AlertSilence.until > now
                )
            )
        )
        .scalars()
        .all()
    )
    return [Silence(r.id, r.rule, r.tenant_id, r.target, _aware(r.until)) for r in rows]


async def _require_role_on(
    op: Operator, tenant_id: str | None, minimum: OperatorRole, session: AsyncSession
) -> None:
    """Rol mínimo sobre el tenant de la alerta. Las globales (`tenant_id` None,
    ej. avisos del fabricante) piden `platform_admin` para silenciarlas y el
    rol de plataforma `minimum` para reconocerlas."""
    if tenant_id is None:
        needed = OperatorRole.platform_admin if minimum is OperatorRole.approver else minimum
        if not rbac.role_meets(op.role, needed):
            raise HTTPException(status_code=403, detail=f"requiere rol '{needed.value}' o superior")
        return
    role = await rbac.effective_role(op, tenant_id, session)
    if role is None or not rbac.role_meets(role, minimum):
        raise HTTPException(
            status_code=403, detail=f"requiere rol '{minimum.value}' o superior en el tenant"
        )


@router.get("")
async def list_alerts(
    request: Request,
    state: Literal["active", "resolved"] = "active",
    rule: str | None = Query(None, max_length=60),
    tenant_id: str | None = Query(None, max_length=64),
    op: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    allowed = await rbac.accessible_tenant_ids(op, session)

    q = select(AlertState).where(AlertState.confirmed_at.is_not(None))
    if state == "active":
        q = q.where(AlertState.resolved_at.is_(None)).order_by(AlertState.opened_at.desc())
    else:
        q = q.where(AlertState.resolved_at.is_not(None)).order_by(AlertState.resolved_at.desc())
    if allowed is not None:
        q = q.where(or_(AlertState.tenant_id.is_(None), AlertState.tenant_id.in_(allowed)))
    if rule:
        q = q.where(AlertState.rule == rule)
    if tenant_id:
        q = q.where(AlertState.tenant_id == tenant_id)

    rows = (await session.execute(q.limit(MAX_ROWS))).scalars().all()
    tenant_names = dict((await session.execute(select(Tenant.id, Tenant.name))).tuples().all())
    now = datetime.now(UTC)
    live = await _live_silences(session, now)
    out = [_row_out(r, tenant_names, live, now) for r in rows]

    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.list",
        result="ok",
        tenant_id=tenant_id,
        source_ip=request.client.host if request.client else None,
        detail={"state": state, "rule": rule, "count": len(out)},
    )
    await session.commit()
    return {"count": len(out), "truncated": len(out) == MAX_ROWS, "alerts": out}


# --- configuración (corte 3), solo platform_admin ---------------------------


def _settings_out(overrides: dict[str, AlertSetting]) -> dict[str, Any]:
    defaults = alert_settings.env_defaults()
    merged = alert_settings.merge(overrides)
    return {
        "rules": list(alert_settings.RULES),
        "thresholds": {
            k: {"min": lo, "max": hi} for k, (lo, hi) in alert_settings.THRESHOLDS.items()
        },
        "settings": {
            key: {
                "value": merged[key],
                "default": defaults[key],
                "overridden": key in overrides,
                "updated_by": overrides[key].updated_by if key in overrides else None,
                "updated_at": overrides[key].updated_at if key in overrides else None,
            }
            for key in alert_settings.ALL_KEYS
        },
    }


class SettingUpdate(BaseModel):
    # `None` quita el valor guardado y vuelve al del entorno
    value: object | None = None


@router.get("/settings")
async def get_alert_settings(
    request: Request,
    op: Operator = Depends(_platform_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    out = _settings_out(await alert_settings.load_overrides(session))
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.settings.get",
        result="ok",
        source_ip=request.client.host if request.client else None,
    )
    await session.commit()
    return out


@router.put("/settings/{key}")
async def update_alert_setting(
    key: str,
    body: SettingUpdate,
    request: Request,
    op: Operator = Depends(_platform_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if key not in alert_settings.ALL_KEYS:
        raise HTTPException(status_code=404, detail="ajuste desconocido")
    overrides = await alert_settings.load_overrides(session)
    before = alert_settings.merge(overrides)[key]
    row = overrides.get(key)
    if body.value is None:
        if row is not None:
            await session.delete(row)
            del overrides[key]
    else:
        try:
            value = alert_settings.validate(key, body.value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"{key}: {exc}") from exc
        now = datetime.now(UTC)
        if row is None:
            row = AlertSetting(key=key, value=value, updated_by=op.username, updated_at=now)
            session.add(row)
            overrides[key] = row
        else:
            row.value, row.updated_by, row.updated_at = value, op.username, now
    after = alert_settings.merge(overrides)[key]
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.settings.update",
        result="ok",
        target=key,
        source_ip=request.client.host if request.client else None,
        detail={"before": before, "after": after, "reset": body.value is None},
    )
    await session.commit()
    return _settings_out(overrides)


# --- reconocer y silenciar (docs/specs/alertas-reconocer-silenciar.md) ------

SILENCE_MAX_HOURS = 720  # 30 días


async def _load_active_alert(alert_id: int, session: AsyncSession) -> AlertState:
    row = await session.get(AlertState, alert_id)
    if row is None or row.confirmed_at is None:
        raise HTTPException(status_code=404, detail="alerta no encontrada")
    if row.resolved_at is not None:
        raise HTTPException(status_code=409, detail="la alerta ya está resuelta")
    return row


@router.post("/{alert_id}/ack")
async def ack_alert(
    alert_id: DbId,
    request: Request,
    op: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    row = await _load_active_alert(alert_id, session)
    await _require_role_on(op, row.tenant_id, OperatorRole.operator, session)
    now = datetime.now(UTC)
    until = ack_until(now)
    row.acked_by, row.acked_at = op.username, now
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.ack",
        result="ok",
        tenant_id=row.tenant_id,
        target=row.target,
        source_ip=request.client.host if request.client else None,
        detail={
            "alert_id": row.id,
            "rule": row.rule,
            "until": until.isoformat() if until else None,
        },
    )
    await session.commit()
    return {"id": row.id, "acked_by": row.acked_by, "ack_until": until}


@router.delete("/{alert_id}/ack")
async def unack_alert(
    alert_id: DbId,
    request: Request,
    op: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    row = await _load_active_alert(alert_id, session)
    await _require_role_on(op, row.tenant_id, OperatorRole.operator, session)
    before = row.acked_by
    row.acked_by = row.acked_at = None
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.unack",
        result="ok",
        tenant_id=row.tenant_id,
        target=row.target,
        source_ip=request.client.host if request.client else None,
        detail={"alert_id": row.id, "rule": row.rule, "acked_by": before},
    )
    await session.commit()
    return {"id": row.id}


def _silence_out(r: AlertSilence, tenant_names: dict[str, str], now: datetime) -> dict[str, Any]:
    if r.cancelled_at is not None:
        status = "cancelled"
    elif _aware(r.until) <= now:
        status = "expired"
    else:
        status = "active"
    return {
        "id": r.id,
        "rule": r.rule,
        "tenant_id": r.tenant_id,
        "tenant_name": tenant_names.get(r.tenant_id) if r.tenant_id else None,
        "target": r.target,
        "reason": r.reason,
        "created_by": r.created_by,
        "created_at": r.created_at,
        "until": r.until,
        "cancelled_by": r.cancelled_by,
        "cancelled_at": r.cancelled_at,
        "status": status,
    }


class SilenceCreate(BaseModel):
    rule: str = Field(max_length=60)
    tenant_id: str | None = Field(None, max_length=64)
    target: str | None = Field(None, max_length=200)
    hours: int = Field(24, ge=1, le=SILENCE_MAX_HOURS)
    reason: str = Field(min_length=5, max_length=300)


@router.get("/silences")
async def list_silences(
    request: Request,
    op: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    allowed = await rbac.accessible_tenant_ids(op, session)
    q = select(AlertSilence).order_by(AlertSilence.created_at.desc())
    if allowed is not None:
        q = q.where(or_(AlertSilence.tenant_id.is_(None), AlertSilence.tenant_id.in_(allowed)))
    rows = (await session.execute(q.limit(MAX_ROWS))).scalars().all()
    tenant_names = dict((await session.execute(select(Tenant.id, Tenant.name))).tuples().all())
    now = datetime.now(UTC)
    out = [_silence_out(r, tenant_names, now) for r in rows]
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.silence.list",
        result="ok",
        source_ip=request.client.host if request.client else None,
        detail={"count": len(out)},
    )
    await session.commit()
    return {"count": len(out), "silences": out}


@router.post("/silences", status_code=201)
async def create_silence(
    body: SilenceCreate,
    request: Request,
    op: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if body.rule not in (*alert_settings.RULES, RULE_VENDOR_STATUS):
        raise HTTPException(status_code=422, detail="regla desconocida")
    if (body.rule == RULE_VENDOR_STATUS) != (body.tenant_id is None):
        raise HTTPException(
            status_code=422,
            detail="los avisos del fabricante son globales (sin tenant); el resto exige tenant",
        )
    if body.tenant_id is not None and await session.get(Tenant, body.tenant_id) is None:
        raise HTTPException(status_code=404, detail="tenant no encontrado")
    await _require_role_on(op, body.tenant_id, OperatorRole.approver, session)
    now = datetime.now(UTC)
    row = AlertSilence(
        rule=body.rule,
        tenant_id=body.tenant_id,
        target=body.target,
        reason=body.reason.strip(),
        created_by=op.username,
        created_at=now,
        until=now + timedelta(hours=body.hours),
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.silence.create",
        result="ok",
        tenant_id=row.tenant_id,
        target=row.target,
        source_ip=request.client.host if request.client else None,
        detail={
            "silence_id": row.id,
            "rule": row.rule,
            "until": row.until.isoformat(),
            "reason": row.reason,
        },
    )
    await session.commit()
    return _silence_out(row, {}, now)


@router.delete("/silences/{silence_id}")
async def cancel_silence(
    silence_id: DbId,
    request: Request,
    op: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    row = await session.get(AlertSilence, silence_id)
    if row is None:
        raise HTTPException(status_code=404, detail="silencio no encontrado")
    await _require_role_on(op, row.tenant_id, OperatorRole.approver, session)
    now = datetime.now(UTC)
    if row.cancelled_at is not None or _aware(row.until) <= now:
        raise HTTPException(status_code=409, detail="el silencio ya no está vigente")
    row.cancelled_by, row.cancelled_at = op.username, now
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="alert.silence.cancel",
        result="ok",
        tenant_id=row.tenant_id,
        target=row.target,
        source_ip=request.client.host if request.client else None,
        detail={"silence_id": row.id, "rule": row.rule},
    )
    await session.commit()
    return _silence_out(row, {}, now)
