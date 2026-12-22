"""Tests del export del audit log (app.core.audit_export).

`age` se reemplaza por una función identidad: aquí se prueba la lógica de
rangos, enlace entre segmentos y detección de diferencias, no el binario.
Se mantienen referencias fuertes a las filas (ver nota de test_audit.py).
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import update

from app.core import audit
from app.core import audit_export as ax
from app.models import AuditLog


@pytest.fixture(autouse=True)
def _sin_age(monkeypatch):
    monkeypatch.setattr(ax, "_age_encrypt", lambda plain, recipient: plain)
    monkeypatch.setattr(ax, "_age_decrypt", lambda cipher, identity: cipher)


async def _rec(session, n, keep):
    for i in range(n):
        keep.append(
            await audit.record(
                session, operator="alex", role="viewer", action=f"x.{i}", result="ok"
            )
        )
    await session.commit()


async def test_exporta_filas_nuevas_y_encadena_segmentos(session, tmp_path):
    keep: list = []
    await _rec(session, 3, keep)
    r1 = await ax.export_new_rows(session, tmp_path, "age1x")
    assert r1 is not None and (r1.from_id, r1.to_id, r1.count) == (keep[0].id, keep[2].id, 3)

    # sin filas nuevas no exporta
    assert await ax.export_new_rows(session, tmp_path, "age1x") is None

    await _rec(session, 2, keep)
    r2 = await ax.export_new_rows(session, tmp_path, "age1x")
    assert r2 is not None and r2.count == 2 and r2.from_id == keep[3].id
    m2 = json.loads(r2.manifest.read_text())
    assert m2["first_prev_hash"] == keep[2].hash  # enlaza con el segmento anterior

    problems = await ax.verify_against_export(session, tmp_path, tmp_path / "id")
    assert problems == []


async def test_sin_destinatario_falla(session, tmp_path):
    keep: list = []
    await _rec(session, 1, keep)
    with pytest.raises(ax.AuditExportError):
        await ax.export_new_rows(session, tmp_path, "")


async def test_detecta_fila_alterada_en_la_base(session, tmp_path):
    keep: list = []
    await _rec(session, 3, keep)
    await ax.export_new_rows(session, tmp_path, "age1x")

    # alguien con acceso a la base cambia una fila Y recalcula su hash
    await session.execute(update(AuditLog).where(AuditLog.id == keep[1].id).values(operator="otro"))
    await session.commit()
    problems = await ax.verify_against_export(session, tmp_path, tmp_path / "id")
    assert any(f"id {keep[1].id}" in p and "difiere" in p for p in problems)


async def test_detecta_segmento_manipulado(session, tmp_path):
    keep: list = []
    await _rec(session, 2, keep)
    r = await ax.export_new_rows(session, tmp_path, "age1x")
    assert r is not None
    r.segment.write_bytes(r.segment.read_bytes() + b"x")
    problems = await ax.verify_against_export(session, tmp_path, tmp_path / "id")
    assert any("SHA-256" in p for p in problems)


async def test_no_exporta_si_la_cadena_esta_rota(session, tmp_path):
    keep: list = []
    await _rec(session, 3, keep)
    await session.execute(
        update(AuditLog).where(AuditLog.id == keep[1].id).values(action="manipulada")
    )
    await session.commit()
    with pytest.raises(ax.AuditExportError):
        await ax.export_new_rows(session, tmp_path, "age1x")
    assert list(tmp_path.glob("audit_*")) == []


def test_fork_conocido_se_tolera_y_otro_no():
    base = {
        "ts": "2026-09-14T10:00:00+00:00",
        "operator": "a",
        "role": "r",
        "tenant_id": None,
        "action": "x",
        "target": None,
        "detail": {},
        "dry_run": False,
        "result": "ok",
        "request_id": None,
        "source_ip": None,
    }

    def fila(i, prev):
        row = {**base, "id": i, "prev_hash": prev}
        row["hash"] = ax._recomputed_hash(row)
        return row

    r446 = fila(446, "h0")
    r447 = fila(447, "h0")  # mismo prev_hash que la 446: el fork histórico
    assert ax.check_rows([r446, r447], prev_hash="h0")  # tolerado, con aviso
    r500 = fila(500, "h0")
    with pytest.raises(ax.AuditExportError):
        ax.check_rows([r446, r500], prev_hash="h0")
