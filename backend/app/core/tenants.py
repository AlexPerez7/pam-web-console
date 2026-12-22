"""
Helper: obtener un CyberArkClient autenticado para un tenant.

Junta las 3 piezas de Fase 0: registro de tenants (DB) + secret store
(app.core.secrets) + cliente async (app.cyberark). Un cliente NUEVO por
request (Fase 0-1); en Fase 1 se agrega pooling / caché de token.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.alero import AleroClient
from app.config import get_settings
from app.core.context import note_credential
from app.core.secrets import SecretStoreError, get_secret
from app.cyberark import CyberArkClient, build_client
from app.cyberark.auth import AuthError
from app.demo import demo_transport, is_demo
from app.models import Deployment, Tenant

# Qué credencial del service account usa una operación (docs/specs/service-accounts-
# lectura-escritura.md). "read" es la raíz del secreto del tenant; "write" es el
# bloque opcional `write`. Un tenant sin ese bloque usa la misma para las dos.
Access = Literal["read", "write"]


def has_write_credential(secret: dict[str, Any]) -> bool:
    """True si el tenant tiene una credencial de escritura SEPARADA de la de lectura."""
    return bool(secret.get("write"))


def credential_for(secret: dict[str, Any], access: Access = "read") -> dict[str, Any]:
    """Devuelve el `{client_id, client_secret}` que corresponde a `access`.

    Sin fallback entre credenciales: si existe el bloque `write` pero está
    incompleto es un error (no se cae a la de lectura), y la de lectura nunca
    se reemplaza por la de escritura. Sin bloque `write` (tenant con una sola
    cuenta) las dos operaciones usan la raíz, como antes de la spec."""
    if access not in ("read", "write"):
        raise ValueError(f"access inválido: {access!r}")
    if access == "write" and has_write_credential(secret):
        w = secret["write"]
        if not isinstance(w, dict) or not w.get("client_id") or not w.get("client_secret"):
            raise SecretStoreError("el bloque 'write' del secreto está incompleto")
        return {"client_id": w["client_id"], "client_secret": w["client_secret"]}
    return secret


@asynccontextmanager
async def tenant_client(
    tenant_id: str, session: AsyncSession, *, access: Access = "read"
) -> AsyncIterator[tuple[Tenant, CyberArkClient]]:
    """Cliente autenticado de un tenant. `access="read"` (por defecto) usa la
    credencial de lectura; las operaciones que escriben o que exponen un
    secreto piden `access="write"`. Falla cerrada: un endpoint que olvide
    pedirla recibe 403 de CyberArk en un tenant con credenciales separadas."""
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None or not tenant.enabled:
        raise HTTPException(
            status_code=404, detail=f"tenant '{tenant_id}' no existe o está deshabilitado"
        )
    if tenant.deployment is not Deployment.privilege_cloud:
        raise HTTPException(status_code=400, detail="v1 solo opera tenants Privilege Cloud")

    try:
        secret = await asyncio.to_thread(get_secret, tenant.secret_ref)
        credential = credential_for(secret, access)
    except SecretStoreError as e:
        raise HTTPException(status_code=503, detail=f"secret store: {e}")

    if has_write_credential(secret):
        note_credential(access)

    s = get_settings()
    client = build_client(
        tenant,
        credential,
        max_concurrency=s.cyberark_max_concurrency,
        token_cache_seconds=s.cyberark_token_cache_seconds,
    )
    try:
        await client.authenticate()
    except AuthError as e:
        await client.close()
        raise HTTPException(status_code=502, detail=f"auth contra CyberArk falló: {e}")

    try:
        yield tenant, client
    finally:
        await client.close()


async def open_write_client(
    stack: AsyncExitStack, tenant_id: str, session: AsyncSession, read_client: CyberArkClient
) -> CyberArkClient:
    """Cliente para EJECUTAR una escritura (o leer un secreto), dentro de una
    operación que ya tiene el de lectura abierto. Si el tenant tiene una sola
    cuenta se reutiliza `read_client` (sin otro login, igual que antes); si
    tiene credenciales separadas se abre la de escritura, que se cierra con
    `stack`. Sin fallback: si no autentica, 502 y la operación no se ejecuta."""
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"tenant '{tenant_id}' no existe")
    try:
        secret = await asyncio.to_thread(get_secret, tenant.secret_ref)
    except SecretStoreError as e:
        raise HTTPException(status_code=503, detail=f"secret store: {e}")
    if not has_write_credential(secret):
        return read_client
    _, write_client = await stack.enter_async_context(
        tenant_client(tenant_id, session, access="write")
    )
    return write_client


@asynccontextmanager
async def alero_client(tenant_id: str, session: AsyncSession) -> AsyncIterator[AleroClient]:
    """Igual que `tenant_client`, pero para CyberArk Remote Access (Alero):
    API separada, credenciales propias (no comparte token con Privilege
    Cloud). `tenant.alero_tenant_id` nulo = el cliente no tiene Remote
    Access -- 400, no 404 (el tenant existe, sólo no tiene esta feature)."""
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None or not tenant.enabled:
        raise HTTPException(
            status_code=404, detail=f"tenant '{tenant_id}' no existe o está deshabilitado"
        )
    if not tenant.alero_tenant_id:
        raise HTTPException(
            status_code=400,
            detail=f"tenant '{tenant_id}' no tiene Remote Access (Alero) configurado",
        )

    try:
        secret = await asyncio.to_thread(get_secret, tenant.secret_ref)
    except SecretStoreError as e:
        raise HTTPException(status_code=503, detail=f"secret store: {e}")

    alero_secret = secret.get("alero")
    if not alero_secret:
        raise HTTPException(
            status_code=503,
            detail=f"faltan credenciales de Alero en el secret store para '{tenant.secret_ref}'",
        )

    client = AleroClient(
        tenant_id=tenant.alero_tenant_id,
        service_account_id=alero_secret["service_account_id"],
        private_key_pem=alero_secret["private_key"],
        discovery_uri=alero_secret["discovery_uri"],
        verify_ssl=tenant.verify_ssl,
        transport=demo_transport(tenant.id) if is_demo() else None,
    )
    try:
        yield client
    finally:
        await client.close()
