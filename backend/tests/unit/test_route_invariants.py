"""Invariantes de las rutas que escriben (principios 1 y 2 de AGENTS.md).

Toda ruta POST/PUT/PATCH/DELETE debe:

1. depender de un control de rol (`require_role`, `require_tenant_access`,
   `require_any_tenant_role` o `require_audit_reader`), y
2. auditar: llamar a `audit.record` o a `run_write`, directamente o a través
   de funciones auxiliares del propio paquete `app` a las que llama.

Las excepciones viven en `EXENTAS_ROL` y `EXENTAS_AUDIT`, cada una con su
motivo. Una ruta nueva que no cumpla hace fallar este test: agregarla a una
de esas listas exige justificarla en el PR. Ver
`docs/specs/metodologia-agentes.md` R4.

No usa la DB: sólo construye la app e inspecciona rutas y código fuente.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
import types
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.routing import APIRoute

from app.core import audit, writeop

METODOS_ESCRITURA = {"POST", "PUT", "PATCH", "DELETE"}

# `__qualname__` de las dependencias que cuentan como control de rol.
GUARDAS_DE_ROL = {
    "require_role.<locals>._dep",
    "require_tenant_access.<locals>._dep",
    "require_any_tenant_role.<locals>._dep",
    "require_audit_reader",
}

# (método, path) -> motivo por el que no lleva una dependencia de rol.
EXENTAS_ROL: dict[tuple[str, str], str] = {
    ("POST", "/auth/login"): "previa a la autenticación",
    ("POST", "/auth/refresh"): "previa a la autenticación (usa la cookie de refresh)",
    ("POST", "/auth/logout"): "actúa sólo sobre la sesión propia",
    ("POST", "/auth/change-password"): "actúa sólo sobre la cuenta propia",
    ("POST", "/alerts/{alert_id}/ack"): "rol operator+ en el cuerpo (_require_role_on)",
    ("DELETE", "/alerts/{alert_id}/ack"): "rol operator+ en el cuerpo (_require_role_on)",
    ("POST", "/alerts/silences"): "rol approver+ en el cuerpo (_require_role_on)",
    ("DELETE", "/alerts/silences/{silence_id}"): "rol approver+ en el cuerpo (_require_role_on)",
    ("POST", "/approvals/{approval_id}/reject"): "puede aprobar: se valida en _get_visible",
    ("POST", "/approvals/{approval_id}/cancel"): "sólo quien la solicitó (validado en el cuerpo)",
}

# (método, path) -> motivo por el que el endpoint no audita en el request.
EXENTAS_AUDIT: dict[tuple[str, str], str] = {}

# Funciones cuya llamada cuenta como "audita".
_AUDITORAS: set[Callable[..., Any]] = {audit.record, writeop.run_write}


def _rutas(routes: list[Any]) -> Iterator[APIRoute]:
    """Aplana las rutas. FastAPI 0.141 incluye los routers de forma diferida
    (`_IncludedRouter`): hay que bajar por `original_router`."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif hasattr(r, "original_router"):
            yield from _rutas(r.original_router.routes)


def _dependencias(dependant: Any, acc: set[str]) -> set[str]:
    for d in dependant.dependencies:
        if d.call is not None:
            acc.add(getattr(d.call, "__qualname__", repr(d.call)))
        _dependencias(d, acc)
    return acc


def _resolver(nodo: ast.expr, scope: dict[str, Any]) -> Any:
    """Resuelve `nombre` o `modulo.atributo` contra los globals de la función."""
    if isinstance(nodo, ast.Name):
        return scope.get(nodo.id)
    if isinstance(nodo, ast.Attribute):
        base = _resolver(nodo.value, scope)
        if isinstance(base, types.ModuleType):
            return getattr(base, nodo.attr, None)
    return None


def _audita(fn: Callable[..., Any], visitadas: set[Any], profundidad: int = 0) -> bool:
    fn = inspect.unwrap(fn)
    if fn in _AUDITORAS:
        return True
    if fn in visitadas or profundidad > 4 or not getattr(fn, "__module__", "").startswith("app."):
        return False
    visitadas.add(fn)
    try:
        arbol = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError):
        return False
    scope = getattr(fn, "__globals__", {})
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Call):
            llamada = _resolver(nodo.func, scope)
            if callable(llamada) and _audita(llamada, visitadas, profundidad + 1):
                return True
    return False


@pytest.fixture(scope="module")
def rutas_escritura(request: pytest.FixtureRequest) -> list[tuple[str, APIRoute]]:
    mp = pytest.MonkeyPatch()
    mp.setenv("PAM_ENVIRONMENT", "test")
    mp.setenv("PAM_SECRET_KEY", "test-secret-key-not-for-prod-0123456789abcdef")
    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()
    request.addfinalizer(mp.undo)
    request.addfinalizer(get_settings.cache_clear)
    return [
        (metodo, r)
        for r in _rutas(list(app.routes))
        for metodo in sorted(r.methods & METODOS_ESCRITURA)
    ]


def test_hay_rutas_de_escritura(rutas_escritura: list[tuple[str, APIRoute]]) -> None:
    # Si el aplanado deja de funcionar (cambio interno de FastAPI), los demás
    # tests pasarían en vacío: este lo detecta.
    assert len(rutas_escritura) > 50


def test_toda_escritura_exige_rol(rutas_escritura: list[tuple[str, APIRoute]]) -> None:
    faltan = [
        f"{metodo} {r.path}"
        for metodo, r in rutas_escritura
        if (metodo, r.path) not in EXENTAS_ROL
        and not (_dependencias(r.dependant, set()) & GUARDAS_DE_ROL)
    ]
    assert not faltan, (
        "rutas que escriben sin dependencia de rol (agregue require_tenant_access/"
        "require_role, o justifíquelo en EXENTAS_ROL):\n  " + "\n  ".join(faltan)
    )


def test_toda_escritura_audita(rutas_escritura: list[tuple[str, APIRoute]]) -> None:
    faltan = [
        f"{metodo} {r.path}"
        for metodo, r in rutas_escritura
        if (metodo, r.path) not in EXENTAS_AUDIT and not _audita(r.endpoint, set())
    ]
    assert not faltan, (
        "rutas que escriben sin auditar (use run_write o audit.record, o "
        "justifíquelo en EXENTAS_AUDIT):\n  " + "\n  ".join(faltan)
    )


def test_excepciones_vigentes(rutas_escritura: list[tuple[str, APIRoute]]) -> None:
    # Una excepción de una ruta que ya no existe es letra muerta: se borra.
    existentes = {(metodo, r.path) for metodo, r in rutas_escritura}
    muertas = sorted((set(EXENTAS_ROL) | set(EXENTAS_AUDIT)) - existentes)
    assert not muertas, f"excepciones de rutas que ya no existen: {muertas}"
