"""La cadena de migraciones de Alembic es lineal y reversible.

Con varios agentes trabajando en paralelo, dos ramas pueden crear una
migración con el mismo `down_revision`: Alembic queda con dos cabezas y
`upgrade head` falla en el server. Este test lo detecta en CI sin tocar la
DB (sólo lee los scripts). Reemplaza la reserva manual de números de
migración entre agentes (docs/specs/metodologia-agentes.md R5).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND / "alembic" / "versions"

# archivo -> motivo por el que su downgrade no revierte nada.
SIN_DOWNGRADE_JUSTIFICADO = {
    "0027_super_admin_role.py": "PostgreSQL no permite quitar un valor de un enum",
}


def _scripts() -> ScriptDirectory:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return ScriptDirectory.from_config(cfg)


def test_una_sola_cabeza() -> None:
    heads = _scripts().get_heads()
    assert len(heads) == 1, (
        f"Alembic tiene {len(heads)} cabezas {heads}: dos migraciones apuntan al "
        "mismo down_revision. Renumere la suya y encadénela a la última existente."
    )


def test_numeros_de_archivo_unicos() -> None:
    numeros = [m.group(1) for p in VERSIONS.glob("*.py") if (m := re.match(r"^(\d{4})_", p.name))]
    repetidos = sorted({n for n in numeros if numeros.count(n) > 1})
    assert not repetidos, f"números de migración repetidos: {repetidos}"


def test_toda_migracion_tiene_downgrade() -> None:
    sin_downgrade = []
    for p in sorted(VERSIONS.glob("*.py")):
        arbol = ast.parse(p.read_text(encoding="utf-8-sig"))  # tolera BOM (Windows)
        funcs = {n.name: n for n in arbol.body if isinstance(n, ast.FunctionDef)}
        down = funcs.get("downgrade")
        # un cuerpo vacío (sólo `pass` o docstring) no revierte nada
        vacio = down is None or all(
            isinstance(s, ast.Pass)
            or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
            for s in down.body
        )
        if vacio and p.name not in SIN_DOWNGRADE_JUSTIFICADO:
            sin_downgrade.append(p.name)
    assert not sin_downgrade, f"migraciones sin downgrade: {sin_downgrade}"
