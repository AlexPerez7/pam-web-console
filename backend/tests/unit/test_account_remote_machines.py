from __future__ import annotations

from app.reports import REGISTRY
from app.reports.account_remote_machines import compute_account_remote_machines

ACCOUNTS = [
    {
        "name": "svc-b",
        "userName": "svc-b",
        "platformId": "WinDomain",
        "safeName": "Dominio",
        "remoteMachinesAccess": {
            "remoteMachines": "srv02;srv01",
            "accessRestrictedToRemoteMachines": True,
        },
    },
    {
        "name": "svc-a",
        "userName": "svc-a",
        "platformId": "WinDomain",
        "safeName": "Dominio",
        "remoteMachinesAccess": {"remoteMachines": "srv03"},
    },
    {"name": "root", "userName": "root", "platformId": "UnixSSH", "safeName": "Linux"},
]


def test_una_fila_por_cuenta_y_maquina_sin_cuentas_sin_maquinas():
    rows = compute_account_remote_machines(ACCOUNTS)
    assert [(r["name"], r["remoteMachine"]) for r in rows] == [
        ("svc-a", "srv03"),
        ("svc-b", "srv01"),
        ("svc-b", "srv02"),
    ]
    assert rows[0]["accessRestricted"] is False
    assert rows[1]["accessRestricted"] is True


def test_registrado_en_el_catalogo():
    assert REGISTRY["account-remote-machines"].catalog()["category"] == "Cuentas"
