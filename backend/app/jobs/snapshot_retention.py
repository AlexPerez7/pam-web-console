"""Retención de los snapshots previos a operaciones destructivas
(`object_snapshots`): job diario del worker que borra los vencidos
(`PAM_SNAPSHOT_RETENTION_DAYS`, default 90; 0 = conservar todo). Ver
`docs/specs/done/snapshot-antes-de-destructivas.md`."""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import audit, snapshots
from app.db import SessionLocal

logger = logging.getLogger(__name__)


async def purge_snapshots(ctx: dict[str, Any]) -> dict[str, Any]:
    days = get_settings().snapshot_retention_days
    if days <= 0:
        return {"deleted": 0, "retention_days": days}
    async with SessionLocal() as session:
        deleted = await snapshots.purge_expired(session)
        if deleted:
            await audit.record(
                session,
                operator="system",
                role="platform_admin",
                action="snapshot.retention",
                result="ok",
                detail={"deleted": deleted, "retention_days": days},
            )
            await session.commit()
    logger.info("snapshots vencidos borrados: %s", deleted)
    return {"deleted": deleted, "retention_days": days}
