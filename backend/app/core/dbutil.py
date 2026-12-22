"""Utilidades de base de datos."""

from __future__ import annotations

from typing import Any


def rowcount(result: Any) -> int:
    """Filas afectadas por un `UPDATE`/`DELETE` ejecutado con `session.execute`.

    En SQLAlchemy 2.0 `execute()` devuelve un `CursorResult` (con `rowcount`);
    en la 2.1 devuelve un `Result` genérico, sin ese atributo en los tipos. Esta
    función lo lee igual con las dos versiones, sin un `cast` que mypy marque
    como redundante en una y como necesario en la otra. Si el driver no informa
    el dato (`None` o -1), devuelve 0.
    """
    return max(int(getattr(result, "rowcount", 0) or 0), 0)
