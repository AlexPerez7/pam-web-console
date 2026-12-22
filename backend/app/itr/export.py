"""Copia en carpeta de los ITR que genera el worker, para que una
automatización externa pueda tomarlos (docs/specs/done/itr-export-carpeta.md).
La fuente de verdad sigue siendo `itr_report_runs`; esto es una copia.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

# sólo los archivos que escribe este módulo: la limpieza no toca nada más
_OWN_FILE = re.compile(r"^itr_report_.+\.(html|tmp)$")
_DAY_S = 86400


def filename(tenant_id: str, period: str, trigger: str) -> str:
    suffix = "" if trigger == "scheduled" else "_manual"
    return f"itr_report_{tenant_id}_{period}{suffix}.html"


def write_report(directory: Path, name: str, html: str) -> int:
    """Escribe el HTML de forma atómica (`.tmp` + rename) con permisos 600 y
    devuelve su tamaño en bytes. No crea la carpeta: si falta, es que no está
    montada en este contenedor y hay que enterarse. Lanza `OSError`."""
    data = html.encode("utf-8")
    final = directory / name
    tmp = directory / f"{name}.tmp"
    tmp.unlink(missing_ok=True)  # resto de una escritura cortada
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, final)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return len(data)


def purge_dir(directory: Path, keep_days: int, *, now: float | None = None) -> int:
    """Borra los archivos propios con más de `keep_days` días (0 = sin límite).
    Devuelve cuántos borró. Lanza `OSError`."""
    if keep_days <= 0:
        return 0
    cutoff = (time.time() if now is None else now) - keep_days * _DAY_S
    deleted = 0
    for path in directory.iterdir():
        if (
            _OWN_FILE.match(path.name)
            and path.is_file()
            and not path.is_symlink()
            and path.stat().st_mtime < cutoff
        ):
            path.unlink()
            deleted += 1
    return deleted
