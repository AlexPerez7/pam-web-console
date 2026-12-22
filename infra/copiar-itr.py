#!/usr/bin/env python3
"""Copia por SFTP al servidor Windows los ITR programados que el worker dejó
en la carpeta de exportación (docs/specs/itr-copia-windows.md). Corre en el
HOST del servidor activo; lo llaman pam-itr-copy.path (apenas cambia esa
carpeta) e pam-itr-copy.timer (una vez al día, para reintentar).

    cd /opt/pam-web-console && python3 infra/copiar-itr.py
    sudo systemctl start pam-itr-copy     # lo mismo, como la tarea

En el Windows quedan en <año>/<mes>/ según el período informado. No borra
nada allí. Ver docs/runbooks/copia-itr-windows.md.
"""

# Llama a sftp y docker del PATH; los nombres de archivo que llegan a esos
# comandos se validan antes con _SCHEDULED.
# ruff: noqa: S603, S607

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

PAM_DIR = Path(__file__).resolve().parent.parent
STATE_DIR = Path.home() / ".pam"
DEFAULT_EXPORT_DIR = "/opt/pam-web-console-itr-export"

# sólo informes programados: los manuales terminan en _manual.html y no calzan
_SCHEDULED = re.compile(
    r"^itr_report_(?P<tenant>[A-Za-z0-9_-]+)_(?P<year>\d{4})-(?P<month>0[1-9]|1[0-2])\.html$"
)
_SFTP_CONNECTION_FAILED = 255
_SFTP_TIMEOUT_S = 300
# El aviso de cambio llega al crearse el .tmp, y systemd ignora los cambios
# mientras el servicio corre: se espera a que el archivo tenga su nombre final.
_SETTLE_S = 10
_ERR_MAX = 300

# (comandos de sftp) -> (código de salida, mensaje de error)
Sftp = Callable[[list[str]], tuple[int, str]]
# (resultado, archivo, sha256, tamaño, destino, error) -> quedó auditado
Audit = Callable[[str, "Report", str, int, str, str], bool]


@dataclass(frozen=True)
class Report:
    path: Path
    tenant: str
    year: str
    month: str

    @property
    def period(self) -> str:
        return f"{self.year}-{self.month}"

    @property
    def remote_dir(self) -> str:
        return f"{self.year}/{self.month}"


def log(message: str) -> None:
    print(f"[copiar-itr] {message}", flush=True)


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    return values


def scheduled_reports(directory: Path) -> list[Report]:
    found = []
    for path in sorted(directory.iterdir()):
        match = _SCHEDULED.match(path.name)
        if match and path.is_file() and not path.is_symlink():
            found.append(Report(path, match["tenant"], match["year"], match["month"]))
    return found


def read_sent(path: Path) -> dict[str, str]:
    """`{nombre: sha256}` de lo ya enviado."""
    if not path.exists():
        return {}
    sent: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        if name:
            sent[name] = digest
    return sent


def write_sent(path: Path, sent: dict[str, str]) -> None:
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text("".join(f"{d}  {n}\n" for n, d in sorted(sent.items())), encoding="utf-8")
    os.replace(tmp, path)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def upload(report: Report, digest: str, sftp: Sftp, workdir: Path) -> tuple[int, str]:
    """Sube como `.tmp`, lo vuelve a bajar para comparar el contenido y recién
    entonces lo renombra. Devuelve (código de sftp, error); (0, "") = copiado."""
    final = f"{report.remote_dir}/{report.path.name}"
    tmp = f"{final}.tmp"
    check = workdir / "verificacion"
    check.unlink(missing_ok=True)
    code, error = sftp(
        [
            f"-mkdir {report.year}",
            f"-mkdir {report.remote_dir}",
            f'put "{report.path.as_posix()}" "{tmp}"',
            f'get "{tmp}" "{check.as_posix()}"',
        ]
    )
    if code:
        return code, error
    if not check.is_file() or sha256(check) != digest:
        sftp([f'-rm "{tmp}"'])
        return 1, "el archivo copiado no coincide con el original"
    code, error = sftp([f'rename "{tmp}" "{final}"'])
    if code and code != _SFTP_CONNECTION_FAILED:
        # el servidor no reemplaza un archivo existente al renombrar
        code, error = sftp([f'-rm "{final}"', f'rename "{tmp}" "{final}"'])
    return code, error


def copy_pending(
    export_dir: Path, sent_file: Path, destination: str, sftp: Sftp, audit: Audit
) -> tuple[int, list[str]]:
    """Devuelve (cuántos copió, fallas). Un archivo se da por enviado sólo si
    la copia y su auditoría resultaron bien."""
    sent = read_sent(sent_file)
    copied = 0
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as workdir:
        for report in scheduled_reports(export_dir):
            name = report.path.name
            digest = sha256(report.path)
            if sent.get(name) == digest:
                continue
            size = report.path.stat().st_size
            target = f"{destination}:{report.remote_dir}/{name}"
            code, error = upload(report, digest, sftp, Path(workdir))
            audited = audit("error" if code else "ok", report, digest, size, target, error)
            if code:
                failures.append(f"{name}: {error}")
                log(f"ERROR {name}: {error}")
                if code == _SFTP_CONNECTION_FAILED:
                    log("sin conexión con el destino: lo pendiente se reintenta en otra corrida")
                    break
            elif not audited:
                failures.append(f"{name}: copiado, pero no se pudo auditar (se repetirá)")
                log(f"ERROR {name}: copiado, pero no se pudo auditar")
            else:
                sent[name] = digest
                write_sent(sent_file, sent)
                copied += 1
                log(f"copiado {name} -> {target}")
    return copied, failures


def copy_until_done(
    export_dir: Path, sent_file: Path, destination: str, sftp: Sftp, audit: Audit
) -> tuple[int, list[str]]:
    """Repite mientras haya copiado algo, para tomar lo que se haya generado
    durante la corrida. Se detiene ante la primera falla."""
    total = 0
    while True:
        copied, failures = copy_pending(export_dir, sent_file, destination, sftp, audit)
        total += copied
        if failures or not copied:
            return total, failures


def sftp_runner(destination: str, key: Path, known_hosts: Path) -> Sftp:
    command = [
        "sftp",
        "-q",
        "-b",
        "-",
        "-i",
        str(key),
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={known_hosts}",
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        "ConnectTimeout=15",
        destination,
    ]

    def run(batch: list[str]) -> tuple[int, str]:
        try:
            r = subprocess.run(
                command,
                input="\n".join(batch) + "\n",
                capture_output=True,
                text=True,
                timeout=_SFTP_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            return _SFTP_CONNECTION_FAILED, f"sftp no respondió en {_SFTP_TIMEOUT_S} s"
        except OSError as e:
            return _SFTP_CONNECTION_FAILED, f"no se pudo ejecutar sftp: {e}"
        error = " | ".join(r.stderr.strip().splitlines()[-3:])[:_ERR_MAX]
        return r.returncode, error if r.returncode else ""

    return run


def manage(*args: str) -> bool:
    """Corre un comando de `manage.py` en el contenedor worker."""
    r = subprocess.run(
        ["docker", "compose", "exec", "-T", "worker", "python", "manage.py", *args],
        cwd=PAM_DIR,
    )
    return r.returncode == 0


def audit_copy(
    result: str, report: Report, digest: str, size: int, target: str, error: str
) -> bool:
    return manage(
        "audit-itr-copy",
        result,
        report.tenant,
        report.period,
        report.path.name,
        str(size),
        digest,
        target,
        error,
    )


def fail(message: str) -> int:
    log(f"ERROR: {message}")
    if not manage("notify-itr-copy-failure", message):
        log("AVISO: no se pudo enviar el aviso a Teams")
    return 1


def main() -> int:
    role_file = STATE_DIR / "role"
    if role_file.is_file() and role_file.read_text(encoding="utf-8").strip() == "standby":
        log("este servidor es STANDBY: no copia")
        return 0
    env = read_env(PAM_DIR / ".env")
    host = env.get("PAM_ITR_COPY_HOST", "")
    if not host:
        log("sin PAM_ITR_COPY_HOST en .env: copia desactivada")
        return 0
    user = env.get("PAM_ITR_COPY_USER", "")
    if not user:
        return fail("falta PAM_ITR_COPY_USER en .env")
    export_dir = Path(env.get("PAM_ITR_EXPORT_HOST_DIR") or DEFAULT_EXPORT_DIR)
    if not export_dir.is_dir():
        return fail(f"no existe la carpeta de exportación {export_dir}")
    copy_dir = STATE_DIR / "itr-copy"
    key, known_hosts = copy_dir / "id_ed25519", copy_dir / "known_hosts"
    missing = [str(p) for p in (key, known_hosts) if not p.is_file()]
    if missing:
        return fail(f"falta {', '.join(missing)} (docs/runbooks/copia-itr-windows.md)")

    destination = f"{user}@{host}"
    time.sleep(_SETTLE_S)
    try:
        copied, failures = copy_until_done(
            export_dir,
            copy_dir / "enviados",
            destination,
            sftp_runner(destination, key, known_hosts),
            audit_copy,
        )
    except OSError as e:
        return fail(f"{type(e).__name__}: {e}")
    if failures:
        extra = f" (y {len(failures) - 1} más)" if len(failures) > 1 else ""
        return fail(failures[0] + extra)
    log(f"OK: {copied} archivos copiados")
    return 0


if __name__ == "__main__":
    sys.exit(main())
