"""URL de un miembro de safe o grupo cuando el nombre tiene un punto: el PVWA
responde 404 sin la barra final (probado en el lab el 2026-12-11)."""

from __future__ import annotations

from typing import Any

import pytest

from app.cyberark.client import CyberArkClient, member_path_segment


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("usuario.prueba@cyberark.cloud.52532", "usuario.prueba%40cyberark.cloud.52532/"),
        ("felipe.acevedo@pamlab", "felipe.acevedo%40pamlab/"),
        ("PSMAppUsers", "PSMAppUsers"),
        ("DOMINIO\\usuario", "DOMINIO%5Cusuario"),
        ("Grupo con espacios", "Grupo%20con%20espacios"),
    ],
)
def test_member_path_segment(name: str, expected: str) -> None:
    assert member_path_segment(name) == expected


class _Capture(CyberArkClient):
    def __init__(self) -> None:  # sin HTTP ni auth: sólo registra el path
        self.calls: list[tuple[str, str]] = []

    async def delete(self, path: str) -> Any:
        self.calls.append(("DELETE", path))

    async def put(self, path: str, json: Any = None) -> Any:
        self.calls.append(("PUT", path))
        return {}


async def test_remove_y_update_de_miembro_con_punto_usan_barra_final() -> None:
    c = _Capture()
    await c.remove_safe_member("TestSafe", "usuario.prueba@cyberark.cloud.52532")
    await c.update_safe_member("TestSafe", "felipe.acevedo@pamlab", {})
    await c.remove_group_member("12", "usuario.ejemplo@cliente.example")
    await c.remove_safe_member("TestSafe", "PSMAppUsers")
    assert c.calls == [
        ("DELETE", "/API/Safes/TestSafe/Members/usuario.prueba%40cyberark.cloud.52532/"),
        ("PUT", "/API/Safes/TestSafe/Members/felipe.acevedo%40pamlab/"),
        ("DELETE", "/API/UserGroups/12/members/usuario.ejemplo%40cliente.example/"),
        ("DELETE", "/API/Safes/TestSafe/Members/PSMAppUsers"),
    ]
