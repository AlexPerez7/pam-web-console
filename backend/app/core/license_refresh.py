"""Lectura de la licencia del Vault de un tenant (fase 2 de
`docs/specs/license-capacity-login-activity.md`).

Flujo (un tenant por llamada, nunca en paralelo contra el mismo tenant):

1. Con el service user del tenant se busca `installeruser@cyberark.cloud.<id>` y se
   le pone una contraseña aleatoria nueva (Identity, derecho User Management).
2. Por SSH, con una clave de comando forzado, se ejecuta el helper de Windows
   (`infra/windows/Get-VaultLicense.ps1`) pasándole host del Vault, usuario y esa
   contraseña por stdin. Es la única máquina que necesita el puerto 1858.
3. Se interpreta la salida (`app.core.vault_license`) y se guarda en el tenant la
   fecha de expiración y la tabla por tipo, con `license_captured_at`.

Nada de esto toca el Vault en escritura; sí cambia la contraseña de `installeruser`
en el tenant, por eso la acción se audita y exige `tenant_admin+`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Protocol

import asyncssh

from app.config import get_settings
from app.core import secrets
from app.core.vault_license import (
    LicenseParseError,
    VaultLicense,
    generate_temp_password,
    parse_get_license_output,
)
from app.cyberark.errors import CyberArkError
from app.models import Tenant

# tipos que se piden al .exe (los que ya muestra el reporte de capacidad)
DEFAULT_TYPES = ("EPVUser", "EPVUserLite", "BasicUser", "ExtUser", "BizUser", "CPM", "PSM")


class LicenseRefreshError(Exception):
    """Falla controlada: el mensaje es seguro de mostrar (no lleva secretos)."""


class _IdentityClient(Protocol):
    async def identity_find_installer_user(self) -> dict[str, Any] | None: ...
    async def identity_reset_user_password(self, user_id: str, new_password: str) -> None: ...


def vault_host_for(tenant: Tenant) -> str:
    """`vault-<subdominio>.privilegecloud.cyberark.cloud` a partir del `pvwa_url`
    (`https://<subdominio>.privilegecloud.cyberark.cloud`)."""
    host = tenant.pvwa_url.split("://", 1)[-1].split("/", 1)[0].lower()
    suffix = ".privilegecloud.cyberark.cloud"
    if not host.endswith(suffix):
        raise LicenseRefreshError("el pvwa_url del tenant no tiene el formato de Privilege Cloud")
    return f"vault-{host.removesuffix(suffix)}{suffix}"


async def run_helper(payload: dict[str, Any]) -> dict[str, Any]:
    """Ejecuta el helper por SSH y devuelve su JSON de respuesta. La clave privada
    y la huella del host vienen del secret store (entrada `license_helper`)."""
    s = get_settings()
    if not s.license_helper_host:
        raise LicenseRefreshError("el helper de licencias no está configurado")
    try:
        entry = secrets.get_secret("license_helper")
        key = asyncssh.import_private_key(entry["private_key"])
        known = asyncssh.import_known_hosts(f"{s.license_helper_host} {entry['host_key']}")
    except (secrets.SecretStoreError, KeyError, asyncssh.KeyImportError, ValueError) as e:
        raise LicenseRefreshError(
            "la clave del helper no está disponible en el secret store"
        ) from e
    try:
        async with asyncssh.connect(
            s.license_helper_host,
            port=s.license_helper_port,
            username=s.license_helper_user,
            client_keys=[key],
            known_hosts=known,
            agent_path=None,
            connect_timeout=15,
        ) as conn:
            result = await conn.run(
                input=json.dumps(payload), check=False, timeout=s.license_helper_timeout
            )
    except (OSError, asyncssh.Error, TimeoutError) as e:
        raise LicenseRefreshError(
            f"no se pudo ejecutar el helper por SSH ({type(e).__name__})"
        ) from e
    try:
        data = json.loads(str(result.stdout or "").strip().splitlines()[-1])
    except (IndexError, ValueError) as e:
        raise LicenseRefreshError("el helper devolvió una respuesta ilegible") from e
    if not isinstance(data, dict):
        raise LicenseRefreshError("el helper devolvió una respuesta ilegible")
    return data


async def fetch_vault_license(
    tenant: Tenant, client: _IdentityClient, *, runner: Any = None
) -> VaultLicense:
    """Pasos 1 y 2 y el parseo. `runner` se inyecta en las pruebas."""
    runner = runner or run_helper
    vault_host = vault_host_for(tenant)
    try:
        installer = await client.identity_find_installer_user()
    except CyberArkError as e:
        raise LicenseRefreshError(f"no se pudo buscar installeruser: {e}") from e
    if not installer or not installer.get("ID") or not installer.get("Username"):
        raise LicenseRefreshError(
            "no se encontró un único installeruser en Identity para este tenant"
        )
    password = generate_temp_password()
    try:
        await client.identity_reset_user_password(str(installer["ID"]), password)
    except CyberArkError as e:
        raise LicenseRefreshError(
            f"no se pudo resetear installeruser (¿falta el derecho User Management?): {e}"
        ) from e
    response = await runner(
        {
            "vaultHost": vault_host,
            "user": str(installer["Username"]),
            "password": password,
            "types": list(DEFAULT_TYPES),
        }
    )
    if not response.get("ok"):
        detail = str(response.get("error") or "sin detalle").replace(password, "***")
        # lo que imprimió el .exe suele decir la causa (credenciales, red, DLL)
        # (sin las líneas de traza `at ...`, que tapan el mensaje y no aportan)
        lines = [
            ln.strip()
            for ln in str(response.get("stdout") or "").replace(password, "***").splitlines()
            if ln.strip() and not ln.strip().startswith("at ")
        ]
        out = " | ".join(lines)
        if out:
            detail += f" -- salida: {out[-900:]}"
        raise LicenseRefreshError(f"el helper falló: {detail}")
    try:
        return parse_get_license_output(str(response.get("stdout") or ""))
    except LicenseParseError as e:
        raise LicenseRefreshError(f"no se pudo interpretar la salida del Vault: {e}") from e


def store_license(tenant: Tenant, lic: VaultLicense, operator: str) -> None:
    """Paso 3: deja en el tenant lo leído (último valor, con su `captured_at`)."""
    tenant.license_expiration = lic.expiration
    tenant.license_expiration_raw = lic.expiration_raw
    tenant.license_vault_types = [
        {
            "name": t.name,
            "description": t.description,
            "licensed": t.licensed,
            "existing": t.existing,
            "logged_on": t.logged_on,
        }
        for t in lic.types
    ]
    tenant.license_captured_at = datetime.now(UTC)
    tenant.license_captured_by = operator[:100]
    tenant.license_source = "vault"


def set_manual_expiration(tenant: Tenant, expiration: datetime, operator: str) -> None:
    """Fecha de expiración cargada a mano (por ejemplo la que muestra el script de
    CyberArk o el portal). No toca el Vault ni resetea nada. Pisa lo leído antes."""
    tenant.license_expiration = expiration
    tenant.license_expiration_raw = "manual"
    tenant.license_vault_types = None
    tenant.license_captured_at = datetime.now(UTC)
    tenant.license_captured_by = operator[:100]
    tenant.license_source = "manual"


def clear_expiration(tenant: Tenant) -> None:
    tenant.license_expiration = None
    tenant.license_expiration_raw = None
    tenant.license_vault_types = None
    tenant.license_captured_at = None
    tenant.license_captured_by = None
    tenant.license_source = None
