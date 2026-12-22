"""Detalle de actividades (una fila por evento) de las cuentas que coincidan
con un patrón -- ver `docs/specs/account-activities-detail.md`. Pensado para
auditorías: "logs y checkout de las cuentas de Brasil (sigla BR)".

Lee el mismo `GET /Accounts/{id}/Activities` que `account-activity` y
`target-inactivity`, pero sin resumirlo. `heavy=True`: 1 request por cuenta
filtrada (no por todas las del tenant), corre como job ARQ.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.cyberark import CyberArkClient
from app.reports._activities import all_account_activities
from app.reports.base import Column, Param, Report, ReportResult, multi_values

FIELD_LABELS = {
    "name": "Nombre de cuenta",
    "address": "Address",
    "safeName": "Safe",
    "platformId": "Plataforma",
    "userName": "Usuario",
}
MODE_CONTAINS = "Contiene"
MODE_WHOLE_WORD = "Sigla completa"

_TOKEN_SPLIT = re.compile(r"[^0-9A-Za-z]+")
_CONNECT_RE = re.compile(r"PSM Connect|^Connect$")
_RETRIEVAL_RE = re.compile(r"Show Password|Copy Password|Retrieve")

CAT_CONNECT = "Conexión PSM"
CAT_RETRIEVAL = "Retiro de credencial"
CAT_OTHER = "Otro"


def _columns(tz: tzinfo) -> list[Column]:
    # La fecha sale como texto ya en hora local (el CSV exporta las columnas
    # "date" en UTC): "AAAA-MM-DD HH:MM:SS", ordenable como texto.
    tz_name = getattr(tz, "key", None) or "UTC"
    return [
        Column("date", f"Fecha y hora ({tz_name})", "text"),
        Column("actor", "Usuario que realizó la acción"),
        Column("action", "Acción"),
        Column("category", "Categoría"),
        Column("reason", "Motivo"),
        Column("accountName", "Nombre de cuenta"),
        Column("address", "Address"),
        Column("safeName", "Safe"),
        Column("platformId", "Plataforma"),
        Column("accountUser", "Usuario de la cuenta"),
        Column("accountId", "ID de cuenta"),
    ]


def _patterns(raw: Any) -> list[str]:
    return [p.strip().upper() for p in str(raw or "").split(",") if p.strip()]


def match_accounts(
    accounts: list[dict[str, Any]],
    patterns: list[str],
    *,
    mode: str = MODE_CONTAINS,
    fields: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Cuentas en las que algún patrón coincide en alguno de los `fields`
    (sin mayúsculas). Modo "Sigla completa": el patrón debe ser un token
    entero del valor (`BR` en `BR-SRV01`, no en `BRASIL`); un patrón que
    contiene separadores se compara como subcadena."""
    keys = list(fields) if fields else list(FIELD_LABELS)
    out: list[dict[str, Any]] = []
    for acc in accounts:
        for key in keys:
            value = str(acc.get(key) or "").upper()
            if not value:
                continue
            tokens = set(_TOKEN_SPLIT.split(value)) if mode == MODE_WHOLE_WORD else None
            if any(
                (p in value) if tokens is None or _TOKEN_SPLIT.search(p) else (p in tokens)
                for p in patterns
            ):
                out.append(acc)
                break
    return out


def _parse_day(raw: Any, label: str, tz: tzinfo = UTC) -> datetime | None:
    """Día `AAAA-MM-DD` a las 00:00 en la zona `tz` (la hora local del reporte)."""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=tz)
    except ValueError:
        raise ValueError(
            f"'{label}' debe tener el formato AAAA-MM-DD (recibido: {text!r})"
        ) from None


def _category(action: str) -> str:
    if _CONNECT_RE.search(action):
        return CAT_CONNECT
    if _RETRIEVAL_RE.search(action):
        return CAT_RETRIEVAL
    return CAT_OTHER


def compute_activities_detail(
    accounts: list[dict[str, Any]],
    activities_by_id: dict[str, list[Any] | None],
    *,
    since_epoch: int | None = None,
    until_epoch: int | None = None,
    tz: tzinfo = UTC,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    epochs: dict[int, int] = {}  # id(fila) -> epoch, sólo para ordenar
    for acc in accounts:
        acc_id = str(acc.get("id") or "")
        for a in activities_by_id.get(acc_id) or []:
            raw_date = a.get("Date")
            when = int(raw_date) if raw_date else None
            if since_epoch is not None and (when is None or when < since_epoch):
                continue
            if until_epoch is not None and (when is None or when >= until_epoch):
                continue
            action = str(a.get("Action") or "")
            row = {
                "date": (
                    datetime.fromtimestamp(when, tz=tz).strftime("%Y-%m-%d %H:%M:%S")
                    if when
                    else None
                ),
                "actor": a.get("User"),
                "action": action,
                "category": _category(action),
                "reason": a.get("Reason"),
                "accountName": acc.get("name"),
                "address": acc.get("address"),
                "safeName": acc.get("safeName"),
                "platformId": acc.get("platformId"),
                "accountUser": acc.get("userName"),
                "accountId": acc_id,
            }
            epochs[id(row)] = when or 0
            rows.append(row)
    rows.sort(key=lambda r: -epochs[id(r)])
    return rows


async def _run(client: CyberArkClient, params: dict[str, Any]) -> ReportResult:
    patterns = _patterns(params.get("patron"))
    if not patterns:
        raise ValueError("falta el patrón de búsqueda (ej. BR)")
    mode = MODE_WHOLE_WORD if str(params.get("modo") or "") == MODE_WHOLE_WORD else MODE_CONTAINS
    fields = multi_values(params, "campos", list(FIELD_LABELS))
    tz = ZoneInfo(get_settings().alerts_timezone)
    since = _parse_day(params.get("desde"), "desde", tz)
    until = _parse_day(params.get("hasta"), "hasta", tz)
    until_exclusive = (
        datetime.combine(until.date() + timedelta(days=1), datetime.min.time(), tzinfo=tz)
        if until
        else None
    )

    all_accounts = await client.list_accounts()
    accounts = match_accounts(all_accounts, patterns, mode=mode, fields=fields)
    activities = await all_account_activities(client, accounts)
    rows = compute_activities_detail(
        accounts,
        activities,
        since_epoch=int(since.timestamp()) if since else None,
        until_epoch=int(until_exclusive.timestamp()) if until_exclusive else None,
        tz=tz,
    )
    meta = {
        "patron": ", ".join(patterns),
        "modo": mode,
        "cuentas_total": len(all_accounts),
        "cuentas_coincidentes": len(accounts),
        "eventos": len(rows),
        "conexiones_psm": sum(1 for r in rows if r["category"] == CAT_CONNECT),
        "retiros_credencial": sum(1 for r in rows if r["category"] == CAT_RETRIEVAL),
        "cuentas_con_error": sum(1 for v in activities.values() if v is None),
    }
    return ReportResult(columns=_columns(tz), rows=rows, meta=meta)


report = Report(
    name="account-activities-detail",
    category="Cuentas",
    label="Actividades por cuenta (auditoría)",
    description=(
        "Una fila por evento (conexiones PSM, retiros de credencial y demás) de las cuentas "
        "que coincidan con un patrón, por ejemplo la sigla BR. Período opcional."
    ),
    params=[
        Param(
            "patron",
            "Patrón",
            "text",
            required=True,
            help="ej. BR; varios valores separados por coma",
        ),
        Param(
            "modo",
            "Coincidencia",
            "select",
            options=[MODE_CONTAINS, MODE_WHOLE_WORD],
            help="'Sigla completa' exige que BR sea una palabra entera (BR-SRV01, no BRASIL)",
            advanced=True,
        ),
        Param(
            "campos",
            "Buscar en",
            "multiselect",
            options=list(FIELD_LABELS),
            option_labels=FIELD_LABELS,
            help="sin selección, todos",
            advanced=True,
        ),
        Param("desde", "Desde", "date", help="opcional", advanced=True),
        Param("hasta", "Hasta", "date", help="opcional — inclusive", advanced=True),
    ],
    run=_run,
    heavy=True,
)
