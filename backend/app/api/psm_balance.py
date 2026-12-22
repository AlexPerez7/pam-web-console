"""Balance de carga entre PSM de un tenant: análisis de solo lectura (cuentas
o sesiones por PSM) y sugerencia de qué plataformas mover de un PSM a otro.

NO escribe en CyberArk: aplicar la sugerencia reutiliza los endpoints
`platforms/bulk-psm-update[/preview]` (`app.api.writes`, rol `approver+`,
verificación y rollback por plataforma). RBAC de este análisis:
`tenant_admin+` — es lectura, pero agrega todo el reparto del tenant. Ver
`docs/specs/done/psm-balance.md`.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.deps import require_tenant_access
from app.core.tenants import tenant_client
from app.cyberark import CyberArkError, Forbidden, NotFound
from app.db import get_session
from app.domain import psm_balance
from app.models import Operator, OperatorRole
from app.reports._activities import all_account_activities

router = APIRouter(prefix="/tenants/{tenant_id}", tags=["psm-balance"])

_tenant_admin = require_tenant_access(OperatorRole.tenant_admin)

ACTION = "platform.psm.balance.analyze"


class PsmBalanceIn(BaseModel):
    # Sesiones PSM Connect de los últimos 30 días: 1 request por cuenta
    # (minutos en un tenant grande). Por defecto sólo cuentas (segundos).
    include_sessions: bool = False
    # Sugerencia de rebalanceo: origen y destino van juntos o ninguno.
    source_psm: str | None = None
    target_psm: str | None = None
    target_percent: float = Field(default=50, gt=0, le=100)


class PlatformLoad(BaseModel):
    platform_id: str
    psm_server_id: str
    accounts: int = Field(ge=0)
    sessions: int | None = Field(default=None, ge=0)


class PsmLoad(BaseModel):
    psm_server_id: str
    accounts: int = Field(ge=0)
    sessions: int | None = Field(default=None, ge=0)


class PsmSuggestIn(BaseModel):
    """Recalcula la sugerencia sobre un análisis ya hecho (el que devolvió
    `psm-balance`), sin volver a consultar CyberArk: con sesiones, el
    análisis tarda minutos y cambiar el destino o el porcentaje no debería
    repetirlo. Sólo alimenta una función pura; aplicar el cambio vuelve a
    validar todo contra CyberArk (`bulk-psm-update/preview`)."""

    metric: Literal["accounts", "sessions"]
    by_platform: list[PlatformLoad] = Field(max_length=5000)
    by_psm: list[PsmLoad] = Field(max_length=500)
    source_psm: str
    target_psm: str
    target_percent: float = Field(default=50, gt=0, le=100)


def _validate_pair(source: str | None, target: str | None) -> None:
    if bool(source) != bool(target):
        raise HTTPException(
            status_code=422,
            detail="para pedir una sugerencia hay que indicar el PSM de origen y el de destino",
        )
    if source:
        if source == target:
            raise HTTPException(
                status_code=422, detail="el PSM de origen y el de destino no pueden ser el mismo"
            )
        if {source, target} & psm_balance.PLACEHOLDER_PSMS:
            raise HTTPException(status_code=422, detail="origen y destino deben ser PSM reales")


async def _audit(
    session: AsyncSession, op: Operator, tenant_id: str, result: str, detail: dict[str, Any]
) -> None:
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action=ACTION,
        result=result,
        tenant_id=tenant_id,
        detail=detail,
    )
    await session.commit()


@router.post("/psm-balance")
async def psm_balance_analyze(
    tenant_id: str,
    body: PsmBalanceIn,
    op: Operator = Depends(_tenant_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Reparto de cuentas (o sesiones) entre los PSM del tenant y, si se
    pasan `source_psm` y `target_psm`, la sugerencia de qué plataformas mover
    para acercar el destino a `target_percent` del pool combinado."""
    _validate_pair(body.source_psm, body.target_psm)

    try:
        async with tenant_client(tenant_id, session) as (_, client):
            accounts = await client.list_accounts()
            target_platforms = await client.list_target_platforms()
            try:
                psm_rows = await client.list_psm_servers()
            except CyberArkError:  # endpoint no disponible: se usan sólo los de las plataformas
                psm_rows = []
            configured_psms = sorted(
                {
                    str(r.get("ID") or r.get("id"))
                    for r in psm_rows
                    if isinstance(r, dict) and (r.get("ID") or r.get("id"))
                }
            )
            sessions_by_account: dict[str, int | None] | None = None
            if body.include_sessions:
                activities = await all_account_activities(client, accounts)
                sessions_by_account = {
                    acc_id: (None if acts is None else psm_balance.count_recent_psm_connects(acts))
                    for acc_id, acts in activities.items()
                }
    except CyberArkError as e:
        await _audit(session, op, tenant_id, "error", {"error": str(e)})
        if isinstance(e, Forbidden):
            raise HTTPException(status_code=403, detail=str(e)) from e
        if isinstance(e, NotFound):
            raise HTTPException(status_code=404, detail=str(e)) from e
        raise HTTPException(status_code=502, detail=str(e)) from e

    balance = psm_balance.compute_balance(
        accounts, target_platforms, sessions_by_account, configured_psms
    )
    available = psm_balance.real_psms(balance["by_psm"])

    suggestion = None
    if body.source_psm and body.target_psm:
        suggestion = psm_balance.suggest_rebalance(
            balance["by_platform"],
            balance["by_psm"],
            body.source_psm,
            body.target_psm,
            body.target_percent,
            balance["metric"],
        )

    await _audit(
        session,
        op,
        tenant_id,
        "ok",
        {
            "metric": balance["metric"],
            "total_accounts": balance["total_accounts"],
            "psm": len(available),
            "source_psm": body.source_psm,
            "target_psm": body.target_psm,
            "target_percent": body.target_percent if suggestion else None,
            "suggested_platforms": (
                len(suggestion["picked"]["platforms"])
                if suggestion and suggestion["picked"]
                else None
            ),
        },
    )
    return {"tenant": tenant_id, **balance, "available_psm": available, "suggestion": suggestion}


@router.post("/psm-balance/suggest")
async def psm_balance_suggest(
    tenant_id: str,
    body: PsmSuggestIn,
    op: Operator = Depends(_tenant_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Sugerencia de rebalanceo sobre un análisis existente (sin tocar
    CyberArk). Ver `PsmSuggestIn`."""
    _validate_pair(body.source_psm, body.target_psm)
    suggestion = psm_balance.suggest_rebalance(
        [r.model_dump() for r in body.by_platform],
        [r.model_dump() for r in body.by_psm],
        body.source_psm,
        body.target_psm,
        body.target_percent,
        body.metric,
    )
    await _audit(
        session,
        op,
        tenant_id,
        "ok",
        {
            "phase": "suggest",
            "metric": body.metric,
            "source_psm": body.source_psm,
            "target_psm": body.target_psm,
            "target_percent": body.target_percent,
            "status": suggestion["status"],
        },
    )
    return {"tenant": tenant_id, "suggestion": suggestion}
