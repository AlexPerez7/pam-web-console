"""user-login-activity -- el listado de `/API/Users` no trae
`lastSuccessfulLoginDate`; sólo el detalle (sondeo contra `lab`,
2026-11-19)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.cyberark import CyberArkError
from app.reports import REGISTRY
from app.reports.user_login_activity import (
    SCRIPT_TYPES,
    _run,
    compute_user_login_activity,
    report,
    select_users,
)

NOW = datetime.fromtimestamp(1795094820, tz=UTC)  # PvwaUtcDateTime del sondeo
DAY = 86400


def _user(uid, name, user_type="EPVUser", **extra):
    return {
        "id": uid,
        "username": name,
        "userType": user_type,
        "componentUser": False,
        "enableUser": True,
        "suspended": False,
        "source": "CyberArk",
        **extra,
    }


def _by_name(rows):
    return {r["username"]: r for r in rows}


def test_login_reciente_no_es_inactivo():
    users = [_user(1, "reciente")]
    details = {"1": {"lastSuccessfulLoginDate": 1795094561}}  # valor real del sondeo
    (row,) = compute_user_login_activity(users, details, 60, now=NOW)
    assert row["inactivo"] is False
    assert row["daysSinceLogin"] == 0
    assert row["lastLogin"] == 1795094561


def test_login_viejo_supera_el_umbral():
    users = [_user(1, "viejo"), _user(2, "justo")]
    details = {
        "1": {"lastSuccessfulLoginDate": 1795094820 - 100 * DAY},
        "2": {"lastSuccessfulLoginDate": 1795094820 - 60 * DAY},  # exactamente 60: no supera
    }
    rows = _by_name(compute_user_login_activity(users, details, 60, now=NOW))
    assert rows["viejo"]["inactivo"] is True
    assert rows["viejo"]["daysSinceLogin"] == 100
    assert rows["justo"]["inactivo"] is False


def test_nunca_inicio_sesion_es_inactivo_como_el_script():
    users = [_user(1, "cero"), _user(2, "ausente"), _user(3, "nulo"), _user(4, "texto")]
    details = {
        "1": {"lastSuccessfulLoginDate": 0},
        "2": {},
        "3": {"lastSuccessfulLoginDate": None},
        "4": {"lastSuccessfulLoginDate": "no-es-numero"},
    }
    for row in compute_user_login_activity(users, details, 60, now=NOW):
        assert row["inactivo"] is True
        assert row["lastLogin"] is None
        assert row["daysSinceLogin"] is None


def test_acepta_el_epoch_como_texto():
    details = {"1": {"lastSuccessfulLoginDate": "1795094561"}}
    (row,) = compute_user_login_activity([_user(1, "u")], details, 60, now=NOW)
    assert row["lastLogin"] == 1795094561


def test_detalle_no_disponible_queda_sin_veredicto():
    (row,) = compute_user_login_activity([_user(1, "u")], {"1": None}, 60, now=NOW)
    assert row["inactivo"] is None
    assert "No se pudo consultar" in row["hallazgo"]


def test_usuario_sin_tipo_lleva_hallazgo():
    users = [{"id": 9, "username": "mikeaimaccount", "componentUser": True}]
    (row,) = compute_user_login_activity(users, {"9": {}}, 60, now=NOW)
    assert row["userType"] == "(sin tipo)"
    assert row["componentUser"] is True
    assert row["consumeLicencia"] is False
    assert "Sin tipo de usuario" in row["hallazgo"]


def test_consume_licencia_solo_epvuser_y_extuser():
    users = [
        _user(1, "a", "EPVUser"),
        _user(2, "b", "ExtUser"),
        _user(3, "c", "CPM"),
        _user(4, "d", "BasicUser"),
    ]
    rows = _by_name(compute_user_login_activity(users, {}, 60, now=NOW))
    assert [rows[n]["consumeLicencia"] for n in "abcd"] == [True, True, False, False]


def test_inactivos_primero_y_de_mas_a_menos_dias():
    users = [_user(1, "activo"), _user(2, "viejo"), _user(3, "nunca"), _user(4, "medio")]
    details = {
        "1": {"lastSuccessfulLoginDate": 1795094820 - 1 * DAY},
        "2": {"lastSuccessfulLoginDate": 1795094820 - 200 * DAY},
        "3": {},
        "4": {"lastSuccessfulLoginDate": 1795094820 - 90 * DAY},
    }
    rows = compute_user_login_activity(users, details, 60, now=NOW)
    assert [r["username"] for r in rows] == ["nunca", "viejo", "medio", "activo"]


def test_select_users_filtra_por_tipo_pero_deja_pasar_los_sin_tipo():
    users = [
        _user(1, "epv", "EPVUser"),
        _user(2, "cpm", "CPM"),
        _user(3, "admin", "Built-InAdmins"),
        {"id": 4, "username": "sin"},
    ]
    names = [u["username"] for u in select_users(users, set(SCRIPT_TYPES))]
    assert names == ["epv", "cpm", "sin"]
    assert [u["username"] for u in select_users(users, {"Built-InAdmins"})] == ["admin", "sin"]


class _Client:
    def __init__(self, users, details, failing=()):
        self._users = users
        self._details = details
        self._failing = set(failing)
        self.detail_calls: list[str] = []

    async def list_users(self):
        return self._users

    async def get_user(self, uid):
        self.detail_calls.append(uid)
        if uid in self._failing:
            raise CyberArkError("boom")
        return self._details[uid]


async def test_run_por_defecto_usa_los_tipos_del_script_y_resume():
    users = [
        _user(1, "epv", "EPVUser"),
        _user(2, "cpm", "CPM"),
        _user(3, "admin", "Built-InAdmins"),  # no está en el default: no se consulta
        {"id": 4, "username": "sin", "componentUser": True},
    ]
    detail = {"lastSuccessfulLoginDate": 1}  # 1970: muy inactivo
    client = _Client(users, {"1": detail, "2": detail, "4": {}})
    result = await _run(client, {})
    assert sorted(client.detail_calls) == ["1", "2", "4"]
    assert result.meta["usuarios"] == 3
    assert result.meta["sin_tipo"] == 1
    assert result.meta["inactivos"] == 3
    assert result.meta["nunca_iniciaron_sesion"] == 1
    assert result.meta["umbral_dias"] == 60
    assert "EPVUser: 1" in result.meta["por_tipo"]


async def test_run_respeta_tipos_y_umbral_elegidos():
    users = [_user(1, "epv", "EPVUser"), _user(2, "admin", "Built-InAdmins")]
    client = _Client(users, {"2": {"lastSuccessfulLoginDate": 1795094820 - 5 * DAY}})
    result = await _run(client, {"tipos": "Built-InAdmins", "inactive_days": "3"})
    assert client.detail_calls == ["2"]
    assert result.meta["umbral_dias"] == 3
    assert result.rows[0]["username"] == "admin"
    assert result.rows[0]["inactivo"] is True


async def test_run_avisa_los_usuarios_cuyo_detalle_fallo_sin_abortar():
    users = [_user(1, "ok"), _user(2, "falla")]
    client = _Client(users, {"1": {}}, failing={"2"})
    result = await _run(client, {})
    assert len(result.rows) == 2
    assert "1 usuario" in result.meta["aviso"]


def test_registrado_heavy_y_con_sus_parametros():
    assert REGISTRY["user-login-activity"] is report
    assert report.heavy is True
    assert {p.key for p in report.params} == {"inactive_days", "tipos"}
