"""Actividad de login de los usuarios del Vault, por tipo de usuario.

Equivalente por REST del modo `DetailedReport` del script de CyberArk
`Get-UserTypesAndUsersLoginActivity.ps1` (ver
`docs/specs/license-capacity-login-activity.md`): último login exitoso
(`lastSuccessfulLoginDate` del Vault, no el `LastLogin` de Identity que usa
`license-candidates`) e inactividad según un umbral de días.

`GET /API/Users?ExtendedDetails=true` NO trae `lastSuccessfulLoginDate`
(sondeo contra `lab`, 2026-11-19: 0 de 43); sólo lo trae el detalle
`GET /API/Users/{id}`. Por eso hay una llamada por usuario de los tipos
elegidos y el reporte es `heavy=True` (job ARQ).

Los usuarios SIN `userType` (típicamente cuentas de componente de una licencia
anterior que soportaba más tipos) salen siempre, con un hallazgo. A
diferencia del script, no hace falta consultar tipo por tipo: se listan todos
los usuarios de una vez.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.cyberark import CyberArkClient, CyberArkError
from app.reports.base import Column, Param, Report, ReportResult, multi_values

# Los tipos que consulta el script de CyberArk: es el valor por defecto, para
# que el reporte coincida con el original.
SCRIPT_TYPES = [
    "EPVUser",
    "EPVUserLite",
    "BasicUser",
    "ExtUser",
    "BizUser",
    "AIMAccount",
    "AppProvider",
    "CCP",
    "CCPEndpoints",
    "CPM",
    "PSM",
]
# Tipos que el tenant tiene pero el script ignora (usuarios internos de
# CyberArk, cuentas de servicio, etc.): se ofrecen, apagados por defecto.
OTHER_TYPES = [
    "Built-InAdmins",
    "CyberArkServiceUser",
    "DAPService",
    "ENE",
    "Install",
    "PVWA",
    "SaaSSRV",
    "Telemetry",
]
ALL_TYPES = SCRIPT_TYPES + OTHER_TYPES

# Los únicos tipos que consumen una licencia de usuario de CyberArk (mismo
# criterio que `license-candidates`).
_LICENSED_TYPES = {"EPVUser", "ExtUser"}
_NO_TYPE = "(sin tipo)"
_NO_TYPE_FINDING = "Sin tipo de usuario (la licencia podría no soportar el tipo anterior)"

_COLUMNS = [
    Column("username", "Usuario"),
    Column("userType", "Tipo de usuario"),
    Column("componentUser", "Usuario de componente", "bool"),
    Column("consumeLicencia", "Consume licencia", "bool"),
    Column("source", "Origen"),
    Column("habilitado", "Habilitado", "bool"),
    Column("suspendido", "Suspendido", "bool"),
    Column("lastLogin", "Último login", "date"),
    Column("daysSinceLogin", "Días sin login", "number"),
    Column("inactivo", "Inactivo", "bool"),
    Column("hallazgo", "Hallazgo"),
]


def _epoch(value: Any) -> int | None:
    """`lastSuccessfulLoginDate` (epoch en segundos, número o texto) -> int.
    None si falta, no es numérico o es 0 (nunca inició sesión)."""
    try:
        epoch = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return epoch if epoch > 0 else None


def compute_user_login_activity(
    users: list[dict[str, Any]],
    details: dict[str, dict[str, Any] | None],
    inactive_days: int,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Una fila por usuario. `details` mapea el `id` del usuario a su detalle
    (`None` si no se pudo consultar). Nunca inició sesión => inactivo, como el
    script. Primero los inactivos, de más a menos días sin login."""
    now = now or datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    for u in users:
        uid = str(u.get("id"))
        user_type = u.get("userType") or None
        detail = details.get(uid)
        if detail is None:
            last = None
            inactivo: bool | None = None
            days = None
        else:
            last = _epoch(detail.get("lastSuccessfulLoginDate"))
            if last is None:
                inactivo, days = True, None
            else:
                days = (now - datetime.fromtimestamp(last, tz=UTC)).days
                inactivo = days > inactive_days
        hallazgos = []
        if user_type is None:
            hallazgos.append(_NO_TYPE_FINDING)
        if detail is None:
            hallazgos.append("No se pudo consultar el detalle del usuario")
        rows.append(
            {
                "username": u.get("username") or u.get("userName"),
                "userType": user_type or _NO_TYPE,
                "componentUser": bool(u.get("componentUser")),
                "consumeLicencia": user_type in _LICENSED_TYPES,
                "source": u.get("source"),
                "habilitado": u.get("enableUser"),
                "suspendido": u.get("suspended"),
                "lastLogin": last,
                "daysSinceLogin": days,
                "inactivo": inactivo,
                "hallazgo": "; ".join(hallazgos) or None,
            }
        )
    rows.sort(
        key=lambda r: (
            r["inactivo"] is not True,
            -(r["daysSinceLogin"] if r["daysSinceLogin"] is not None else 10**9),
        )
    )
    return rows


def select_users(users: list[dict[str, Any]], types: set[str]) -> list[dict[str, Any]]:
    """Usuarios de los tipos elegidos; los que no tienen tipo entran siempre."""
    return [u for u in users if not u.get("userType") or u.get("userType") in types]


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    por_tipo: dict[str, int] = {}
    for r in rows:
        por_tipo[r["userType"]] = por_tipo.get(r["userType"], 0) + 1
    return {
        "usuarios": len(rows),
        "por_tipo": ", ".join(f"{k}: {v}" for k, v in sorted(por_tipo.items())) or "ninguno",
        "inactivos": sum(1 for r in rows if r["inactivo"] is True),
        "nunca_iniciaron_sesion": sum(
            1 for r in rows if r["inactivo"] is True and r["lastLogin"] is None
        ),
        "sin_tipo": sum(1 for r in rows if r["userType"] == _NO_TYPE),
    }


async def _run(client: CyberArkClient, params: dict[str, Any]) -> ReportResult:
    inactive_days = int(params.get("inactive_days") or 60)
    types = multi_values(params, "tipos", ALL_TYPES) or set(SCRIPT_TYPES)

    users = [u for u in await client.list_users() if isinstance(u, dict)]
    selected = select_users(users, types)

    async def _detail(u: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        uid = str(u.get("id"))
        try:
            return uid, await client.get_user(uid)
        except CyberArkError:
            return uid, None

    details = dict(await asyncio.gather(*(_detail(u) for u in selected)))
    rows = compute_user_login_activity(selected, details, inactive_days)

    meta: dict[str, Any] = {**_summary(rows), "umbral_dias": inactive_days}
    omitidos = sum(1 for d in details.values() if d is None)
    if omitidos:
        meta["aviso"] = f"No se pudo consultar el detalle de {omitidos} usuario(s)."
    return ReportResult(columns=_COLUMNS, rows=rows, meta=meta)


report = Report(
    name="user-login-activity",
    category="Identity y Licencias",
    label="Actividad de login de usuarios",
    description=(
        "Último login de cada usuario del Vault por tipo de usuario, con los inactivos "
        "según un umbral de días y los usuarios sin tipo. Equivale al reporte detallado "
        "de la herramienta de CyberArk."
    ),
    run=_run,
    heavy=True,
    params=[
        Param(
            "inactive_days",
            "Días sin login",
            "number",
            required=False,
            help="umbral (default 60)",
        ),
        Param(
            "tipos",
            "Tipos de usuario",
            "multiselect",
            required=False,
            options=ALL_TYPES,
            help="vacío = los tipos que consulta la herramienta de CyberArk",
        ),
    ],
)
