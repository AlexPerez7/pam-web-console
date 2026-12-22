"""Balance de carga entre PSM: reparto de cuentas (o sesiones) por PSM y
sugerencia de qué plataformas mover de uno a otro.

Puro, sin I/O. Portado de `PSM_Balance_Report.ps1`. Se mide por
cuentas reales (no por plataformas "de papel": un PSM puede tener la mitad de
las plataformas y muchas menos cuentas) o, opcionalmente, por sesiones PSM
Connect de la ventana. Ver docs/specs/done/psm-balance.md.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

Metric = Literal["accounts", "sessions"]

# Etiquetas que este módulo inventa cuando a una plataforma le falta el dato.
# Aparecen en el diagnóstico (importa saber que existen) pero no son un PSM
# real: nunca son origen/destino válido de una reasignación.
UNASSIGNED_PSM = "(sin PSM asignado)"
PLATFORM_NOT_FOUND = "(plataforma no encontrada en Get target platforms)"
PLACEHOLDER_PSMS = frozenset({UNASSIGNED_PSM, PLATFORM_NOT_FOUND})
NO_PLATFORM = "(cuenta sin plataforma)"

WINDOW_DAYS = 30


def count_recent_psm_connects(
    activities: list[dict[str, Any]], window_days: int = WINDOW_DAYS, now: datetime | None = None
) -> int:
    """Sesiones PSM Connect del historial de una cuenta dentro de la ventana
    (mismo criterio que el reporte ITR: `Action` contiene "PSM Connect")."""
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=window_days)).timestamp()
    return sum(
        1
        for a in activities
        if (a.get("Date") or 0) >= cutoff and "PSM Connect" in (a.get("Action") or "")
    )


def real_psms(by_psm: list[dict[str, Any]]) -> list[str]:
    """PSM reales (sin las etiquetas de dato faltante), en el orden dado."""
    return [r["psm_server_id"] for r in by_psm if r["psm_server_id"] not in PLACEHOLDER_PSMS]


def compute_balance(
    accounts: list[dict[str, Any]],
    target_platforms: list[dict[str, Any]],
    sessions_by_account: dict[str, int | None] | None = None,
    configured_psms: list[str] | None = None,
) -> dict[str, Any]:
    """Agrupa las cuentas por plataforma y por el PSM de su plataforma.

    `target_platforms`: `client.list_target_platforms()` (cada item trae
    `PlatformID` y `PrivilegedSessionManagement.PSMServerId`).
    `sessions_by_account`: `{accountId: sesiones | None}`; `None` o ausente =
    sin dato de actividad (cuenta con 0 sesiones y se avisa). Si es `None` el
    balance es sólo por cuentas.
    `configured_psms`: IDs de los PSM dados de alta en el tenant (Get PSM
    Servers); los que ninguna plataforma usa aparecen con carga 0.
    """
    using_sessions = sessions_by_account is not None
    sessions_by_account = sessions_by_account or {}

    psm_by_platform: dict[str, str] = {}
    for p in target_platforms:
        psm = (p.get("PrivilegedSessionManagement") or {}).get("PSMServerId")
        psm_by_platform[p.get("PlatformID") or ""] = (
            psm if psm and str(psm).strip() else UNASSIGNED_PSM
        )

    accounts_by_platform: dict[str, int] = {}
    sessions_by_platform: dict[str, int] = {}
    without_activity = 0
    for acc in accounts:
        pid = acc.get("platformId") or NO_PLATFORM
        accounts_by_platform[pid] = accounts_by_platform.get(pid, 0) + 1
        sessions_by_platform.setdefault(pid, 0)
        if using_sessions:
            n = sessions_by_account.get(str(acc.get("id")))
            if n is None:
                without_activity += 1
            else:
                sessions_by_platform[pid] += n

    metric_key = "sessions" if using_sessions else "accounts"
    by_platform: list[dict[str, Any]] = [
        {
            "platform_id": pid,
            "psm_server_id": psm_by_platform.get(pid, PLATFORM_NOT_FOUND),
            "accounts": count,
            "sessions": sessions_by_platform[pid] if using_sessions else None,
        }
        for pid, count in accounts_by_platform.items()
    ]
    by_platform.sort(key=lambda r: (-(r[metric_key] or 0), r["platform_id"]))

    total_accounts = len(accounts)
    total_sessions = sum(r["sessions"] or 0 for r in by_platform) if using_sessions else 0

    psm_totals: dict[str, dict[str, int]] = {}
    for r in by_platform:
        t = psm_totals.setdefault(
            r["psm_server_id"], {"platforms": 0, "accounts": 0, "sessions": 0}
        )
        t["platforms"] += 1
        t["accounts"] += r["accounts"]
        t["sessions"] += r["sessions"] or 0
    # Un PSM configurado en el tenant sin ninguna plataforma asignada también
    # cuenta: es justamente el destino natural de un rebalanceo.
    for psm in configured_psms or []:
        psm_totals.setdefault(psm, {"platforms": 0, "accounts": 0, "sessions": 0})

    by_psm: list[dict[str, Any]] = [
        {
            "psm_server_id": psm,
            "platforms": t["platforms"],
            "accounts": t["accounts"],
            "accounts_pct": round(t["accounts"] / total_accounts * 100, 1) if total_accounts else 0,
            "sessions": t["sessions"] if using_sessions else None,
            "sessions_pct": (
                (round(t["sessions"] / total_sessions * 100, 1) if total_sessions else 0)
                if using_sessions
                else None
            ),
        }
        for psm, t in psm_totals.items()
    ]
    by_psm.sort(key=lambda r: (-(r[metric_key] or 0), r["psm_server_id"]))

    warnings: list[str] = []
    if using_sessions and without_activity:
        warnings.append(
            f"{without_activity} cuenta(s) sin dato de actividad (se cuentan con 0 sesiones "
            "para el balance)."
        )
    if accounts_by_platform.get(NO_PLATFORM):
        warnings.append(f"{accounts_by_platform[NO_PLATFORM]} cuenta(s) sin plataforma asignada.")

    return {
        "metric": metric_key,
        "total_accounts": total_accounts,
        "total_sessions": total_sessions if using_sessions else None,
        "by_psm": by_psm,
        "by_platform": by_platform,
        "warnings": warnings,
    }


def _plan(
    candidates_picked: list[dict[str, Any]], metric: Metric, target_count: int, pool: int
) -> dict[str, Any]:
    moved = sum(c[metric] or 0 for c in candidates_picked)
    return {
        "platforms": candidates_picked,
        "moved": moved,
        "resulting_pct": round((target_count + moved) / pool * 100, 1),
    }


def suggest_rebalance(
    by_platform: list[dict[str, Any]],
    by_psm: list[dict[str, Any]],
    source: str,
    target: str,
    target_percent: float,
    metric: Metric,
) -> dict[str, Any]:
    """Qué plataformas mover de `source` a `target` para que `target` quede
    cerca de `target_percent` del pool combinado (métrica: cuentas o sesiones).

    Heurística greedy (no es un solver óptimo de subset-sum): ordena las
    plataformas del origen de mayor a menor y suma mientras no supere lo
    necesario. Como los tamaños son discretos, calcula dos combinaciones (una
    que se queda corta y otra que se pasa un poco, agregando la plataforma más
    chica que quedó) y elige la que deje el destino más cerca del objetivo; la
    otra se devuelve como `alternative`. Sólo se consideran plataformas con
    carga > 0: una vacía no cambia el balance.
    """
    rows = {r["psm_server_id"]: r for r in by_psm}
    source_count = (rows.get(source) or {}).get(metric) or 0
    target_count = (rows.get(target) or {}).get(metric) or 0
    pool = source_count + target_count
    base: dict[str, Any] = {
        "source": source,
        "target": target,
        "metric": metric,
        "target_percent": target_percent,
        "source_count": source_count,
        "target_count": target_count,
        "pool": pool,
        "picked": None,
        "alternative": None,
    }

    if pool == 0:
        return {**base, "status": "no_pool", "current_target_pct": 0.0, "needed": 0}

    current_pct = round(target_count / pool * 100, 1)
    desired = round(pool * (target_percent / 100))
    needed = desired - target_count
    base |= {"current_target_pct": current_pct, "needed": max(needed, 0)}

    if needed <= 0:
        return {**base, "status": "already_at_target"}

    candidates = sorted(
        (r for r in by_platform if r["psm_server_id"] == source and (r[metric] or 0) > 0),
        key=lambda r: -(r[metric] or 0),
    )
    if not candidates:
        return {**base, "status": "no_candidates"}

    below: list[dict[str, Any]] = []
    below_sum = 0
    for c in candidates:
        if below_sum + (c[metric] or 0) <= needed:
            below.append(c)
            below_sum += c[metric] or 0

    remaining = sorted((c for c in candidates if c not in below), key=lambda r: r[metric] or 0)
    above = list(below)
    above_sum = below_sum
    if remaining:
        above.append(remaining[0])
        above_sum += remaining[0][metric] or 0

    if not below and not above:
        return {**base, "status": "no_candidates"}

    below_plan = _plan(below, metric, target_count, pool)
    above_plan = _plan(above, metric, target_count, pool)
    below_diff = abs(below_plan["resulting_pct"] - target_percent)
    above_diff = abs(above_plan["resulting_pct"] - target_percent)

    if above_sum != below_sum and above_diff < below_diff:
        picked, alt = above_plan, below_plan
    else:
        picked, alt = below_plan, above_plan

    if not picked["platforms"]:
        return {**base, "status": "no_candidates"}
    if alt["moved"] == picked["moved"] or not alt["platforms"]:
        alt = None  # type: ignore[assignment]
    return {**base, "status": "ok", "picked": picked, "alternative": alt}
