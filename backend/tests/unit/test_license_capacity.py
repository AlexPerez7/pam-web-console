"""license-capacity -- respuestas reales de `GET /API/licenses/pcloud/` (sondeo
contra `lab` y captura del portal de Globex, 2026-11-19)."""

from __future__ import annotations

from app.cyberark import CyberArkError
from app.reports import REGISTRY
from app.reports.license_capacity import (
    _run,
    compute_license_capacity,
    pvwa_active_users,
    report,
)

# lab: números como texto, 6 tipos con el mismo total
MSP = {
    "componentName": "Privilege Cloud",
    "optionalSummary": {"name": "License consumption", "used": "11", "total": "22500"},
    "licensesData": [
        {
            "licencesElements": [
                {"name": "Privileged Basic User", "used": "0", "total": "1500"},
                {"name": "Privileged Standard User", "used": "11", "total": "1500"},
                {"name": "Privileged External User", "used": "0", "total": "1500"},
                {"name": "Privileged Standard Lite User", "used": "0", "total": "1500"},
                {"name": "Credential Providers (CPs/CCPs)", "used": "0", "total": "1500"},
                {"name": "Total Applications", "used": "0", "total": "15000"},
            ],
            "licenseSubCategory": "User Types",
        }
    ],
}

GLOBEX = {
    "optionalSummary": {"name": "License consumption", "used": "294", "total": "333"},
    "licensesData": [
        {
            "licenseSubCategory": "User Types",
            "licencesElements": [
                {"name": "Privileged External User", "used": "214", "total": "250"},
                {"name": "Privileged Standard User", "used": "80", "total": "83"},
            ],
        }
    ],
}

SUMMARY = {
    "Components": [
        {
            "ComponentID": "PVWA",
            "ComponentName": "PVWA",
            "Description": "Active Users",
            "ConnectedComponentCount": 1,
            "ComponentTotalCount": 2,
            "ComponentSpecificStat": 1,
        },
        {"ComponentID": "CPM", "ComponentSpecificStat": 2},
    ],
    "Vaults": [],
}


def test_una_fila_por_tipo_en_el_orden_de_la_api():
    rows = compute_license_capacity(MSP)
    assert [r["tipo"] for r in rows][:3] == [
        "Privileged Basic User",
        "Privileged Standard User",
        "Privileged External User",
    ]
    assert len(rows) == 6
    assert {r["categoria"] for r in rows} == {"User Types"}


def test_convierte_los_numeros_de_texto_y_calcula_disponibles_y_porcentaje():
    standard = next(
        r for r in compute_license_capacity(MSP) if r["tipo"] == "Privileged Standard User"
    )
    assert standard["enUso"] == 11
    assert standard["licenciados"] == 1500
    assert standard["disponibles"] == 1489
    assert standard["porcentaje"] == 0.7


def test_globex_porcentajes_altos():
    rows = {r["tipo"]: r for r in compute_license_capacity(GLOBEX)}
    assert rows["Privileged External User"]["porcentaje"] == 85.6
    assert rows["Privileged Standard User"]["porcentaje"] == 96.4
    assert rows["Privileged Standard User"]["disponibles"] == 3


def test_total_vacio_no_rompe_y_deja_vacios_los_calculados():
    data = {"licensesData": [{"licencesElements": [{"name": "X", "used": "5", "total": None}]}]}
    (row,) = compute_license_capacity(data)
    assert row["enUso"] == 5
    assert row["licenciados"] is None
    assert row["disponibles"] is None
    assert row["porcentaje"] is None


def test_respuesta_vacia_o_rara_da_cero_filas():
    assert compute_license_capacity({}) == []
    assert compute_license_capacity({"licensesData": [None, {"licencesElements": [1, None]}]}) == []


def test_pvwa_active_users():
    assert pvwa_active_users(SUMMARY) == 1
    assert pvwa_active_users({"Components": []}) is None
    assert pvwa_active_users(None) is None


class _Client:
    def __init__(self, license_report, summary=None, summary_error=False):
        self._license_report = license_report
        self._summary = summary
        self._summary_error = summary_error

    async def get_license_report(self):
        return self._license_report

    async def components_monitoring_summary(self):
        if self._summary_error:
            raise CyberArkError("boom")
        return self._summary


async def test_run_arma_meta_y_avisa_que_no_hay_vencimiento():
    result = await _run(_Client(MSP, SUMMARY), {})
    assert len(result.rows) == 6
    assert result.meta["consumo_total"] == "11 de 22500"
    assert result.meta["usuarios_activos_pvwa"] == 1
    assert "puerto 1858" in result.meta["aviso_vencimiento"]


async def test_run_sigue_si_falla_el_resumen_de_componentes():
    result = await _run(_Client(MSP, summary_error=True), {})
    assert len(result.rows) == 6
    assert "usuarios_activos_pvwa" not in result.meta
    assert "aviso_conectados" in result.meta


def test_registrado_y_sin_parametros_ni_heavy():
    assert REGISTRY["license-capacity"] is report
    assert report.params == []
    assert report.heavy is False
