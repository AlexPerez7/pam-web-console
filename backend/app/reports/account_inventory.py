"""Inventario detallado de cuentas: gestión automática, estado del CPM y
últimas fechas de cambio/verificación/reconciliación.

Portado de `Account_Inventory_Export.ps1` — pero sin el `get_account`
por cuenta: las fechas de `secretManagement` ya vienen en el listado.

`account-inventory-full` (más abajo, `heavy=True`) suma último acceso y
falla de cambio/verificación con su motivo real -- comparado el
2026-09-24 contra el reporte nativo "Privileged Accounts Inventory" del
PVWA (`InventoryReports.InventoryReportUI`), que sí trae esos campos
(y "Group name", que este reporte NO reproduce -- sin resolver de dónde
sale, no parece venir de `Activities`). El nativo los arma con datos que
el Vault trackea internamente; aquí se reconstruyen con el mismo fan-out
de `Activities` por cuenta que ya usan `target_inactivity.py`/
`account_activity.py` (mismo costo, por eso es un reporte `heavy`
aparte y no el `account-inventory` liviano de siempre).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, date, datetime, time
from typing import Any

from app.cyberark import CyberArkClient
from app.reports._activities import all_account_activities
from app.reports.base import Column, Param, Report, ReportResult

_COLUMNS = [
    Column("id", "Account ID"),
    Column("name", "Nombre"),
    Column("userName", "Usuario"),
    Column("address", "Address"),
    Column("platformId", "Plataforma"),
    Column("windowsKind", "Cuenta Windows"),
    Column("safeName", "Safe"),
    Column("secretType", "Tipo"),
    Column("autoManaged", "Gestión automática", "bool"),
    Column("cpmStatus", "Estado CPM"),
    Column("manualReason", "Motivo (si manual)"),
    Column("lastModified", "Último cambio", "date"),
    Column("lastVerified", "Última verificación", "date"),
    Column("lastReconciled", "Última reconciliación", "date"),
    Column("createdTime", "Creada", "date"),
    Column("createdMonth", "Mes de creación"),
]


def _created_month(epoch: Any) -> str | None:
    """`createdTime` (epoch en segundos) -> "AAAA-MM" en UTC, o None."""
    if not epoch:
        return None
    try:
        return datetime.fromtimestamp(int(epoch), tz=UTC).strftime("%Y-%m")
    except (ValueError, OSError, OverflowError):
        return None


def _parse_day(value: Any, key: str) -> date | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"'{key}' debe tener formato AAAA-MM-DD (ej. 2026-01-01).") from exc


def filter_created_between(
    rows: list[dict[str, Any]], created_from: date | None, created_to: date | None
) -> list[dict[str, Any]]:
    """Cuentas creadas entre las dos fechas (ambas inclusive, UTC), ordenadas
    por fecha de creación. Sin ninguna fecha devuelve las filas tal cual.
    Con algún límite, las cuentas sin `createdTime` quedan fuera."""
    if created_from is None and created_to is None:
        return rows
    lo = (
        int(datetime.combine(created_from, time.min, tzinfo=UTC).timestamp())
        if created_from
        else None
    )
    hi = int(datetime.combine(created_to, time.max, tzinfo=UTC).timestamp()) if created_to else None
    kept = [
        r
        for r in rows
        if r["createdTime"]
        and (lo is None or r["createdTime"] >= lo)
        and (hi is None or r["createdTime"] <= hi)
    ]
    return sorted(kept, key=lambda r: r["createdTime"])


def _keyword_alternatives(raw: Any) -> list[list[str]]:
    """`"win-loc, unix"` -> `[["win", "loc"], ["unix"]]`. La coma/`;` separa
    alternativas (basta una); dentro de cada una, `-`, `_`, `*`, `.` y espacios
    separan las palabras clave."""
    alts = []
    for chunk in re.split(r"[,;]", str(raw or "")):
        tokens = [t for t in re.split(r"[-_*.\s]+", chunk.lower()) if t]
        if tokens:
            alts.append(tokens)
    return alts


def keyword_match(value: Any, alternatives: list[list[str]]) -> bool:
    """Coincidencia por palabra clave, sin mayúsculas y en cualquier parte del
    valor: todas las palabras de una alternativa deben aparecer, en ese orden
    (`win-loc` encuentra `WinServerLocal` o `WIN-LOCAL`, pero no `LocalWin`).
    Sin alternativas no filtra."""
    if not alternatives:
        return True
    text = str(value or "").lower()
    for tokens in alternatives:
        pos = 0
        for t in tokens:
            i = text.find(t, pos)
            if i < 0:
                break
            pos = i + len(t)
        else:
            return True
    return False


def filter_by_keywords(
    rows: list[dict[str, Any]],
    safe: Any = None,
    platform: Any = None,
    windows: Any = None,
) -> list[dict[str, Any]]:
    """Filtra por palabra clave en el safe y/o en la plataforma, y por tipo de
    cuenta Windows (`Locales` / `De dominio`; deja fuera las que no son
    Windows). Con varios filtros deben cumplirse todos."""
    safes, plats = _keyword_alternatives(safe), _keyword_alternatives(platform)
    kind = {WIN_LOCAL: "Local", WIN_DOMAIN: "Dominio"}.get(str(windows or ""))
    if not safes and not plats and kind is None:
        return rows
    return [
        r
        for r in rows
        if keyword_match(r["safeName"], safes)
        and keyword_match(r["platformId"], plats)
        and (kind is None or r["windowsKind"] == kind)
    ]


WIN_LOCAL = "Locales"
WIN_DOMAIN = "De dominio"

# Plataforma Windows: `win`/`wnd` al inicio de una palabra del Platform ID
# (WinServerLocal, TIV-WIN-LOC, PRD-OPS-WND-...), pero no en medio
# (PRD-OPS-SOLARWINDS).
_WINDOWS_PLATFORM_RE = re.compile(r"(^|[-_.])(win|wnd)", re.IGNORECASE)


def windows_kind(account: dict[str, Any]) -> str | None:
    """`"local"` / `"domain"` para una cuenta de plataforma Windows; `None` si
    la plataforma no es Windows. La cuenta de dominio es la que tiene
    «Remote Machines» (`remoteMachinesAccess`): las locales no lo tienen
    (comprobado en Globex, 2026-12-21: 0 de 396 locales, 36 de 40 de
    dominio; las de dominio sin ese dato se ven como locales)."""
    if not _WINDOWS_PLATFORM_RE.search(str(account.get("platformId") or "")):
        return None
    rma = account.get("remoteMachinesAccess") or {}
    has_remote = bool(str(rma.get("remoteMachines") or "").strip()) or bool(
        rma.get("accessRestrictedToRemoteMachines")
    )
    return "domain" if has_remote else "local"


def compute_account_inventory(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for a in accounts:
        sm = a.get("secretManagement") or {}
        rows.append(
            {
                "id": a.get("id"),
                "name": a.get("name"),
                "userName": a.get("userName"),
                "address": a.get("address"),
                "platformId": a.get("platformId"),
                "windowsKind": {"local": "Local", "domain": "Dominio"}.get(windows_kind(a) or ""),
                "safeName": a.get("safeName"),
                "secretType": a.get("secretType"),
                "autoManaged": bool(sm.get("automaticManagementEnabled")),
                "cpmStatus": sm.get("status"),
                "manualReason": sm.get("manualManagementReason"),
                "lastModified": sm.get("lastModifiedTime") or sm.get("lastModifiedDateTime"),
                "lastVerified": sm.get("lastVerifiedTime") or sm.get("lastVerifiedDateTime"),
                "lastReconciled": sm.get("lastReconciledTime"),
                "createdTime": a.get("createdTime"),
                "createdMonth": _created_month(a.get("createdTime")),
            }
        )
    return rows


async def _run(client: CyberArkClient, params: dict[str, Any]) -> ReportResult:
    created_from = _parse_day(params.get("created_from"), "Creadas desde")
    created_to = _parse_day(params.get("created_to"), "Creadas hasta")
    accounts = await client.list_accounts()
    rows = filter_created_between(compute_account_inventory(accounts), created_from, created_to)
    rows = filter_by_keywords(
        rows, params.get("safe"), params.get("platform"), params.get("windows")
    )
    managed = sum(1 for r in rows if r["autoManaged"])
    failed = sum(1 for r in rows if str(r["cpmStatus"] or "").lower() in ("failure", "failed"))
    meta: dict[str, Any] = {"total": len(rows), "gestion_automatica": managed, "en_falla": failed}
    if created_from or created_to:
        # resumen por mes de creación (AAAA-MM -> cantidad), para segmentar
        by_month = Counter(r["createdMonth"] for r in rows)
        meta.update({f"creadas_{m}": n for m, n in sorted(by_month.items())})
    return ReportResult(columns=_COLUMNS, rows=rows, meta=meta)


def _xlsx(data: dict[str, Any], tenant_name: str) -> bytes:
    # import diferido: openpyxl sólo hace falta al exportar
    from app.reports.xlsx import build_account_inventory_xlsx

    return build_account_inventory_xlsx(data, tenant_name)


report = Report(
    name="account-inventory",
    category="Cuentas",
    label="Inventario detallado de cuentas",
    description=(
        "Todas las cuentas del tenant con estado de gestión del CPM y últimas "
        "fechas de cambio / verificación / reconciliación. Con «Creadas desde / "
        "hasta» lista sólo las cuentas creadas en ese período, por mes de creación. "
        "«Safe» y «Plataforma» filtran por palabra clave (no hace falta el nombre exacto)."
    ),
    run=_run,
    xlsx=_xlsx,
    params=[
        Param(
            "safe",
            "Safe",
            help="opcional — palabra clave en cualquier parte del nombre (ej. prod); coma = o",
            advanced=True,
        ),
        Param(
            "platform",
            "Plataforma",
            help="opcional — palabras clave en orden (ej. win-loc); coma = o",
            advanced=True,
        ),
        Param(
            "windows",
            "Cuentas Windows",
            "select",
            options=[WIN_LOCAL, WIN_DOMAIN],
            help="opcional — sólo plataformas Windows; las de dominio son las con Remote Machines",
            advanced=True,
        ),
        Param(
            "created_from",
            "Creadas desde",
            "date",
            help="opcional — inclusive",
            advanced=True,
        ),
        Param(
            "created_to",
            "Creadas hasta",
            "date",
            help="opcional — inclusive",
            advanced=True,
        ),
    ],
)


# --- account-inventory-full: suma último acceso + falla real de cambio/ --- #
# --- verificación, vía el mismo fan-out de Activities que Batch 4 ------- #

_FAIL_RE = re.compile(r"fail", re.IGNORECASE)
_CONNECT_RE = re.compile(r"PSM Connect|^Connect$")
_RETRIEVAL_RE = re.compile(r"Show Password|Copy Password")


def _classify_failure_kind(action: str) -> str | None:
    """Mismo criterio que `frontend/src/lib/activityClassify.ts` `classify()`
    -- no se reusa esa lógica (TS, no Python), pero es intencionalmente
    idéntica para que "falla de cambio" signifique lo mismo en toda la app."""
    a = action.lower()
    if "verif" in a:
        return "verify"
    if "reconcil" in a:
        return "reconcile"
    if "change" in a or "cambio" in a:
        return "change"
    return None


_FULL_COLUMNS = [
    *_COLUMNS,
    Column("lastAccess", "Último acceso", "date"),
    Column("lastAccessBy", "Último acceso por"),
    Column("changeFailure", "Falla de cambio", "bool"),
    Column("verificationFailure", "Falla de verificación", "bool"),
    Column("failureReason", "Motivo de la falla"),
]


def compute_account_inventory_full(
    accounts: list[dict[str, Any]], activities_by_id: dict[str, list[Any] | None]
) -> list[dict[str, Any]]:
    rows = compute_account_inventory(accounts)
    for row in rows:
        acc_id = str(row["id"] or "")
        acts = activities_by_id.get(acc_id) or []

        last_connect: int | None = None
        last_connect_by: str | None = None
        last_retrieval: int | None = None
        last_retrieval_by: str | None = None
        for a in acts:
            date = a.get("Date")
            if not date:
                continue
            action = str(a.get("Action") or "")
            if _CONNECT_RE.search(action) and (last_connect is None or date > last_connect):
                last_connect, last_connect_by = int(date), a.get("User")
            elif _RETRIEVAL_RE.search(action) and (last_retrieval is None or date > last_retrieval):
                last_retrieval, last_retrieval_by = int(date), a.get("User")

        last_access: int | None
        last_access_by: str | None
        if last_connect is not None and (last_retrieval is None or last_connect >= last_retrieval):
            last_access, last_access_by = last_connect, last_connect_by
        else:
            last_access, last_access_by = last_retrieval, last_retrieval_by

        failure = last_cpm_failure(acts)
        kind = failure["kind"] if failure else None

        row["lastAccess"] = last_access
        row["lastAccessBy"] = last_access_by
        row["changeFailure"] = kind == "change"
        row["verificationFailure"] = kind == "verify"
        row["failureReason"] = failure["reason"] if failure else None
    return rows


def last_cpm_failure(acts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """La falla del CPM más reciente de una cuenta -- `{"kind", "reason",
    "date"}` (`kind` = change/verify/reconcile) o `None` si no hay ninguna.
    La comparten `account-inventory-full` y `non-rotating-accounts`.

    La falla más reciente con "fail" en el Action Y clasificable como
    change/verify/reconcile determina el tipo. No alcanza con "fail" en el
    Action: Globex tiene MUCHAS actividades de fallas de sesión PSM
    (PSMSR280E/605E/etc, componentes que se cuelgan, timeouts) que también
    dicen "fail" y no son del CPM para nada -- confirmado con datos reales
    (2026-09-24, 429 de 1892 cuentas tenían una falla de sesión PSM más
    reciente que tapaba el motivo real). Se sigue buscando hacia atrás
    hasta encontrar una que sí sea del CPM, en vez de quedarse con la
    primera que diga "fail"."""
    fails = sorted(
        (a for a in acts if a.get("Date") and _FAIL_RE.search(str(a.get("Action") or ""))),
        key=lambda a: a["Date"],
        reverse=True,
    )
    for a in fails:
        kind = _classify_failure_kind(str(a.get("Action") or ""))
        if kind is None:
            continue
        return {"kind": kind, "reason": a.get("Reason") or a.get("Action"), "date": a.get("Date")}
    return None


async def _run_full(client: CyberArkClient, _params: dict[str, Any]) -> ReportResult:
    accounts = await client.list_accounts()
    activities = await all_account_activities(client, accounts)
    rows = compute_account_inventory_full(accounts, activities)
    errors = sum(1 for v in activities.values() if v is None)
    return ReportResult(
        columns=_FULL_COLUMNS,
        rows=rows,
        meta={"total": len(rows), "cuentas_con_error": errors},
    )


report_full = Report(
    name="account-inventory-full",
    category="Cuentas",
    label="Inventario de cuentas (completo)",
    description=(
        "Igual al Inventario detallado, más último acceso y el motivo real de la "
        "última falla de cambio o verificación."
    ),
    run=_run_full,
    heavy=True,
)
