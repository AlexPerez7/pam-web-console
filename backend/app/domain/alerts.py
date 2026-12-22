"""Reglas de alerta (Fase 5, docs/specs/done/alert-rules.md) — funciones puras
que evalúan un estado ya calculado y devuelven los "problemas" activos en
este momento, sin tocar la DB ni enviar nada. `app/jobs/alerts.py` cruza
esto contra `AlertState` para abrir/recordar/resolver."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

RULE_COMPONENT_DOWN = "component_down"
RULE_APPROVAL_PENDING = "approval_pending"
RULE_VENDOR_STATUS = "vendor_status"
RULE_UNMANAGED_ACCOUNT = "unmanaged_account"
RULE_SAFE_WITHOUT_CPM = "safe_without_cpm"
# El export WORM del audit_log se atrasó o falla (R4/R6 de docs/security.md,
# docs/specs/audit-worm-export.md). Es un control de seguridad: no se puede
# apagar ni silenciar desde la UI (no está en `alert_settings.RULES`).
RULE_AUDIT_EXPORT_STALE = "audit_export_stale"
# La licencia de Privilege Cloud de un tenant está por vencer (fecha leída del
# Vault o cargada a mano; ver docs/specs/license-capacity-login-activity.md).
RULE_LICENSE_EXPIRING = "license_expiring"
# El certificado TLS que sirve PAM Web Console (mkcert, `tls/`) está por vencer. Es un control
# operativo: no se apaga ni se silencia desde la UI (no está en `alert_settings.RULES`).
# Vence el 2029-01-02 (docs/runbooks/cambiar-url-de-acceso.md, "Datos de la CA").
RULE_TLS_CERT_EXPIRING = "tls_cert_expiring"

# Antigüedad máxima del último segmento exportado. El export corre cada noche,
# así que 36 h tolera una corrida perdida con margen, y dos noches fallidas
# seguidas (R6 de la spec) siempre lo superan.
AUDIT_EXPORT_MAX_AGE = timedelta(hours=36)

# Horas que dura un reconocimiento antes de que vuelva el re-aviso.
ACK_HOURS = 24

SEVERITY_CRITICAL = "critical"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"


def severity_of(rule: str, target: str, detail: dict[str, Any] | None) -> str:
    """Severidad de un problema (docs/specs/done/alert-delivery.md, req. 5):
    `critical` = Vault desconectado, componente 0/N, tenant inalcanzable o
    incidente del fabricante; `warning` = componente parcial o aprobación
    pendiente; `info` = mantenimiento del fabricante. Se calcula a partir de
    lo mismo que guarda `AlertState` para poder recalcularla en los re-avisos
    sin persistirla aparte."""
    d = detail or {}
    if rule == RULE_AUDIT_EXPORT_STALE:
        return SEVERITY_CRITICAL
    if rule in (RULE_LICENSE_EXPIRING, RULE_TLS_CERT_EXPIRING):
        # a 15 días o menos (etapa 15) o ya vencido (etapa 0) es crítico
        return SEVERITY_CRITICAL if int(d.get("stage", 30)) <= 15 else SEVERITY_WARNING
    if rule == RULE_VENDOR_STATUS:
        return SEVERITY_CRITICAL if d.get("type") == "incident" else SEVERITY_INFO
    if rule == RULE_COMPONENT_DOWN:
        if target in ("_tenant", "Vault"):
            return SEVERITY_CRITICAL
        return SEVERITY_WARNING if d.get("connected") else SEVERITY_CRITICAL
    return SEVERITY_WARNING


def worsened(old: dict[str, Any] | None, new: dict[str, Any] | None) -> bool:
    """True si un componente degradado perdió más instancias conectadas
    (ej. 11/13 -> 5/13). Sólo aplica a detalles con `connected` numérico;
    el resto de las reglas nunca "empeora" (req. 4)."""
    # licencia por vencer: cruzar de la etapa 30 a la 15 (o a vencida) es empeorar
    old_stage, new_stage = (old or {}).get("stage"), (new or {}).get("stage")
    if isinstance(old_stage, int) and isinstance(new_stage, int) and new_stage < old_stage:
        return True
    before, after = (old or {}).get("connected"), (new or {}).get("connected")
    if not isinstance(before, int) or not isinstance(after, int):
        return False
    return after < before


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def ack_until(acked_at: datetime | None) -> datetime | None:
    """Hasta cuándo rige un reconocimiento hecho en `acked_at` (None si no hay)."""
    return _aware(acked_at) + timedelta(hours=ACK_HOURS) if acked_at else None


def ack_active(acked_at: datetime | None, now: datetime) -> bool:
    """True si la alerta sigue reconocida (no pasaron `ACK_HOURS`)."""
    until = ack_until(acked_at)
    return until is not None and now < until


@dataclass(frozen=True)
class Silence:
    """Silencio vigente (copia liviana de `AlertSilence`, sin tocar la DB)."""

    id: int
    rule: str
    tenant_id: str | None
    target: str | None  # None = todas las de la regla en ese tenant
    until: datetime


def matching_silence(
    rule: str,
    tenant_id: str | None,
    target: str,
    silences: Iterable[Silence],
    now: datetime,
) -> Silence | None:
    """Silencio vigente que cubre a la alerta (el que vence más tarde), o None."""
    hits = [
        s
        for s in silences
        if s.rule == rule
        and s.tenant_id == tenant_id
        and s.target in (None, target)
        and now < _aware(s.until)
    ]
    return max(hits, key=lambda s: _aware(s.until), default=None)


@dataclass(frozen=True)
class Problem:
    rule: str
    # None en las reglas globales (no de un tenant puntual), ej. vendor_status
    tenant_id: str | None
    target: str
    summary: str
    detail: dict[str, Any]

    @property
    def severity(self) -> str:
        return severity_of(self.rule, self.target, self.detail)


def _epoch_to_dt(value: object) -> datetime | None:
    """`last_logon` de CyberArk: epoch en segundos (a veces en ms o como
    texto). None si no viene o no se entiende."""
    try:
        n = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    if n > 1e12:  # milisegundos
        n /= 1000
    return datetime.fromtimestamp(n, tz=UTC)


def _is_stale(
    component_id: str,
    inst: dict[str, Any],
    now: datetime,
    stale_after: timedelta,
    seen_connected: dict[tuple[str, str], datetime],
) -> bool:
    """Instancia desconectada que se asume dada de baja: ni PAM Web Console la vio
    conectada ni CyberArk registra un login suyo en `stale_after`. Cubre el
    `PVWAAppUser` de reserva (versión 0.0.0.0, sin login nunca) que trae
    cada tenant y los servidores retirados que siguen registrados
    (docs/specs/done/alert-delivery.md, req. 7)."""
    if inst.get("connected"):
        return False
    last = _epoch_to_dt(inst.get("last_logon"))
    seen = seen_connected.get((component_id, str(inst.get("user") or "")))
    recent = [t for t in (last, seen) if t is not None and now - t < stale_after]
    return not recent


def component_down_problems(
    tenant_id: str,
    tenant_name: str,
    snapshot: dict[str, Any],
    *,
    now: datetime | None = None,
    stale_after: timedelta | None = None,
    seen_connected: dict[tuple[str, str], datetime] | None = None,
) -> list[Problem]:
    """`snapshot` = el dict que devuelve
    `app.api.system_health._compute_snapshot` ({"vault", "components"}),
    o {"error": "..."} si no se pudo ni siquiera autenticar contra el
    tenant (mismo shape que `_snapshot_for_fanout`).

    Con `now` y `stale_after`, las instancias desconectadas fantasma
    (`_is_stale`) no cuentan: se descuentan del total y se listan en
    `detail["ignored_instances"]`. `seen_connected` = {(componente,
    usuario): última vez que PAM Web Console la vio conectada}. Sin `now` cuenta
    todas, como antes de la req. 7."""
    if "error" in snapshot:
        return [
            Problem(
                rule=RULE_COMPONENT_DOWN,
                tenant_id=tenant_id,
                target="_tenant",
                summary=f"{tenant_name}: no se pudo contactar al tenant ({snapshot['error']})",
                detail={"error": snapshot["error"], "tenant_name": tenant_name},
            )
        ]

    problems: list[Problem] = []
    vault = snapshot.get("vault") or {}
    if vault.get("available") and not vault.get("connected"):
        problems.append(
            Problem(
                rule=RULE_COMPONENT_DOWN,
                tenant_id=tenant_id,
                target="Vault",
                summary=f"{tenant_name}: Vault desconectado",
                detail={**vault, "tenant_name": tenant_name},
            )
        )
    for c in snapshot.get("components") or []:
        total = c.get("total") or 0
        connected = c.get("connected") or 0
        ignored: list[str] = []
        instances = c.get("instances")
        if now is not None and stale_after is not None and isinstance(instances, list):
            cid = str(c.get("id"))
            active = [
                i
                for i in instances
                if not _is_stale(cid, i, now, stale_after, seen_connected or {})
            ]
            ignored = [
                str(i.get("user") or i.get("ip") or "?") for i in instances if i not in active
            ]
            total = len(active)
            connected = sum(1 for i in active if i.get("connected"))
        if c.get("available") and total > 0 and connected < total:
            summary = (
                f"{tenant_name}: {c.get('name')} sin instancias conectadas (0/{total})"
                if connected == 0
                else f"{tenant_name}: {c.get('name')} con instancias desconectadas "
                f"({connected}/{total})"
            )
            problems.append(
                Problem(
                    rule=RULE_COMPONENT_DOWN,
                    tenant_id=tenant_id,
                    target=str(c.get("id")),
                    summary=summary,
                    detail={
                        **c,
                        "connected": connected,
                        "total": total,
                        "ignored_instances": ignored,
                        "tenant_name": tenant_name,
                    },
                )
            )
    return problems


_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _fmt_moment(dt: datetime) -> str:
    return f"{_DIAS[dt.weekday()]} {dt.day:02d}-{_MESES[dt.month - 1]} {dt:%H:%M}"


def format_window(begins: str | None, ends: str | None, tz_name: str) -> str:
    """ "sáb 04-oct 03:30 a 06:30 (hora de Chile)" a partir de los ISO-8601
    UTC de status.cyberark.com. Sin `ends` muestra sólo el inicio."""
    tz = ZoneInfo(tz_name)
    start = _parse_utc(begins)
    if start is None:
        return ""
    start = start.astimezone(tz)
    label = "hora de Chile" if tz_name == "America/Santiago" else tz_name
    end = _parse_utc(ends)
    if end is None:
        return f"{_fmt_moment(start)} ({label})"
    end = end.astimezone(tz)
    end_txt = f"{end:%H:%M}" if end.date() == start.date() else _fmt_moment(end)
    return f"{_fmt_moment(start)} a {end_txt} ({label})"


def is_ignored_notice(subject: str, keywords: Iterable[str]) -> bool:
    """True si el asunto del aviso del fabricante contiene alguna de las palabras
    a ignorar (sin distinguir mayúsculas), ej. "EPM" para productos que ningún
    cliente usa."""
    low = subject.lower()
    return any(k.strip().lower() in low for k in keywords if k.strip())


def vendor_status_problems(
    summary: dict[str, Any],
    tz_name: str = "America/Santiago",
    ignored_keywords: Iterable[str] = (),
) -> list[Problem]:
    """`summary` = el dict de `app.vendor_status.fetch_summary`. Un problema
    por cada notice en curso (incidente o mantenimiento) o programada del
    fabricante — lo mismo que muestra la campana de notificaciones."""
    problems: list[Problem] = []
    ignored = tuple(ignored_keywords)
    for n in [*summary.get("active_notices", []), *summary.get("upcoming_notices", [])]:
        if is_ignored_notice(n.get("subject") or "", ignored):
            continue
        kind = "Incidente" if n["type"] == "incident" else "Mantenimiento"
        if n.get("begins_at") and n["timeline_state"] == "future":
            when = "programado: " + format_window(n["begins_at"], n.get("ends_at"), tz_name)
        elif n.get("began_at") or n.get("begins_at"):
            when = "desde " + format_window(n.get("began_at") or n["begins_at"], None, tz_name)
        else:
            when = ""
        text = f"CyberArk - {kind}: {n['subject']}" + (f" ({when})" if when else "")
        problems.append(
            Problem(
                rule=RULE_VENDOR_STATUS,
                tenant_id=None,
                target=str(n["id"]),
                summary=text,
                detail=dict(n),
            )
        )
    return problems


def approval_pending_problems(
    pending: list[dict[str, Any]], *, stale_after: timedelta, now: datetime
) -> list[Problem]:
    """`pending` = filas de `ApprovalRequest` con `status="pending"`, como
    dicts `{id, tenant_id, feature, target, requested_by, created_at}`."""
    problems: list[Problem] = []
    for a in pending:
        age = now - a["created_at"]
        if age < stale_after:
            continue
        hours = int(age.total_seconds() // 3600)
        problems.append(
            Problem(
                rule=RULE_APPROVAL_PENDING,
                tenant_id=a["tenant_id"],
                target=str(a["id"]),
                summary=(
                    f"Aprobación pendiente hace {hours}h: {a['feature']} "
                    f"sobre {a['target']} (pidió {a['requested_by']})"
                ),
                detail={
                    "tenant_name": a.get("tenant_name"),
                    "feature": a["feature"],
                    "target": a["target"],
                    "requested_by": a["requested_by"],
                    "created_at": a["created_at"].isoformat(),
                },
            )
        )
    return problems


def audit_export_stale_problems(
    *,
    enabled: bool,
    last_segment_at: datetime | None,
    now: datetime,
    max_age: timedelta = AUDIT_EXPORT_MAX_AGE,
) -> list[Problem]:
    """Problema si el export WORM del audit_log lleva más de `max_age` sin
    generar un segmento. `last_segment_at` es la hora de la última fila
    `audit.worm.segment` del propio `audit_log` (la escribe `manage.py
    export-audit` al exportar), así el worker no necesita ver el disco del
    host. Cada export deja esa fila, por lo que siempre hay filas nuevas que
    exportar la noche siguiente: no tener segmento reciente es una falla, no
    "nada que hacer". Con `enabled=False` (sin
    `PAM_AUDIT_EXPORT_AGE_RECIPIENT`) el export está apagado a propósito y la
    regla no aplica. Sin ningún segmento (`None`) con el export habilitado
    también es problema: nunca llegó a funcionar."""
    if not enabled:
        return []
    if last_segment_at is not None:
        age = now - _aware(last_segment_at)
        if age < max_age:
            return []
        hours = int(age.total_seconds() // 3600)
        summary = (
            f"El export del audit log lleva {hours} h sin generar un segmento "
            f"(máximo {int(max_age.total_seconds() // 3600)} h)"
        )
        detail: dict[str, Any] = {
            "last_segment_at": _aware(last_segment_at).isoformat(),
            "age_hours": hours,
        }
    else:
        summary = "El export del audit log está habilitado pero nunca generó un segmento"
        detail = {"last_segment_at": None}
    return [
        Problem(
            rule=RULE_AUDIT_EXPORT_STALE,
            tenant_id=None,
            target="audit-export",
            summary=summary,
            detail=detail,
        )
    ]


# Etapas de aviso de la licencia: a 30 días (aviso), a 15 (crítico) y vencida (0).
LICENSE_STAGES = (30, 15)
# Etapas de aviso del certificado TLS: 60 y 30 días (aviso), 15 (crítico) y vencido (0).
# Renovarlo implica emitir uno nuevo en HELPER01 y desplegarlo, por eso se avisa antes.
TLS_STAGES = (60, 30, 15)
# Fechas anteriores a este año son valores de relleno (la licencia del lab sale
# 1963): no se avisan.
LICENSE_MIN_VALID_YEAR = 2000


def license_expiring_problems(
    tenants: Iterable[tuple[str, str, datetime | None]],
    now: datetime,
    *,
    warn_days: int = LICENSE_STAGES[0],
) -> list[Problem]:
    """Tenants cuya licencia vence en `warn_days` días o menos, o ya venció.
    `tenants` = (id, nombre, fecha de expiración UTC o None). La etapa (30, 15 o
    0 = vencida) va en el detalle: al cruzar a una etapa menor el motor avisa de
    inmediato como "empeoró". Sin fecha, o con una fecha de relleno, no hay
    problema."""
    out: list[Problem] = []
    for tenant_id, name, expiration in tenants:
        if expiration is None or expiration.year < LICENSE_MIN_VALID_YEAR:
            continue
        days_left = (_aware(expiration) - now).total_seconds() / 86400
        if days_left > warn_days:
            continue
        if days_left < 0:
            stage, text = 0, f"La licencia de {name} venció el {expiration:%d-%m-%Y}"
        else:
            stage = min((x for x in LICENSE_STAGES if days_left <= x), default=LICENSE_STAGES[0])
            n = int(days_left)
            text = (
                f"La licencia de {name} vence en {n} día{'s' if n != 1 else ''} "
                f"({expiration:%d-%m-%Y})"
            )
        out.append(
            Problem(
                rule=RULE_LICENSE_EXPIRING,
                tenant_id=tenant_id,
                target="licencia",
                summary=text,
                detail={
                    "tenant_name": name,
                    "expiration": expiration.isoformat(),
                    "days_left": int(days_left),
                    "stage": stage,
                },
            )
        )
    return out


def tls_cert_expiring_problems(not_after: datetime | None, now: datetime) -> list[Problem]:
    """El certificado que sirve PAM Web Console vence en `TLS_STAGES[0]` días o menos, o ya
    venció. `not_after` = fecha de vencimiento (UTC) leída del servidor; None si no se
    pudo leer (no hay problema que reportar ni que resolver). La etapa (60, 30, 15 o
    0 = vencido) va en el detalle: al cruzar a una menor el motor avisa de inmediato."""
    if not_after is None:
        return []
    days_left = (_aware(not_after) - now).total_seconds() / 86400
    if days_left > TLS_STAGES[0]:
        return []
    if days_left < 0:
        stage, text = 0, f"El certificado TLS de PAM Web Console venció el {not_after:%d-%m-%Y}"
    else:
        stage = min((x for x in TLS_STAGES if days_left <= x), default=TLS_STAGES[0])
        n = int(days_left)
        text = (
            f"El certificado TLS de PAM Web Console vence en {n} día{'s' if n != 1 else ''} "
            f"({not_after:%d-%m-%Y})"
        )
    return [
        Problem(
            rule=RULE_TLS_CERT_EXPIRING,
            tenant_id=None,
            target="certificado-pam",
            summary=text,
            detail={
                "expiration": not_after.isoformat(),
                "days_left": int(days_left),
                "stage": stage,
            },
        )
    ]


# Safes que crea CyberArk para sus propios componentes. Tampoco tienen CPM y
# sí guardan cuentas (las del propio sistema), así que `unmanaged_account` y
# `safe_without_cpm` los ignoran. Comparación sin distinguir mayúsculas.
# Se confirmó con datos reales (2026-10-16): VaultInternal, Notification
# Engine, TelemetryConfig y PSM aparecen en todos los tenants.
SYSTEM_SAFES = frozenset(
    n.lower()
    for n in (
        "VaultInternal",
        "System",
        "Notification Engine",
        "TelemetryConfig",
        "PSM",
        "PSMRecordings",
        "PSMSessions",
        "PSMLiveSessions",
        "PSMUniversalConnectors",
        "PSMNotifications",
        "PSMUnmanagedSessionAccounts",
        "PSMPConfigurationSafe",
        "PSMPADBridgeConf",
        "PSMPADBUserProfile",
        "PSMPADBridgeCustom",
        "PVWAConfig",
        "PVWAReports",
        "PVWATaskDefinitions",
        "PVWAPrivateUserPrefs",
        "PVWAPublicData",
        "PVWATicketingSystem",
        "PasswordManager",
        "PasswordManager_ADInternal",
        "PasswordManager_Info",
        "PasswordManager_Pending",
        "PasswordManagerShared",
        "AccountsFeedADAccounts",
        "AccountsFeedDiscoveryLogs",
        "SharedAuth_Internal",
    )
)


def is_system_safe(name: object) -> bool:
    return str(name or "").lower() in SYSTEM_SAFES


UNMANAGED_EXAMPLES = 5


def unmanaged_account_problems(
    tenant_id: str, tenant_name: str, accounts: list[dict[str, Any]], exempt_ids: set[str]
) -> list[Problem]:
    """`accounts` = cuentas del inventario local (`AccountSnapshot`) como
    dicts `{id, user_name, address, safe_name, auto_managed}`. Un solo
    problema por tenant (target `_tenant`) con el conteo de cuentas sin
    gestión automática que NO tienen una excepción de compliance, no uno
    por cuenta (docs/specs/alertas-pagina.md, req. 4)."""
    unmanaged = [
        a for a in accounts if not a.get("auto_managed") and not is_system_safe(a.get("safe_name"))
    ]
    exempt = sum(1 for a in unmanaged if a["id"] in exempt_ids)
    pending = [a for a in unmanaged if a["id"] not in exempt_ids]
    if not pending:
        return []
    examples = [
        f"{a.get('user_name') or '?'}@{a.get('address') or '?'} ({a.get('safe_name') or '?'})"
        for a in sorted(pending, key=lambda a: str(a.get("user_name") or ""))[:UNMANAGED_EXAMPLES]
    ]
    return [
        Problem(
            rule=RULE_UNMANAGED_ACCOUNT,
            tenant_id=tenant_id,
            target="_tenant",
            summary=f"{tenant_name}: {len(pending)} cuentas sin gestión automática",
            detail={
                "tenant_name": tenant_name,
                "count": len(pending),
                "exempt": exempt,
                "examples": examples,
            },
        )
    ]


def safe_without_cpm_problems(
    tenant_id: str, tenant_name: str, safes: list[dict[str, Any]], accounts_by_safe: dict[str, int]
) -> list[Problem]:
    """Un problema por safe SIN `managingCPM` que tiene cuentas en el
    inventario local, salvo los safes de sistema de CyberArk (`SYSTEM_SAFES`)."""
    problems: list[Problem] = []
    for s in safes:
        name = s.get("safeName") or s.get("name")
        count = accounts_by_safe.get(str(name), 0)
        if not name or s.get("managingCPM") or count == 0 or is_system_safe(name):
            continue
        problems.append(
            Problem(
                rule=RULE_SAFE_WITHOUT_CPM,
                tenant_id=tenant_id,
                target=str(name),
                summary=f"{tenant_name}: el safe {name} no tiene CPM asignado ({count} cuentas)",
                detail={"tenant_name": tenant_name, "accounts": count},
            )
        )
    return problems
