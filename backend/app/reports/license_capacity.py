"""Capacidad de licencias de Privilege Cloud por tipo de usuario.

Equivalente por REST del modo `CapacityReport` del script de CyberArk
`Get-UserTypesAndUsersLoginActivity.ps1` (ver
`docs/specs/license-capacity-login-activity.md`). Ese script usa
`VaultOperationsTester.exe` por el puerto 1858 del Vault, con una credencial
local del Vault; aquí sólo sale lo que entrega la API con el service account:

- `GET /API/licenses/pcloud/`: licenciados (`total`) y en uso (`used`) por
  tipo, como texto (`"11"`), más un resumen general.
- `GET /API/ComponentsMonitoringSummary`: usuarios activos del PVWA (un total
  del tenant, no por tipo).

**No hay fecha de expiración de la licencia por REST** (sondeo contra
`lab`, 2026-11-19: ni `/API/licenses/pcloud/`, ni `/API/Server`, ni
`/API/licenses`, ni la pantalla "License usage" del portal la traen). Sólo
sale del Vault por el puerto 1858. El reporte lo dice en la meta; no la
inventa ni la estima.
"""

from __future__ import annotations

from typing import Any

from app.cyberark import CyberArkClient, CyberArkError
from app.reports.base import Column, Report, ReportResult

_COLUMNS = [
    Column("categoria", "Categoría"),
    Column("tipo", "Tipo de licencia"),
    Column("licenciados", "Licenciados", "number"),
    Column("enUso", "En uso", "number"),
    Column("disponibles", "Disponibles", "number"),
    Column("porcentaje", "% de uso", "number"),
]

_AVISO_VENCIMIENTO = (
    "La fecha de expiración no sale por la API REST; sólo la entrega el Vault por "
    "el puerto 1858. Aún no está cargada para este tenant (ingrésela en Tenants)."
)


def _to_int(value: Any) -> int | None:
    """La API manda los números como texto (`"11"`) y a veces vacíos o nulos."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def compute_license_capacity(license_report: dict[str, Any]) -> list[dict[str, Any]]:
    """Una fila por elemento de `licensesData[*].licencesElements` (sic: la API
    escribe `licences`), en el orden de la API."""
    rows: list[dict[str, Any]] = []
    for group in license_report.get("licensesData") or []:
        if not isinstance(group, dict):
            continue
        categoria = group.get("licenseSubCategory")
        for el in group.get("licencesElements") or []:
            if not isinstance(el, dict):
                continue
            used = _to_int(el.get("used"))
            total = _to_int(el.get("total"))
            rows.append(
                {
                    "categoria": categoria,
                    "tipo": el.get("name"),
                    "licenciados": total,
                    "enUso": used,
                    "disponibles": total - used if total is not None and used is not None else None,
                    "porcentaje": round(used / total * 100, 1)
                    if total and used is not None
                    else None,
                }
            )
    return rows


def pvwa_active_users(summary: dict[str, Any] | None) -> int | None:
    """Usuarios activos del PVWA (`ComponentSpecificStat` del componente PVWA
    de `ComponentsMonitoringSummary`). Total del tenant, no por tipo."""
    for comp in (summary or {}).get("Components") or []:
        if isinstance(comp, dict) and comp.get("ComponentID") == "PVWA":
            return _to_int(comp.get("ComponentSpecificStat"))
    return None


def _add_expiration(meta: dict[str, Any], stored: dict[str, Any] | None) -> None:
    """Fecha de expiración guardada en el tenant (última lectura del Vault, ver
    `app.core.license_refresh`). Sin lectura, avisa por qué no hay fecha."""
    expiration = (stored or {}).get("expiration")
    if not expiration:
        meta["aviso_vencimiento"] = _AVISO_VENCIMIENTO
        return
    manual = (stored or {}).get("source") == "manual"
    # la fecha manual no tiene hora; la del Vault sí (UTC)
    meta["expiracion_licencia"] = (
        f"{expiration:%Y-%m-%d}" if manual else f"{expiration:%Y-%m-%d %H:%M} UTC"
    )
    captured = (stored or {}).get("captured_at")
    if captured:
        origen = "cargada a mano" if manual else "leída del Vault"
        meta["expiracion_origen"] = f"{origen} el {captured:%Y-%m-%d %H:%M} UTC"


def _tenant_params(tenant: Any) -> dict[str, Any]:
    return {
        "_vault_license": {
            "expiration": getattr(tenant, "license_expiration", None),
            "captured_at": getattr(tenant, "license_captured_at", None),
            "source": getattr(tenant, "license_source", None),
        }
    }


async def _run(client: CyberArkClient, params: dict[str, Any]) -> ReportResult:
    license_report = await client.get_license_report()
    meta: dict[str, Any] = {}
    try:
        summary = await client.components_monitoring_summary()
    except CyberArkError:
        summary = None
        meta["aviso_conectados"] = "No se pudo consultar los usuarios activos del PVWA."

    rows = compute_license_capacity(license_report)

    resumen = license_report.get("optionalSummary") or {}
    usado, total = _to_int(resumen.get("used")), _to_int(resumen.get("total"))
    meta["consumo_total"] = (
        f"{usado} de {total}" if usado is not None and total is not None else "no disponible"
    )
    activos = pvwa_active_users(summary)
    if activos is not None:
        meta["usuarios_activos_pvwa"] = activos
    _add_expiration(meta, params.get("_vault_license"))
    return ReportResult(columns=_COLUMNS, rows=rows, meta=meta)


report = Report(
    name="license-capacity",
    category="Identity y Licencias",
    label="Capacidad de licencias",
    description=(
        "Licencias de Privilege Cloud por tipo de usuario: licenciadas, en uso y "
        "disponibles, con el consumo total y los usuarios activos del PVWA. La fecha "
        "de expiración es la última leída del Vault (no sale por la API REST)."
    ),
    run=_run,
    tenant_params=_tenant_params,
)
