"""Lectura semanal de la licencia del Vault (fase 2 de
`docs/specs/license-capacity-login-activity.md`).

Cada lectura resetea la contraseña de `installeruser` del tenant, así que el job
sólo toca los tenants donde un operador ya la hizo bien al menos una vez (los que
tienen `license_source = "vault"`; una fecha manual no cuenta): ese primer paso manual es la señal de que el
service user tiene el derecho User Management y de que el cliente lo aceptó. Los
tenants se procesan de a uno; la falla de uno no frena a los demás."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.core import audit
from app.core.license_refresh import LicenseRefreshError, fetch_vault_license, store_license
from app.core.tenants import tenant_client
from app.db import SessionLocal
from app.models import Tenant

logger = logging.getLogger(__name__)


async def refresh_vault_licenses(ctx: dict[str, Any]) -> dict[str, Any]:
    if not get_settings().license_helper_host:
        return {"skipped": "helper no configurado"}
    async with SessionLocal() as session:
        ids = (
            (
                await session.execute(
                    select(Tenant.id)
                    .where(Tenant.enabled.is_(True), Tenant.license_source == "vault")
                    .order_by(Tenant.id)
                )
            )
            .scalars()
            .all()
        )
    done: list[str] = []
    failed: dict[str, str] = {}
    for tenant_id in ids:
        async with SessionLocal() as session:
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None:
                continue
            error: str | None = None
            try:
                async with tenant_client(tenant_id, session) as (_, client):
                    lic = await fetch_vault_license(tenant, client)
                store_license(tenant, lic, "system")
            except LicenseRefreshError as e:
                error = str(e)
            except Exception as e:
                logger.exception("license refresh: %s", tenant_id)
                error = f"error inesperado ({type(e).__name__})"
            await audit.record(
                session,
                operator="system",
                role="platform_admin",
                action="license.vault.refresh",
                result="error" if error else "ok",
                tenant_id=tenant_id,
                target=tenant_id,
                detail={"error": error, "origen": "job semanal"}
                if error
                else {"origen": "job semanal"},
            )
            await session.commit()
            (failed.__setitem__(tenant_id, error) if error else done.append(tenant_id))
    logger.info("licencias del Vault: ok=%s falló=%s", done, list(failed))
    return {"ok": done, "failed": failed}
