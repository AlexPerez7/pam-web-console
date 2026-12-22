"""rowcount -- lectura de filas afectadas independiente de la versión de SQLAlchemy."""

from __future__ import annotations

from types import SimpleNamespace

from app.core.dbutil import rowcount


def test_devuelve_las_filas_afectadas():
    assert rowcount(SimpleNamespace(rowcount=3)) == 3


def test_none_y_negativo_cuentan_como_cero():
    assert rowcount(SimpleNamespace(rowcount=None)) == 0
    assert rowcount(SimpleNamespace(rowcount=-1)) == 0


def test_resultado_sin_atributo_rowcount_cuenta_como_cero():
    assert rowcount(object()) == 0
