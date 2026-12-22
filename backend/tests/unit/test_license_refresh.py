"""license_refresh -- flujo reset de installeruser -> helper -> parseo -> guardado,
con el cliente de Identity y el helper simulados."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.license_refresh import (
    LicenseRefreshError,
    fetch_vault_license,
    store_license,
    vault_host_for,
)
from app.cyberark.errors import CyberArkError
from tests.unit.test_vault_license import STDOUT

TENANT = SimpleNamespace(pvwa_url="https://pamlab.privilegecloud.cyberark.cloud")


class FakeClient:
    def __init__(self, installer: Any = None, reset_error: Exception | None = None) -> None:
        self.installer = (
            {"ID": "uuid-1", "Username": "installeruser@cyberark.cloud.52532"}
            if installer is None
            else installer
        )
        self.reset_error = reset_error
        self.reset_calls: list[tuple[str, str]] = []

    async def identity_find_installer_user(self) -> dict[str, Any] | None:
        return self.installer or None

    async def identity_reset_user_password(self, user_id: str, new_password: str) -> None:
        if self.reset_error:
            raise self.reset_error
        self.reset_calls.append((user_id, new_password))


def runner_ok(seen: list[dict[str, Any]]):
    async def run(payload: dict[str, Any]) -> dict[str, Any]:
        seen.append(payload)
        return {"ok": True, "exitCode": 0, "stdout": STDOUT, "error": ""}

    return run


def test_vault_host_sale_del_pvwa_url():
    assert vault_host_for(TENANT) == "vault-pamlab.privilegecloud.cyberark.cloud"  # type: ignore[arg-type]


def test_vault_host_rechaza_urls_que_no_son_privilege_cloud():
    with pytest.raises(LicenseRefreshError):
        vault_host_for(SimpleNamespace(pvwa_url="https://pvwa.cliente.local/PasswordVault"))  # type: ignore[arg-type]


async def test_flujo_completo_resetea_ejecuta_y_parsea():
    client, seen = FakeClient(), []
    lic = await fetch_vault_license(TENANT, client, runner=runner_ok(seen))  # type: ignore[arg-type]
    assert [t.name for t in lic.types] == ["EPVUser", "CPM", "PSM"]
    assert lic.expiration == datetime(1963, 11, 24, 14, 31, 44)
    # la misma contraseña que se puso es la que recibe el helper
    ((user_id, password),) = client.reset_calls
    assert user_id == "uuid-1"
    assert seen[0]["password"] == password
    assert seen[0]["user"] == "installeruser@cyberark.cloud.52532"
    assert seen[0]["vaultHost"] == "vault-pamlab.privilegecloud.cyberark.cloud"


async def test_sin_installeruser_no_resetea_nada():
    client = FakeClient(installer={})
    client.installer = {}
    seen: list[dict[str, Any]] = []
    with pytest.raises(LicenseRefreshError, match="installeruser"):
        await fetch_vault_license(TENANT, client, runner=runner_ok(seen))  # type: ignore[arg-type]
    assert client.reset_calls == [] and seen == []


async def test_falla_el_reset_y_no_se_llama_al_helper():
    client = FakeClient(reset_error=CyberArkError("sin permiso"))
    seen: list[dict[str, Any]] = []
    with pytest.raises(LicenseRefreshError, match="User Management"):
        await fetch_vault_license(TENANT, client, runner=runner_ok(seen))  # type: ignore[arg-type]
    assert seen == []


async def test_error_del_helper_no_filtra_la_contrasena():
    client = FakeClient()

    async def run(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": False,
            "exitCode": 1,
            "stdout": "",
            "error": f"falló con {payload['password']}",
        }

    with pytest.raises(LicenseRefreshError) as exc:
        await fetch_vault_license(TENANT, client, runner=run)  # type: ignore[arg-type]
    assert client.reset_calls[0][1] not in str(exc.value)
    assert "***" in str(exc.value)


async def test_error_del_helper_incluye_la_salida_del_exe_sin_la_contrasena():
    client = FakeClient()

    async def run(payload: dict[str, Any]) -> dict[str, Any]:
        out = f"Connecting...\nExtra details: no se pudo con {payload['password']}\n"
        return {"ok": False, "exitCode": -1, "stdout": out, "error": "termino con codigo -1."}

    with pytest.raises(LicenseRefreshError) as exc:
        await fetch_vault_license(TENANT, client, runner=run)  # type: ignore[arg-type]
    msg = str(exc.value)
    assert "Extra details" in msg and "***" in msg
    assert client.reset_calls[0][1] not in msg


async def test_salida_ilegible_del_vault_es_error_controlado():
    client = FakeClient()

    async def run(payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "exitCode": 0, "stdout": "Extra details: Authentication failed"}

    with pytest.raises(LicenseRefreshError, match="interpretar"):
        await fetch_vault_license(TENANT, client, runner=run)  # type: ignore[arg-type]


async def test_store_license_deja_fecha_tabla_y_captured_at():
    client, seen = FakeClient(), []
    lic = await fetch_vault_license(TENANT, client, runner=runner_ok(seen))  # type: ignore[arg-type]
    t = SimpleNamespace()
    store_license(t, lic, "alex")  # type: ignore[arg-type]
    assert t.license_expiration == datetime(1963, 11, 24, 14, 31, 44)
    assert t.license_expiration_raw == "24-11-1963 14:31:44"
    assert t.license_captured_by == "alex"
    assert t.license_captured_at is not None
    assert t.license_vault_types[0] == {
        "name": "EPVUser",
        "description": "Enterprise Password Vault End User",
        "licensed": 500,
        "existing": 11,
        "logged_on": 1,
    }
