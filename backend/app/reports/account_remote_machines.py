"""Máquinas remotas por cuenta: una fila por cuenta x máquina remota.

Pensado para las cuentas de dominio, cuyo `remoteMachinesAccess` lista los
hosts donde se pueden usar. Sale del mismo listado de cuentas que el
inventario (sin llamadas por cuenta), así que no es `heavy`. No repite lo
que ya traen los otros reportes de cuentas (estado del CPM, fechas,
miembros del Safe): sólo identifica la cuenta y detalla sus máquinas.
Las cuentas sin máquinas remotas no aparecen.
"""

from __future__ import annotations

from typing import Any

from app.cyberark import CyberArkClient
from app.domain.accounts import account_remote_machines
from app.reports.base import Column, Report, ReportResult

_COLUMNS = [
    Column("name", "Nombre"),
    Column("userName", "Usuario"),
    Column("platformId", "Plataforma"),
    Column("safeName", "Safe"),
    Column("remoteMachine", "Máquina remota"),
    Column("accessRestricted", "Acceso restringido a estas máquinas", "bool"),
]


def compute_account_remote_machines(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for a in accounts:
        rma = a.get("remoteMachinesAccess") or {}
        restricted = bool(rma.get("accessRestrictedToRemoteMachines"))
        for machine in account_remote_machines(a):
            rows.append(
                {
                    "name": a.get("name"),
                    "userName": a.get("userName"),
                    "platformId": a.get("platformId"),
                    "safeName": a.get("safeName"),
                    "remoteMachine": machine,
                    "accessRestricted": restricted,
                }
            )
    rows.sort(
        key=lambda r: (
            str(r["safeName"] or "").lower(),
            str(r["name"] or "").lower(),
            r["remoteMachine"].lower(),
        )
    )
    return rows


async def _run(client: CyberArkClient, _params: dict[str, Any]) -> ReportResult:
    accounts = await client.list_accounts()
    rows = compute_account_remote_machines(accounts)
    with_machines = {(r["safeName"], r["name"]) for r in rows}
    return ReportResult(
        columns=_COLUMNS,
        rows=rows,
        meta={"cuentas_con_maquinas": len(with_machines), "total": len(rows)},
    )


report = Report(
    name="account-remote-machines",
    category="Cuentas",
    label="Máquinas remotas por cuenta",
    description=(
        "Una fila por cuenta y máquina remota (típico de cuentas de dominio), "
        "con la plataforma, el Safe y si el acceso está restringido a esas máquinas."
    ),
    run=_run,
)
