"""El reporte ITR no puede contradecirse a sí mismo (revisión del reporte de
Acme, docs/specs/done/itr-correcciones-acme.md punto 1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app import analysis
from app.itr import analysis as itr_analysis


def _epoch(days_ago: float) -> int:
    return int((datetime.now(UTC) - timedelta(days=days_ago)).timestamp())


def _accounts() -> list[dict]:
    return [
        {"id": "1", "name": "usada", "platformId": "P"},
        {"id": "2", "name": "solo-fallas", "platformId": "P"},
        {"id": "3", "name": "sin-uso", "platformId": "P"},
    ]


def _activities() -> dict:
    return {
        "1": [
            {"Action": "PSM Connect", "Date": _epoch(2), "User": "op"},
            {
                "Action": "PSM Disconnect",
                "Date": _epoch(2) + 1800,
                "User": "op",
                "MoreInfo": "Session Duration: 00:30:00, PSM Server: PSM01",
            },
        ],
        "2": [
            {"Action": "PSM Connect failed", "Date": _epoch(1), "User": "op"},
            {"Action": "PSM Connect Failed", "Date": _epoch(3), "User": "op"},
        ],
        "3": [],
    }


def test_sesiones_mismo_criterio_en_las_tres_vistas():
    accounts = _accounts()
    acts = _activities()

    activity = itr_analysis.analyze_account_activity(accounts, acts)
    table = itr_analysis.analyze_accounts_table(accounts, acts, sort=False)
    sessions = itr_analysis.analyze_concurrent_sessions(acts, accounts=accounts)

    by_id = {r["account_id"]: r["sessions_30d"] for r in activity["rows"]}
    # una conexión fallida no es uso
    assert by_id == {"1": 1, "2": 0, "3": 0}
    assert activity["used"] == 1

    # la tabla de cuentas coincide: sólo la cuenta usada tiene último inicio
    last = [r["last_logon"] for r in table]
    assert last[0] != "Nunca"
    assert last[1] == "Nunca"
    assert last[2] == "Nunca"

    # y la sesión completa se reconstruye
    assert sessions["sessions_counted"] == 1


def test_psm_connect_con_texto_extra_cuenta_igual_en_todas_las_vistas():
    accounts = [{"id": "1", "name": "a", "platformId": "P"}]
    acts = {"1": [{"Action": "PSM Connect (RDP)", "Date": _epoch(1), "User": "op"}]}

    activity = itr_analysis.analyze_account_activity(accounts, acts)
    table = itr_analysis.analyze_accounts_table(accounts, acts)

    assert activity["used"] == 1
    assert table[0]["last_logon"] != "Nunca"


def test_compliance_por_plataforma_suma_lo_mismo_que_el_encabezado():
    now = datetime.now(UTC)
    fresh = int((now - timedelta(days=5)).timestamp())
    old = int((now - timedelta(days=400)).timestamp())
    accounts = [
        # vencida, pero con excepción manual -> cumple en el encabezado
        {
            "id": "a",
            "platformId": "P",
            "safeName": "S",
            "secretManagement": {"lastModifiedTime": old},
        },
        # al día
        {
            "id": "b",
            "platformId": "P",
            "safeName": "S",
            "secretManagement": {"lastModifiedTime": fresh},
        },
        # al día pero en PolicyFailures
        {
            "id": "c",
            "platformId": "P",
            "safeName": "S",
            "secretManagement": {"lastModifiedTime": fresh},
        },
    ]
    platforms = [
        {
            "general": {"id": "P", "name": "P", "active": True},
            "credentialsManagement": {
                "requirePasswordChangeEveryXDays": 90,
                "performPeriodicChange": True,
            },
        }
    ]
    safes = [{"safeName": "S", "managingCPM": "PasswordManager"}]
    kwargs = {
        "policy_failure_ids": {"c"},
        "platform_days": {"P": 90},
        "default_stale_days": 90,
        "exempt_ids": {"a"},
    }

    header = analysis.compliance_breakdown(accounts, filter_counts={}, **kwargs)
    rows = itr_analysis.analyze_compliance_by_platform(
        accounts,
        platforms,
        safes,
        {},
        non_compliant_ids=analysis.non_compliant_account_ids(accounts, **kwargs),
    )

    assert header["compliant"] == 2
    assert sum(r["compliant"] for r in rows) == header["compliant"]


def test_compliance_por_plataforma_sin_ids_mantiene_el_criterio_de_itr():
    accounts = [{"id": "x", "platformId": "", "secretManagement": {}}]
    rows = itr_analysis.analyze_compliance_by_platform(accounts, [], [], {})
    # sin lastModifiedTime -> NeverManaged -> no cumple
    assert rows[0]["compliant"] == 0


# --- Punto 2: falsos positivos ------------------------------------------- #


def test_safes_de_sistema_incluyen_los_del_usuario_del_cpm():
    from app.api.itr import _in_system_safe, _itr_system_safes

    component_lists = [None, None, [{"ComponentUserName": "RBPAIBDDLP01"}], None]
    names = _itr_system_safes(component_lists)

    assert _in_system_safe("PSM", names)
    assert _in_system_safe("TelemetryConfig", names)
    assert _in_system_safe("RBPAIBDDLP01_Accounts", names)
    assert not _in_system_safe("Cuentas de servicio", names)


def test_safes_sin_cpm_cuenta_solo_los_que_tienen_cuentas():
    safes = [
        {"safeName": "vacio", "managingCPM": "", "accounts": []},
        {"safeName": "con-cuentas", "managingCPM": "", "accounts": [None, None]},
        {"safeName": "ok", "managingCPM": "PasswordManager", "accounts": [None]},
    ]
    out = itr_analysis.analyze_safes(safes)

    assert out["no_cpm_count"] == 2
    assert out["no_cpm_with_accounts_count"] == 1
    assert out["with_accounts_count"] == 2
    assert out["no_cpm_with_accounts"] == [("con-cuentas", 2)]


def test_hallazgos_de_safes_listan_los_afectados_y_singular():
    from app.itr.report_builder import _build_findings

    findings = _build_findings(
        {"total": 1, "never_verified": 0, "never_changed": 0, "no_platform": 0},
        {"compliant_pct": 100},
        {"accounts_with_failed_status": 0},
        {},
        [],
        {"no_periodic_rotation": 0, "total": 0, "rows": []},
        {
            "no_cpm_with_accounts_count": 2,
            "with_accounts_count": 3,
            "no_cpm_with_accounts": [("A", 10), ("B", 1)],
            "concentrated_admin_count": 1,
            "concentrated_admin_names": ["C"],
            "empty_count": 0,
        },
        {"rows": []},
        [],
        [],
        {"unused": 0, "total_known": 0, "window_days": 30},
        {"long_session_count": 0, "off_hours_pct": 0, "by_server": []},
        0,
        0,
    )
    no_cpm = next(f for f in findings if "CPM asignado" in f["text"])
    assert no_cpm["detail_items"] == ["A (10 cuentas)", "B (1 cuenta)"]
    concentrated = next(f for f in findings if "concentrada" in f["text"])
    assert concentrated["text"].startswith("1 Safe tiene ")
    assert concentrated["detail_items"] == ["C"]


def test_plataforma_usada_solo_por_cuentas_de_sistema_no_esta_sin_uso():
    platforms = [
        {"general": {"id": "PSMUsers", "active": True}},
        {"general": {"id": "Huerfana", "active": True}},
    ]
    out = itr_analysis.analyze_platforms(platforms, {}, system_platform_ids={"PSMUsers"})

    assert out["unused_active"] == 1


def test_usuarios_de_integracion_no_cuentan_como_nunca_logueados():
    from app.itr.report_builder import _is_non_interactive_user

    assert _is_non_interactive_user({"username": "x@t", "user_type": "OAuth2"})
    assert _is_non_interactive_user(
        {"username": "identity-dpa-privilege-integration-user$@t", "user_type": "Algo"}
    )
    assert _is_non_interactive_user({"username": "PSMApp_X", "system_user": True})
    assert not _is_non_interactive_user(
        {"username": "persona_ext@cliente.example", "user_type": "User"}
    )


def test_cpm_scanner_no_es_critico_ni_se_duplica():
    from app.itr.report_builder import _build_findings

    connectors = [
        {
            "is_ok": False,
            "acronym": "cpm scanner",
            "component_name": "Central Policy Manager Scanner",
            "update_available": "Al día",
        },
        {
            "is_ok": True,
            "acronym": "cpm",
            "component_name": "Password Manager",
            "update_available": "Al día",
        },
    ]
    findings = _build_findings(
        {"total": 1, "never_verified": 0, "never_changed": 0, "no_platform": 0},
        {"compliant_pct": 100},
        {"accounts_with_failed_status": 0},
        {},
        [],
        {"no_periodic_rotation": 0, "total": 0, "rows": []},
        {"no_cpm_with_accounts_count": 0, "concentrated_admin_count": 0, "empty_count": 0},
        {"rows": []},
        connectors,
        [],
        {"unused": 0, "total_known": 0, "window_days": 30},
        {"long_session_count": 0, "off_hours_pct": 0, "by_server": []},
        0,
        0,
        infra_summary={
            "services_stopped": 0,
            "scanner_services_stopped": 1,
            "certs_expiring": 0,
        },
    )
    severities = [(f["category"], f["severity"]) for f in findings]

    assert ("Componentes", "crit") not in severities
    assert ("Infraestructura", "crit") not in severities
    assert sum(1 for f in findings if "CPM Scanner" in f["text"]) == 1


# --- Punto 3: criterios -------------------------------------------------- #


def test_infra_marca_antiguedad_y_umbral_de_certificado(tmp_path):
    import json
    from datetime import date

    from app.itr import infra_data

    (tmp_path / "HealthCheck_SRV_1.json").write_text(
        json.dumps(
            {
                "Servidor": "SRV",
                "Fecha": "2026-10-06 13:04",
                "CertificadoRDP": {"Nombre": "CN=SRV", "FechaVencimiento": "2026-12-14"},
            }
        ),
        encoding="utf-8",
    )
    out = infra_data.load_infra_data(str(tmp_path), report_date=date(2026, 11, 13))
    srv = out["servers"][0]

    assert srv["checked_age_days"] == 38
    # 31 días: antes salía "no próximo a vencer" (umbral 30)
    assert srv["rdp_certificate"]["days_remaining"] == 31
    assert srv["rdp_certificate"]["expiring_soon"] is True


def _findings_with_infra(infra_summary):
    from app.itr.report_builder import _build_findings

    return _build_findings(
        {"total": 1, "never_verified": 0, "never_changed": 0, "no_platform": 0},
        {"compliant_pct": 100},
        {"accounts_with_failed_status": 0},
        {},
        [],
        {"no_periodic_rotation": 0, "total": 0, "rows": []},
        {"no_cpm_with_accounts_count": 0, "concentrated_admin_count": 0, "empty_count": 0},
        {"rows": []},
        [],
        [],
        {"unused": 0, "total_known": 0, "window_days": 30},
        {"long_session_count": 0, "off_hours_pct": 0, "by_server": []},
        0,
        0,
        infra_summary=infra_summary,
    )


def test_infra_desactualizada_y_servidores_sin_datos_generan_hallazgos():
    findings = _findings_with_infra(
        {
            "services_stopped": 0,
            "certs_expiring": 1,
            "certs_urgent": 0,
            "stale_servers": [
                {"hostname": "RBSCLPVWA02", "age_days": 38, "checked_at": "2026-10-06 13:04"}
            ],
            "missing_hosts": ["RBPAIBDDLP01"],
        }
    )
    texts = {(f["severity"], f["text"]) for f in findings}

    assert any(s == "warn" and "hace 38 días" in t for s, t in texts)
    assert any(s == "warn" and "RBPAIBDDLP01" in t for s, t in texts)
    # certificado entre 30 y 60 días: advertencia, no crítico
    assert any(s == "warn" and "certificado" in t for s, t in texts)
    assert not any(s == "crit" for s, _ in texts)


def test_horario_laboral_en_hora_local_y_no_en_utc():
    # Un martes a las 10:00 UTC son las 07:00 en Santiago (UTC-3 en
    # noviembre): dentro del horario laboral en UTC, fuera en hora local.
    start = datetime(2026, 11, 10, 10, 0, tzinfo=UTC)
    end = int(start.timestamp()) + 1800
    acts = {
        "1": [
            {
                "Action": "PSM Disconnect",
                "Date": end,
                "User": "op",
                "MoreInfo": "Session Duration: 00:30:00, PSM Server: PSM01",
            }
        ]
    }
    accounts = [{"id": "1", "name": "a"}]
    import app.itr.analysis as mod

    real_now = mod.datetime

    class _FixedNow(real_now):
        @classmethod
        def now(cls, tz=None):
            return real_now(2026, 11, 13, 12, 0, tzinfo=UTC).astimezone(tz)

    mod.datetime = _FixedNow
    try:
        out = itr_analysis.analyze_concurrent_sessions(acts, accounts=accounts)
    finally:
        mod.datetime = real_now

    assert out["off_hours_count"] == 1
    assert out["off_hours_sessions"][0]["start_txt"] == "10-11-2026 07:00"
    assert out["hour_values"][7] == 1


# --- Punto 5: presentación ----------------------------------------------- #


def test_estados_de_la_api_se_muestran_en_espanol():
    from app.itr.report_builder import TAB_ORDER, estado_es

    assert estado_es("Active") == "Activo"
    assert estado_es("Not Invited") == "No invitado"
    assert estado_es("Stopped") == "Detenido"
    assert estado_es("DISABLE") == "No"
    assert estado_es("Group") == "Grupo"
    # lo que no está en el mapa (tipos técnicos) sale tal cual
    assert estado_es("EPVUser") == "EPVUser"
    labels = dict(TAB_ORDER)
    assert labels["users"] == "Usuarios"
    assert labels["kpis"] == "KPIs"


def test_un_solo_hallazgo_de_uso_psm():
    from app.itr.report_builder import _build_findings

    findings = _build_findings(
        {"total": 10, "never_verified": 0, "never_changed": 0, "no_platform": 0},
        {"compliant_pct": 100},
        {"accounts_with_failed_status": 0},
        {},
        [],
        {"no_periodic_rotation": 0, "total": 0, "rows": []},
        {"no_cpm_with_accounts_count": 0, "concentrated_admin_count": 0, "empty_count": 0},
        {"rows": []},
        [],
        [],
        {"unused": 10, "total_known": 10, "window_days": 30},
        {"long_session_count": 0, "off_hours_pct": 0, "by_server": []},
        10,
        100.0,
    )
    psm = [f for f in findings if "PSM" in f["text"]]
    assert len(psm) == 1
    assert "últimos 30 días" in psm[0]["text"]
