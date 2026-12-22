import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings, secret_key_is_secure
from app.core.secrets import available as secrets_available
from app.db import get_session

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health")
async def health(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    db_ok = False
    try:
        await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    # secrets_available() invoca el binario `age` (bloqueante) -> a un thread
    secrets_ok = await asyncio.to_thread(secrets_available)
    config_ok = secret_key_is_secure(get_settings().secret_key) and secrets_ok
    # Sin sesión sólo se expone el estado general (lo usan el healthcheck de
    # Docker, deploy.sh y el heartbeat). El detalle (db, secret store, config)
    # queda en el log del servidor: hallazgo del pentest del 2026-10-21.
    if not (db_ok and config_ok):
        logger.warning(
            "health degradado: db=%s secret_store=%s config_ok=%s", db_ok, secrets_ok, config_ok
        )
    return {"status": "ok" if db_ok else "degraded"}


@router.get("/version")
async def version() -> dict[str, Any]:
    settings = get_settings()
    out: dict[str, Any] = {"name": "PAM Web Console"}
    # El entorno sólo se informa si NO es prod (el login muestra un aviso en dev
    # o staging); en prod no se revela.
    if settings.environment != "prod":
        out["environment"] = settings.environment
    return out
