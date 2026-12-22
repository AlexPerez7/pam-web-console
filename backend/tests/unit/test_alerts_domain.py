"""app.domain.alerts — reglas de alerta puras (Fase 5). Ver
docs/specs/done/alert-rules.md."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.alerts import (
    RULE_APPROVAL_PENDING,
    RULE_AUDIT_EXPORT_STALE,
    RULE_COMPONENT_DOWN,
    RULE_SAFE_WITHOUT_CPM,
    RULE_UNMANAGED_ACCOUNT,
    RULE_VENDOR_STATUS,
    approval_pending_problems,
    audit_export_stale_problems,
    component_down_problems,
    safe_without_cpm_problems,
    severity_of,
    unmanaged_account_problems,
    worsened,
)


def test_component_down_tenant_inalcanzable():
    problems = component_down_problems("koa", "Globex", {"error": "access_denied"})
    assert len(problems) == 1
    p = problems[0]
    assert p.rule == RULE_COMPONENT_DOWN
    assert p.tenant_id == "koa"
    assert p.target == "_tenant"
    assert "access_denied" in p.summary


def test_component_down_vault_desconectado():
    snapshot = {
        "vault": {"available": True, "connected": False, "ip": "10.0.0.1"},
        "components": [],
    }
    problems = component_down_problems("koa", "Globex", snapshot)
    assert len(problems) == 1
    assert problems[0].target == "Vault"
    assert "Vault" in problems[0].summary


def test_component_down_vault_no_disponible_no_es_problema():
    """`available: False` significa que PAM Web Console no obtuvo el dato (mismo
    criterio que la página System Health), no que el Vault esté caído —
    no debe generar alerta."""
    snapshot = {"vault": {"available": False}, "components": []}
    assert component_down_problems("koa", "Globex", snapshot) == []


def test_component_down_componente_sin_instancias_conectadas():
    snapshot = {
        "vault": {"available": True, "connected": True},
        "components": [
            {"id": "CPM", "name": "CPM", "available": True, "connected": 0, "total": 2},
            {"id": "PSM", "name": "PSM", "available": True, "connected": 1, "total": 2},
        ],
    }
    problems = component_down_problems("koa", "Globex", snapshot)
    assert len(problems) == 2
    cpm = next(p for p in problems if p.target == "CPM")
    psm = next(p for p in problems if p.target == "PSM")
    assert "0/2" in cpm.summary
    assert "1/2" in psm.summary


def test_component_down_degradado_parcial_tambien_es_problema():
    """Caso real: Initech con 11/13 PSM y 3/6 CPM conectados — ninguno
    llega a 0, pero ambos están degradados y deben alertar (2026-09-30,
    antes la regla sólo cubría la caída total)."""
    snapshot = {
        "vault": {"available": True, "connected": True},
        "components": [
            {
                "id": "PSM",
                "name": "PSM y PSM for SSH",
                "available": True,
                "connected": 11,
                "total": 13,
            },
            {"id": "CPM", "name": "CPM", "available": True, "connected": 3, "total": 6},
        ],
    }
    problems = component_down_problems("initech", "Initech", snapshot)
    assert len(problems) == 2
    psm = next(p for p in problems if p.target == "PSM")
    cpm = next(p for p in problems if p.target == "CPM")
    assert "11/13" in psm.summary
    assert "3/6" in cpm.summary


def test_component_down_componente_sin_instancias_totales_no_es_problema():
    """`total: 0` (nada monitoreado todavía) no es lo mismo que "todo
    caído" -- no debe generar alerta."""
    snapshot = {
        "vault": {"available": True, "connected": True},
        "components": [{"id": "AIM", "name": "AIM", "available": True, "connected": 0, "total": 0}],
    }
    assert component_down_problems("koa", "Globex", snapshot) == []


def test_component_down_todo_ok_sin_problemas():
    snapshot = {
        "vault": {"available": True, "connected": True},
        "components": [{"id": "CPM", "name": "CPM", "available": True, "connected": 2, "total": 2}],
    }
    assert component_down_problems("koa", "Globex", snapshot) == []


def test_approval_pending_vencida_genera_problema():
    now = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
    pending = [
        {
            "id": "abc123",
            "tenant_id": "koa",
            "feature": "safe.delete",
            "target": "SAFE1",
            "requested_by": "alex",
            "created_at": now - timedelta(hours=5),
        }
    ]
    problems = approval_pending_problems(pending, stale_after=timedelta(hours=4), now=now)
    assert len(problems) == 1
    p = problems[0]
    assert p.rule == RULE_APPROVAL_PENDING
    assert p.tenant_id == "koa"
    assert p.target == "abc123"
    assert "5h" in p.summary
    assert "safe.delete" in p.summary
    assert "SAFE1" in p.summary
    assert "alex" in p.summary


def test_approval_pending_reciente_no_genera_problema():
    now = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
    pending = [
        {
            "id": "abc123",
            "tenant_id": "koa",
            "feature": "safe.delete",
            "target": "SAFE1",
            "requested_by": "alex",
            "created_at": now - timedelta(hours=1),
        }
    ]
    assert approval_pending_problems(pending, stale_after=timedelta(hours=4), now=now) == []


def test_approval_pending_lista_vacia():
    now = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
    assert approval_pending_problems([], stale_after=timedelta(hours=4), now=now) == []


def test_format_window_convierte_a_hora_de_chile():
    from app.domain.alerts import format_window

    # octubre: Chile en horario de verano (UTC-3)
    assert (
        format_window("2026-10-04T07:30:00.000Z", "2026-10-04T10:30:00.000Z", "America/Santiago")
        == "dom 04-oct 04:30 a 07:30 (hora de Chile)"
    )
    # cruza de día: muestra fecha en ambos extremos
    assert (
        format_window("2026-10-04T02:00:00.000Z", "2026-10-04T04:00:00.000Z", "America/Santiago")
        == "sáb 03-oct 23:00 a dom 04-oct 01:00 (hora de Chile)"
    )
    # sin término
    assert format_window("2026-10-04T07:30:00Z", None, "America/Santiago").endswith(
        "04:30 (hora de Chile)"
    )
    assert format_window(None, None, "America/Santiago") == ""


def test_severidad_por_regla():
    assert severity_of(RULE_COMPONENT_DOWN, "_tenant", {"error": "x"}) == "critical"
    assert severity_of(RULE_COMPONENT_DOWN, "Vault", {"connected": False}) == "critical"
    assert severity_of(RULE_COMPONENT_DOWN, "PSM", {"connected": 0, "total": 13}) == "critical"
    assert severity_of(RULE_COMPONENT_DOWN, "PSM", {"connected": 11, "total": 13}) == "warning"
    assert severity_of(RULE_APPROVAL_PENDING, "abc", {}) == "warning"
    assert severity_of(RULE_VENDOR_STATUS, "n1", {"type": "incident"}) == "critical"
    assert severity_of(RULE_VENDOR_STATUS, "n1", {"type": "planned"}) == "info"


def test_problem_expone_su_severidad():
    (p,) = component_down_problems("koa", "Globex", {"error": "access_denied"})
    assert p.severity == "critical"


def test_worsened_solo_si_bajan_las_instancias_conectadas():
    assert worsened({"connected": 11, "total": 13}, {"connected": 5, "total": 13})
    assert not worsened({"connected": 5}, {"connected": 5})
    assert not worsened({"connected": 5}, {"connected": 9})
    assert not worsened({"connected": 11}, {"error": "x"})
    assert not worsened(None, {"connected": 1})


# --- instancias fantasma (docs/specs/done/alert-delivery.md, req. 7) ---

_NOW = datetime(2026, 10, 7, 12, 0, tzinfo=UTC)
_WEEK = timedelta(days=7)


def _ts(days_ago: float) -> int:
    return int((_NOW - timedelta(days=days_ago)).timestamp())


def _pvwa(*instances: dict) -> dict:
    return {
        "vault": {"available": True, "connected": True},
        "components": [
            {
                "id": "PVWA",
                "name": "Web Portal",
                "available": True,
                "connected": sum(1 for i in instances if i["connected"]),
                "total": len(instances),
                "instances": list(instances),
            }
        ],
    }


_OK = {"user": "PVWAAppUser1", "connected": True, "last_logon": _ts(3)}
# el registro de reserva que trae cada tenant: versión 0.0.0.0, sin login nunca
_RESERVA = {"user": "PVWAAppUser", "connected": False, "last_logon": None}


def test_component_down_ignora_la_instancia_de_reserva():
    """Caso real (Initech, Acme, Umbrella, lab): PVWA 1/2 por el
    `PVWAAppUser` que nunca se conectó -- no es una caída."""
    snapshot = _pvwa(_OK, _RESERVA)
    assert (
        component_down_problems("initech", "Initech", snapshot, now=_NOW, stale_after=_WEEK) == []
    )


def test_component_down_ignora_servidor_retirado_hace_meses():
    retirado = {"user": "PVWAAppUser", "connected": False, "last_logon": _ts(1400)}
    snapshot = _pvwa(_OK, retirado)
    assert component_down_problems("koa", "Globex", snapshot, now=_NOW, stale_after=_WEEK) == []


def test_component_down_cuenta_la_que_se_logueo_hace_poco():
    caida = {"user": "PSMApp_CON02", "connected": False, "last_logon": _ts(0.5)}
    (p,) = component_down_problems(
        "lab", "Lab", _pvwa(_OK, caida, _RESERVA), now=_NOW, stale_after=_WEEK
    )
    assert "1/2" in p.summary
    assert p.detail["connected"] == 1
    assert p.detail["total"] == 2
    assert p.detail["ignored_instances"] == ["PVWAAppUser"]


def test_component_down_cuenta_la_que_pam_vio_conectada_hace_poco():
    """`last_logon` es el último inicio de sesión, no el último contacto:
    una instancia que llevaba semanas conectada y se cae tiene un
    `last_logon` viejo, pero PAM Web Console la vio conectada en la corrida anterior."""
    larga = {"user": "PSMApp_X", "connected": False, "last_logon": _ts(40)}
    seen = {("PVWA", "PSMApp_X"): _NOW - timedelta(minutes=15)}
    (p,) = component_down_problems(
        "koa", "Globex", _pvwa(_OK, larga), now=_NOW, stale_after=_WEEK, seen_connected=seen
    )
    assert "1/2" in p.summary
    assert p.detail["ignored_instances"] == []


def test_component_down_todas_fantasma_no_es_problema():
    snapshot = _pvwa(_RESERVA)
    assert component_down_problems("koa", "Globex", snapshot, now=_NOW, stale_after=_WEEK) == []


def test_component_down_last_logon_en_milisegundos():
    caida = {"user": "X", "connected": False, "last_logon": _ts(1) * 1000}
    (p,) = component_down_problems("koa", "K", _pvwa(_OK, caida), now=_NOW, stale_after=_WEEK)
    assert "1/2" in p.summary


def _acc(i: str, auto: bool, user: str = "svc") -> dict:
    return {"id": i, "user_name": user, "address": "h", "safe_name": "S", "auto_managed": auto}


def test_unmanaged_un_solo_problema_por_tenant_descontando_exentas():
    accounts = [_acc("1", True), _acc("2", False), _acc("3", False), _acc("4", False)]
    (p,) = unmanaged_account_problems("koa", "Globex", accounts, exempt_ids={"3"})
    assert p.rule == RULE_UNMANAGED_ACCOUNT
    assert p.target == "_tenant"
    assert p.detail["count"] == 2
    assert p.detail["exempt"] == 1
    assert "2 cuentas" in p.summary
    assert p.severity == "warning"


def test_unmanaged_sin_pendientes_no_hay_problema():
    accounts = [_acc("1", True), _acc("2", False)]
    assert unmanaged_account_problems("koa", "K", accounts, exempt_ids={"2"}) == []
    assert unmanaged_account_problems("koa", "K", [], exempt_ids=set()) == []


def test_unmanaged_limita_los_ejemplos():
    accounts = [_acc(str(i), False, user=f"u{i:02d}") for i in range(20)]
    (p,) = unmanaged_account_problems("koa", "K", accounts, exempt_ids=set())
    assert p.detail["count"] == 20
    assert len(p.detail["examples"]) == 5


def test_safe_sin_cpm_solo_si_tiene_cuentas():
    safes = [
        {"safeName": "Prod", "managingCPM": ""},
        {"safeName": "Ok", "managingCPM": "PasswordManager"},
        {"safeName": "Vacio", "managingCPM": ""},  # sin cuentas
        {"safeName": "VaultInternal", "managingCPM": ""},  # de sistema, con cuentas
        {"safeName": "notification engine", "managingCPM": ""},
    ]
    accounts = {"Prod": 3, "Ok": 5, "VaultInternal": 1, "notification engine": 3}
    problems = safe_without_cpm_problems("koa", "Globex", safes, accounts)
    assert [p.target for p in problems] == ["Prod"]
    assert problems[0].rule == RULE_SAFE_WITHOUT_CPM
    assert "3 cuentas" in problems[0].summary


def test_unmanaged_ignora_las_cuentas_de_safes_de_sistema():
    accounts = [
        {**_acc("1", False), "safe_name": "PSM"},
        {**_acc("2", False), "safe_name": "VaultInternal"},
        {**_acc("3", False), "safe_name": "Prod"},
    ]
    (p,) = unmanaged_account_problems("koa", "K", accounts, exempt_ids=set())
    assert p.detail["count"] == 1


# --- reconocer y silenciar (docs/specs/alertas-reconocer-silenciar.md) ---


def test_reconocimiento_caduca_a_las_24_horas():
    from app.domain.alerts import ACK_HOURS, ack_active, ack_until

    now = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
    assert ack_active(None, now) is False
    assert ack_until(None) is None
    acked = now - timedelta(hours=ACK_HOURS - 1)
    assert ack_active(acked, now) is True
    assert ack_active(now - timedelta(hours=ACK_HOURS), now) is False
    # fechas sin zona (SQLite) se tratan como UTC
    assert ack_active(acked.replace(tzinfo=None), now) is True


def test_silencio_cubre_por_regla_tenant_y_target():
    from app.domain.alerts import Silence, matching_silence

    now = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
    later = now + timedelta(hours=2)
    silences = [
        Silence(1, RULE_COMPONENT_DOWN, "a", None, later),  # todo el tenant
        Silence(2, RULE_COMPONENT_DOWN, "b", "PSM", later),  # un target
        Silence(3, RULE_COMPONENT_DOWN, "c", None, now - timedelta(minutes=1)),  # vencido
    ]
    find = lambda rule, tenant, target: matching_silence(rule, tenant, target, silences, now)  # noqa: E731
    assert find(RULE_COMPONENT_DOWN, "a", "CPM").id == 1
    assert find(RULE_COMPONENT_DOWN, "b", "PSM").id == 2
    assert find(RULE_COMPONENT_DOWN, "b", "CPM") is None
    assert find(RULE_COMPONENT_DOWN, "c", "CPM") is None  # vencido
    assert find(RULE_APPROVAL_PENDING, "a", "x") is None  # otra regla
    assert find(RULE_COMPONENT_DOWN, None, "CPM") is None  # global no coincide con tenant


def test_si_hay_varios_silencios_gana_el_que_vence_mas_tarde():
    from app.domain.alerts import Silence, matching_silence

    now = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
    s = [
        Silence(1, RULE_COMPONENT_DOWN, "a", None, now + timedelta(hours=1)),
        Silence(2, RULE_COMPONENT_DOWN, "a", "CPM", now + timedelta(hours=5)),
    ]
    assert matching_silence(RULE_COMPONENT_DOWN, "a", "CPM", s, now).id == 2


def test_aviso_del_fabricante_con_palabra_ignorada_se_descarta():
    from app.domain.alerts import is_ignored_notice, vendor_status_problems

    assert is_ignored_notice("EPM SaaS upgrade", ["epm"]) is True
    assert is_ignored_notice("Privilege Cloud", ["epm"]) is False
    assert is_ignored_notice("Privilege Cloud", [""]) is False  # vacía no coincide con todo
    base = {"type": "planned", "timeline_state": "future", "begins_at": None}
    summary = {
        "upcoming_notices": [
            {**base, "id": "1", "subject": "EPM SaaS upgrade"},
            {**base, "id": "2", "subject": "Scheduled Maintenance"},
        ]
    }
    assert len(vendor_status_problems(summary)) == 2
    assert [p.target for p in vendor_status_problems(summary, ignored_keywords=["EPM"])] == ["2"]


# --- export WORM del audit_log (R6 de docs/specs/audit-worm-export.md) ----- #

_NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)


def test_audit_export_apagado_no_genera_problema():
    # sin destinatario age el export está desactivado a propósito
    assert audit_export_stale_problems(enabled=False, last_segment_at=None, now=_NOW) == []
    old = _NOW - timedelta(days=30)
    assert audit_export_stale_problems(enabled=False, last_segment_at=old, now=_NOW) == []


def test_audit_export_reciente_no_genera_problema():
    last = _NOW - timedelta(hours=35)
    assert audit_export_stale_problems(enabled=True, last_segment_at=last, now=_NOW) == []


def test_audit_export_atrasado_genera_problema_critico():
    last = _NOW - timedelta(hours=37)
    problems = audit_export_stale_problems(enabled=True, last_segment_at=last, now=_NOW)
    assert len(problems) == 1
    p = problems[0]
    assert p.rule == RULE_AUDIT_EXPORT_STALE
    assert p.tenant_id is None
    assert p.target == "audit-export"
    assert "37 h" in p.summary
    assert p.detail["age_hours"] == 37
    assert severity_of(p.rule, p.target, p.detail) == "critical"


def test_audit_export_dos_noches_fallidas_supera_el_limite():
    last = _NOW - timedelta(hours=49)  # dos corridas nocturnas perdidas
    assert len(audit_export_stale_problems(enabled=True, last_segment_at=last, now=_NOW)) == 1


def test_audit_export_habilitado_sin_ningun_segmento_es_problema():
    problems = audit_export_stale_problems(enabled=True, last_segment_at=None, now=_NOW)
    assert len(problems) == 1
    assert "nunca" in problems[0].summary


def test_audit_export_acepta_fecha_sin_zona_horaria():
    # SQLite devuelve datetimes naive
    last = (_NOW - timedelta(hours=40)).replace(tzinfo=None)
    assert len(audit_export_stale_problems(enabled=True, last_segment_at=last, now=_NOW)) == 1
