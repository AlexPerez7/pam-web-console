"""
Snapshots previos a operaciones destructivas (docs/specs/snapshot-antes-de-
destructivas.md): se guardan ANTES de llamar a CyberArk y permiten restaurar
el objeto. Cubre `safe.delete`, `safe.member.remove` y `safe.member.update`;
las cuentas borradas y las plataformas ya tienen sus propios backups
(`app.core.backups`). No guarda secretos: sólo configuración y permisos.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.dbutil import rowcount
from app.models import ObjectSnapshot

# operaciones con snapshot y restauración soportadas
SNAPSHOT_KINDS = ("safe.delete", "safe.member.remove", "safe.member.update")

_SAFE_KEYS = (
    "safeName",
    "description",
    "managingCPM",
    "numberOfDaysRetention",
    "numberOfVersionsRetention",
    "olacEnabled",
    "location",
)


def expiry(now: datetime | None = None) -> datetime:
    """Vencimiento de un snapshot nuevo (retención en días; 0 = no vence)."""
    days = get_settings().snapshot_retention_days
    base = now or datetime.now(UTC)
    return base + timedelta(days=days if days > 0 else 365 * 100)


async def save_snapshot(
    session: AsyncSession,
    *,
    tenant_id: str,
    kind: str,
    target: str,
    payload: dict[str, Any],
    operator: str,
    reason: str,
    approval_id: str | None = None,
) -> ObjectSnapshot:
    """Guarda y commitea el snapshot, independiente del commit de audit que
    hace `writeop.run_write` después. Si falla, la operación no se ejecuta."""
    row = ObjectSnapshot(
        tenant_id=tenant_id,
        kind=kind,
        target=target,
        payload=payload,
        operator=operator,
        reason=reason,
        approval_id=approval_id,
        expires_at=expiry(),
    )
    session.add(row)
    await session.commit()
    return row


async def list_snapshots(
    session: AsyncSession, tenant_id: str, *, kind: str | None = None, limit: int = 200
) -> list[ObjectSnapshot]:
    q = select(ObjectSnapshot).where(ObjectSnapshot.tenant_id == tenant_id)
    if kind:
        q = q.where(ObjectSnapshot.kind == kind)
    q = q.order_by(ObjectSnapshot.id.desc()).limit(limit)
    return list((await session.execute(q)).scalars().all())


async def get_snapshot(
    session: AsyncSession, tenant_id: str, snapshot_id: int
) -> ObjectSnapshot | None:
    row = await session.get(ObjectSnapshot, snapshot_id)
    if row is None or row.tenant_id != tenant_id:
        return None
    return row


async def purge_expired(session: AsyncSession, now: datetime | None = None) -> int:
    """Borra los snapshots vencidos (retención: `snapshot_retention_days`)."""
    result = await session.execute(
        delete(ObjectSnapshot).where(ObjectSnapshot.expires_at < (now or datetime.now(UTC)))
    )
    await session.commit()
    return rowcount(result)


# --- payloads y cuerpos de restauración --------------------------------- #


def safe_snapshot_payload(safe: dict[str, Any], members: list[Any]) -> dict[str, Any]:
    """Configuración de la safe + sus miembros (sin secretos)."""
    return {
        "safe": {k: safe[k] for k in _SAFE_KEYS if safe.get(k) not in (None, "")},
        "members": [m for m in members if isinstance(m, dict)],
    }


def safe_create_body(payload: dict[str, Any]) -> dict[str, Any]:
    """Cuerpo de `POST /API/Safes` para recrear la safe del snapshot."""
    safe = payload["safe"]
    body: dict[str, Any] = {"safeName": safe["safeName"]}
    for key in (
        "description",
        "managingCPM",
        "numberOfDaysRetention",
        "numberOfVersionsRetention",
        "location",
    ):
        if safe.get(key) not in (None, ""):
            body[key] = safe[key]
    body["olacEnabled"] = bool(safe.get("olacEnabled"))
    return body


def member_add_body(member: dict[str, Any]) -> dict[str, Any]:
    """Cuerpo de `POST /API/Safes/{id}/Members` a partir de un miembro tal
    como lo devolvió CyberArk. Un vencimiento ya pasado se omite (CyberArk
    rechaza fechas pasadas)."""
    body: dict[str, Any] = {
        "memberName": member["memberName"],
        "searchIn": str(member.get("searchIn") or "Vault"),
        "MemberType": str(member.get("memberType") or "User"),
        "permissions": member.get("permissions") or {},
    }
    exp = member.get("membershipExpirationDate")
    if exp and int(exp) > int(time.time()):
        body["membershipExpirationDate"] = int(exp)
    return body


def member_update_body(member: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "memberName": member["memberName"],
        "permissions": member.get("permissions") or {},
    }
    exp = member.get("membershipExpirationDate")
    if exp and int(exp) > int(time.time()):
        body["membershipExpirationDate"] = int(exp)
    return body
