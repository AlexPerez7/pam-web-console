"""Tipos de validación reutilizables para los cuerpos de la API."""

from __future__ import annotations

from typing import Annotated

from fastapi import Path
from pydantic import AfterValidator


def _reject_nul(value: str) -> str:
    # Postgres no acepta \x00 en columnas de texto: sin esto el INSERT falla
    # con un 500 (hallazgo del pentest del 2026-10-21).
    if "\x00" in value:
        raise ValueError("no puede contener caracteres nulos")
    return value


NoNulStr = Annotated[str, AfterValidator(_reject_nul)]

# Las claves primarias son `Integer` (int4) en Postgres: un id mayor desborda en
# la consulta y termina en 500 (hallazgo del pentest del 2026-10-21). Se acota
# en el borde para responder 422.
MAX_DB_ID = 2**31 - 1
DbId = Annotated[int, Path(ge=1, le=MAX_DB_ID)]

# Tope razonable para un Unix time recibido por query (año 2100).
MAX_UNIX_TIME = 4_102_444_800
