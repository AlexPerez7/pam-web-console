"""
Export del audit log a segmentos cifrados, para guardarlos FUERA del alcance
de quien administra la base (docs/specs/audit-worm-export.md, R4 de
docs/security.md).

Cada corrida exporta las filas con id mayor al último segmento ya exportado y
escribe dos archivos en el directorio de salida:

- `audit_<desde>-<hasta>.jsonl.age`: las filas (una por línea, JSON canónico)
  cifradas con `age` para un destinatario cuya clave privada NO está en los
  servidores.
- `audit_<desde>-<hasta>.manifest.json`: rango, cantidad, hash de enlace con
  el segmento anterior, hash final y SHA-256 del archivo cifrado.

El estado ("hasta dónde se exportó") es el propio directorio: el último
manifiesto manda. No hay tabla nueva, y si alguien borra segmentos locales el
siguiente export no inventa un hueco: el servidor remoto los conserva.

Los segmentos se copian al otro servidor con `infra/export-audit.sh`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import _canonical, _payload
from app.models import AuditLog

MANIFEST_VERSION = 1
MAX_ROWS_PER_SEGMENT = 50_000
# `verify-audit` marca el id 447: fork histórico del 2026-09-14 (dos filas con
# el mismo prev_hash), documentado en el propio audit_log. Un enlace roto en
# cualquier otro id es una alerta; un hash que no coincide con su contenido lo
# es siempre.
KNOWN_FORK_IDS = frozenset({447})


class AuditExportError(Exception):
    pass


@dataclass
class ExportResult:
    from_id: int
    to_id: int
    count: int
    segment: Path
    manifest: Path
    warnings: list[str] = field(default_factory=list)


def _row_dict(r: AuditLog) -> dict[str, Any]:
    return {
        "id": r.id,
        "ts": r.ts.isoformat(),
        "operator": r.operator,
        "role": r.role,
        "tenant_id": r.tenant_id,
        "action": r.action,
        "target": r.target,
        "detail": r.detail,
        "dry_run": r.dry_run,
        "result": r.result,
        "request_id": r.request_id,
        "source_ip": r.source_ip,
        "prev_hash": r.prev_hash,
        "hash": r.hash,
    }


def _recomputed_hash(row: dict[str, Any]) -> str:
    """Hash esperado de la fila con SU prev_hash (como `verify_chain`)."""
    fields_ = {
        k: row[k]
        for k in (
            "operator",
            "role",
            "tenant_id",
            "action",
            "target",
            "detail",
            "dry_run",
            "result",
            "request_id",
            "source_ip",
        )
    }
    ts = row["ts"]
    fields_["ts"] = ts if isinstance(ts, datetime) else datetime.fromisoformat(ts)
    return hashlib.sha256(_canonical(_payload(fields_, row["prev_hash"])).encode()).hexdigest()


def check_rows(rows: list[dict[str, Any]], *, prev_hash: str | None) -> list[str]:
    """Valida el enlace y el hash de cada fila. Devuelve las advertencias
    toleradas (forks conocidos); levanta `AuditExportError` ante cualquier
    problema nuevo."""
    warnings: list[str] = []
    for row in rows:
        if _recomputed_hash(row) != row["hash"]:
            raise AuditExportError(
                f"audit_log id {row['id']}: el hash no coincide con su contenido"
            )
        if row["prev_hash"] != prev_hash:
            if row["id"] in KNOWN_FORK_IDS:
                warnings.append(f"id {row['id']}: fork histórico conocido")
            else:
                raise AuditExportError(
                    f"audit_log id {row['id']}: no enlaza con la fila anterior (cadena rota)"
                )
        prev_hash = row["hash"]
    return warnings


def _name(from_id: int, to_id: int) -> str:
    return f"audit_{from_id:010d}-{to_id:010d}"


def last_manifest(out_dir: Path) -> dict[str, Any] | None:
    """El manifiesto del último segmento exportado, o None si no hay."""
    files = sorted(out_dir.glob("audit_*.manifest.json"))
    if not files:
        return None
    data: dict[str, Any] = json.loads(files[-1].read_text(encoding="utf-8"))
    return data


def _age_encrypt(plain: bytes, recipient: str) -> bytes:
    try:
        out = subprocess.run(  # noqa: S603 — comando estático, destinatario de config
            ["age", "-r", recipient],  # noqa: S607
            input=plain,
            capture_output=True,
            check=True,
            timeout=120,
        )
    except FileNotFoundError:
        raise AuditExportError("el binario 'age' no está instalado en la imagen") from None
    except subprocess.CalledProcessError as e:
        raise AuditExportError(f"no se pudo cifrar el segmento: {e.stderr.decode()[:200]}") from e
    return out.stdout


def _age_decrypt(cipher: bytes, identity: Path) -> bytes:
    try:
        out = subprocess.run(  # noqa: S603
            ["age", "--decrypt", "-i", str(identity)],  # noqa: S607
            input=cipher,
            capture_output=True,
            check=True,
            timeout=120,
        )
    except FileNotFoundError:
        raise AuditExportError("falta el binario 'age'") from None
    except subprocess.CalledProcessError as e:
        raise AuditExportError(f"no se pudo descifrar: {e.stderr.decode()[:200]}") from e
    return out.stdout


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.chmod(0o600)
    tmp.replace(path)


async def export_new_rows(
    session: AsyncSession, out_dir: Path, recipient: str
) -> ExportResult | None:
    """Exporta un segmento con las filas nuevas. None si no hay nada nuevo."""
    if not recipient:
        raise AuditExportError("falta PAM_AUDIT_EXPORT_AGE_RECIPIENT (clave pública age)")
    out_dir.mkdir(parents=True, exist_ok=True)

    prev = last_manifest(out_dir)
    after_id = int(prev["to_id"]) if prev else 0
    prev_hash: str | None = prev["last_hash"] if prev else None

    rows_orm = (
        (
            await session.execute(
                select(AuditLog)
                .where(AuditLog.id > after_id)
                .order_by(AuditLog.id)
                .limit(MAX_ROWS_PER_SEGMENT)
            )
        )
        .scalars()
        .all()
    )
    if not rows_orm:
        return None
    rows = [_row_dict(r) for r in rows_orm]

    if prev is None and rows[0]["prev_hash"] is not None and rows[0]["id"] != 1:
        # primer export de una base que ya tiene historia: se parte del
        # enlace de la primera fila, sin exigir una fila anterior
        prev_hash = rows[0]["prev_hash"]
    warnings = check_rows(rows, prev_hash=prev_hash)

    from_id, to_id = rows[0]["id"], rows[-1]["id"]
    plain = ("\n".join(_canonical(r) for r in rows) + "\n").encode()
    cipher = await asyncio.to_thread(_age_encrypt, plain, recipient)

    name = _name(from_id, to_id)
    segment = out_dir / f"{name}.jsonl.age"
    manifest_path = out_dir / f"{name}.manifest.json"
    manifest = {
        "version": MANIFEST_VERSION,
        "from_id": from_id,
        "to_id": to_id,
        "count": len(rows),
        "first_prev_hash": rows[0]["prev_hash"],
        "last_hash": rows[-1]["hash"],
        "sha256": hashlib.sha256(cipher).hexdigest(),
        "exported_at": datetime.now(UTC).isoformat(),
        "known_forks": list(warnings),
    }
    _write_atomic(segment, cipher)
    # el manifiesto va al final: un segmento sin manifiesto no cuenta como exportado
    _write_atomic(manifest_path, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
    return ExportResult(from_id, to_id, len(rows), segment, manifest_path, warnings)


async def verify_against_export(
    session: AsyncSession, export_dir: Path, identity: Path
) -> list[str]:
    """Compara los segmentos exportados con la base. Devuelve los problemas
    encontrados (vacío = todo coincide). Detecta a quien reescribió el
    historial en la base y recalculó los hashes: el export ya no coincide."""
    problems: list[str] = []
    manifests = sorted(export_dir.glob("audit_*.manifest.json"))
    if not manifests:
        return [f"no hay manifiestos en {export_dir}"]

    prev_last: str | None = None
    prev_to = 0
    for i, mpath in enumerate(manifests):
        m = json.loads(mpath.read_text(encoding="utf-8"))
        seg = mpath.with_name(mpath.name.replace(".manifest.json", ".jsonl.age"))
        if not seg.exists():
            problems.append(f"{mpath.name}: falta el segmento {seg.name}")
            continue
        cipher = seg.read_bytes()
        if hashlib.sha256(cipher).hexdigest() != m["sha256"]:
            problems.append(f"{seg.name}: el SHA-256 no coincide con el manifiesto")
            continue
        if i > 0 and (
            m["from_id"] <= prev_to
            or (m["first_prev_hash"] != prev_last and m["from_id"] not in KNOWN_FORK_IDS)
        ):
            problems.append(f"{seg.name}: no enlaza con el segmento anterior")
        plain = await asyncio.to_thread(_age_decrypt, cipher, identity)
        exported = [json.loads(line) for line in plain.decode().splitlines() if line]
        if len(exported) != m["count"]:
            problems.append(
                f"{seg.name}: tiene {len(exported)} filas y el manifiesto dice {m['count']}"
            )

        ids = [r["id"] for r in exported]
        db_rows = {
            r.id: _canonical(_row_dict(r))
            for r in (await session.execute(select(AuditLog).where(AuditLog.id.in_(ids)))).scalars()
        }
        for r in exported:
            current = db_rows.get(r["id"])
            if current is None:
                problems.append(f"audit_log id {r['id']}: está en el export y falta en la base")
            elif current != _canonical(r):
                problems.append(f"audit_log id {r['id']}: la base difiere de lo exportado")
        prev_last, prev_to = m["last_hash"], m["to_id"]
    return problems
