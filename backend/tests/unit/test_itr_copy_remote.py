"""`infra/copiar-itr.py` (docs/specs/itr-copia-windows.md): corre en el host,
así que se carga desde su ruta. El `sftp` se reemplaza por un doble que opera
sobre una carpeta local."""

from __future__ import annotations

import importlib.util
import shlex
import shutil
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "infra" / "copiar-itr.py"
_spec = importlib.util.spec_from_file_location("copiar_itr", _SCRIPT)
copiar = importlib.util.module_from_spec(_spec)
sys.modules["copiar_itr"] = copiar
_spec.loader.exec_module(copiar)

NAME = "itr_report_acme_2026-11.html"


class FakeSftp:
    def __init__(self, root: Path, *, replace_on_rename: bool = True) -> None:
        self.root = root
        self.replace_on_rename = replace_on_rename
        self.down = False
        self.corrupt = False
        self.calls: list[list[str]] = []

    def __call__(self, batch: list[str]) -> tuple[int, str]:
        self.calls.append(batch)
        if self.down:
            return 255, "Connection timed out"
        for line in batch:
            ignore = line.startswith("-")
            cmd, *args = shlex.split(line.lstrip("-"))
            try:
                if cmd == "mkdir":
                    (self.root / args[0]).mkdir()
                elif cmd == "put":
                    shutil.copy(args[0], self.root / args[1])
                    if self.corrupt:
                        (self.root / args[1]).write_text("cortado")
                elif cmd == "get":
                    shutil.copy(self.root / args[0], args[1])
                elif cmd == "rm":
                    (self.root / args[0]).unlink()
                elif cmd == "rename":
                    target = self.root / args[1]
                    if target.exists() and not self.replace_on_rename:
                        raise OSError("Failure")
                    (self.root / args[0]).replace(target)
                else:
                    raise AssertionError(line)
            except OSError as e:
                if not ignore:
                    return 1, str(e)
        return 0, ""


@pytest.fixture
def env(tmp_path):
    export = tmp_path / "export"
    remote = tmp_path / "remote"
    export.mkdir()
    remote.mkdir()
    audits: list[tuple[str, str, str]] = []
    audit_ok = [True]

    def audit(result, report, digest, size, target, error):
        audits.append((result, report.path.name, target))
        return audit_ok[0]

    sftp = FakeSftp(remote)

    def run():
        return copiar.copy_pending(export, tmp_path / "enviados", "u@win", sftp, audit)

    return {
        "export": export,
        "remote": remote,
        "sftp": sftp,
        "audits": audits,
        "audit_ok": audit_ok,
        "run": run,
    }


def test_solo_programados_en_carpetas_por_anio_y_mes_del_periodo(env):
    for name in (
        NAME,
        "itr_report_mi_cliente_2027-01.html",
        "itr_report_acme_2026-11_manual.html",
        f"{NAME}.tmp",
        "itr_report_acme_2026-13.html",
        "notas.txt",
    ):
        (env["export"] / name).write_text(name)

    assert env["run"]() == (2, [])

    files = sorted(
        p.relative_to(env["remote"]).as_posix() for p in env["remote"].rglob("*") if p.is_file()
    )
    assert files == ["2026/11/" + NAME, "2027/01/itr_report_mi_cliente_2027-01.html"]
    assert env["audits"][0] == ("ok", NAME, f"u@win:2026/11/{NAME}")


@pytest.mark.parametrize("replace_on_rename", [True, False])
def test_no_reenvia_salvo_que_cambie_y_entonces_reemplaza(env, replace_on_rename):
    env["sftp"].replace_on_rename = replace_on_rename
    source = env["export"] / NAME
    source.write_text("uno")
    assert env["run"]() == (1, [])
    env["sftp"].calls.clear()
    assert env["run"]() == (0, [])
    assert env["sftp"].calls == []  # sin pendientes no se conecta

    source.write_text("dos")
    assert env["run"]() == (1, [])
    assert (env["remote"] / "2026/11" / NAME).read_text() == "dos"


def test_sin_conexion_corta_y_reintenta_despues(env):
    (env["export"] / NAME).write_text("a")
    (env["export"] / "itr_report_beta_2026-11.html").write_text("b")
    env["sftp"].down = True

    copied, failures = env["run"]()

    assert copied == 0
    assert len(failures) == 1
    assert env["audits"] == [("error", NAME, f"u@win:2026/11/{NAME}")]

    env["sftp"].down = False
    assert env["run"]() == (2, [])


def test_contenido_distinto_no_queda_publicado(env):
    (env["export"] / NAME).write_text("completo")
    env["sftp"].corrupt = True

    copied, failures = env["run"]()

    assert copied == 0
    assert "no coincide" in failures[0]
    assert not [p for p in env["remote"].rglob("*") if p.is_file()]


def test_sin_auditoria_no_se_da_por_enviado(env):
    (env["export"] / NAME).write_text("a")
    env["audit_ok"][0] = False
    copied, failures = env["run"]()
    assert (copied, len(failures)) == (0, 1)

    env["audit_ok"][0] = True
    assert env["run"]() == (1, [])


def test_toma_lo_generado_durante_la_corrida(tmp_path):
    export = tmp_path / "export"
    remote = tmp_path / "remote"
    export.mkdir()
    remote.mkdir()
    (export / NAME).write_text("a")
    late = export / "itr_report_beta_2026-11.html"

    def audit(*args):
        if not late.exists():
            late.write_text("b")  # aparece cuando la primera lectura ya pasó
        return True

    result = copiar.copy_until_done(export, tmp_path / "enviados", "u@w", FakeSftp(remote), audit)

    assert result == (2, [])


@pytest.mark.parametrize(
    ("role", "dotenv"),
    [("standby", "PAM_ITR_COPY_HOST=win\n"), ("active", "# PAM_ITR_COPY_HOST=win\n")],
)
def test_standby_o_desactivada_no_hace_nada(tmp_path, monkeypatch, role, dotenv):
    (tmp_path / "role").write_text(role + "\n")
    (tmp_path / ".env").write_text(dotenv)
    monkeypatch.setattr(copiar, "STATE_DIR", tmp_path)
    monkeypatch.setattr(copiar, "PAM_DIR", tmp_path)

    def forbidden(*args):
        raise AssertionError("no debía ejecutar nada")

    monkeypatch.setattr(copiar, "manage", forbidden)
    monkeypatch.setattr(copiar, "sftp_runner", forbidden)

    assert copiar.main() == 0


def test_configuracion_incompleta_falla_y_avisa(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        f"PAM_ITR_COPY_HOST=win\nPAM_ITR_COPY_USER=u\n"
        f"PAM_ITR_EXPORT_HOST_DIR={tmp_path.as_posix()}\n"
    )
    monkeypatch.setattr(copiar, "STATE_DIR", tmp_path)
    monkeypatch.setattr(copiar, "PAM_DIR", tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(copiar, "manage", lambda *a: calls.append(a) or True)

    assert copiar.main() == 1
    assert calls[0][0] == "notify-itr-copy-failure"
    assert "id_ed25519" in calls[0][1]
