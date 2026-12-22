"""Ajustes del motor de alertas editables desde la UI (corte 3 de
docs/specs/alertas-pagina.md). Un valor guardado en `alert_settings` pisa el
de `Settings` (entorno); sin fila rige el del entorno. Solo ajustes no
secretos: el webhook de Teams y el SMTP no se tocan desde aquí.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.domain.alerts import (
    RULE_APPROVAL_PENDING,
    RULE_COMPONENT_DOWN,
    RULE_LICENSE_EXPIRING,
    RULE_SAFE_WITHOUT_CPM,
    RULE_UNMANAGED_ACCOUNT,
    Silence,
)
from app.models import AlertSetting

# Reglas que se pueden apagar o silenciar desde la UI. `vendor_status` queda
# fuera: es el aviso del fabricante y no depende de la operación de PAM Web Console.
RULES = (
    RULE_COMPONENT_DOWN,
    RULE_APPROVAL_PENDING,
    RULE_UNMANAGED_ACCOUNT,
    RULE_SAFE_WITHOUT_CPM,
    RULE_LICENSE_EXPIRING,
)

# clave -> (mínimo, máximo) de los umbrales numéricos
THRESHOLDS: dict[str, tuple[int, int]] = {
    "approval_stale_hours": (1, 168),
    "renotify_after_hours": (1, 720),
    "stale_instance_days": (1, 90),
}
LIST_KEYS = ("disabled_rules", "silent_rules")
# palabras libres (no reglas): avisos del fabricante a descartar
KEYWORD_KEY = "vendor_ignored_keywords"
MAX_KEYWORDS = 20
ALL_KEYS = (*LIST_KEYS, KEYWORD_KEY, *THRESHOLDS)


@dataclass(frozen=True)
class EffectiveAlertSettings:
    disabled_rules: frozenset[str]
    silent_rules: frozenset[str]
    approval_stale_hours: int
    renotify_after_hours: int
    stale_instance_days: int
    vendor_ignored_keywords: tuple[str, ...] = ()
    # Silencios vigentes; los carga `check_alert_rules` una vez por corrida
    # (`dataclasses.replace`), no vienen de `alert_settings`.
    silences: tuple[Silence, ...] = ()


def _csv(raw: str) -> list[str]:
    return [r.strip() for r in raw.split(",") if r.strip()]


def env_defaults(s: Settings | None = None) -> dict[str, object]:
    s = s or get_settings()
    return {
        "disabled_rules": _csv(s.alerts_disabled_rules),
        "silent_rules": _csv(s.alerts_silent_rules),
        KEYWORD_KEY: _csv(s.alerts_vendor_ignored_keywords),
        "approval_stale_hours": s.alerts_approval_stale_hours,
        "renotify_after_hours": s.alerts_renotify_after_hours,
        "stale_instance_days": s.alerts_stale_instance_days,
    }


async def load_overrides(session: AsyncSession) -> dict[str, AlertSetting]:
    rows = (await session.execute(select(AlertSetting))).scalars().all()
    return {r.key: r for r in rows if r.key in ALL_KEYS}


def merge(overrides: dict[str, AlertSetting], s: Settings | None = None) -> dict[str, object]:
    values = env_defaults(s)
    for key, row in overrides.items():
        values[key] = row.value
    return values


async def effective(session: AsyncSession, s: Settings | None = None) -> EffectiveAlertSettings:
    v = merge(await load_overrides(session), s)
    return EffectiveAlertSettings(
        disabled_rules=frozenset(v["disabled_rules"]),  # type: ignore[call-overload]
        silent_rules=frozenset(v["silent_rules"]),  # type: ignore[call-overload]
        approval_stale_hours=int(v["approval_stale_hours"]),  # type: ignore[call-overload]
        renotify_after_hours=int(v["renotify_after_hours"]),  # type: ignore[call-overload]
        stale_instance_days=int(v["stale_instance_days"]),  # type: ignore[call-overload]
        vendor_ignored_keywords=tuple(v[KEYWORD_KEY]),  # type: ignore[arg-type]
    )


def validate(key: str, value: object) -> object:
    """Valida y normaliza el valor de un ajuste; levanta `ValueError` con un
    mensaje apto para mostrar al operador."""
    if key in LIST_KEYS:
        if not isinstance(value, list) or not all(isinstance(r, str) for r in value):
            raise ValueError("debe ser una lista de reglas")
        unknown = sorted(set(value) - set(RULES))
        if unknown:
            raise ValueError(f"reglas desconocidas: {', '.join(unknown)}")
        return [r for r in RULES if r in value]
    if key == KEYWORD_KEY:
        if not isinstance(value, list) or not all(isinstance(k, str) for k in value):
            raise ValueError("debe ser una lista de palabras")
        words = list(dict.fromkeys(k.strip() for k in value if k.strip()))
        if len(words) > MAX_KEYWORDS:
            raise ValueError(f"máximo {MAX_KEYWORDS} palabras")
        if any(not 2 <= len(k) <= 40 for k in words):
            raise ValueError("cada palabra debe tener entre 2 y 40 caracteres")
        return words
    if key in THRESHOLDS:
        lo, hi = THRESHOLDS[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("debe ser un número entero")
        if not lo <= value <= hi:
            raise ValueError(f"debe estar entre {lo} y {hi}")
        return value
    raise ValueError("ajuste desconocido")
