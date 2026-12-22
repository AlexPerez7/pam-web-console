"""Contexto por request (ContextVar). Hoy: el request-id para correlacionar
las lineas de log con las filas del audit_log."""

from __future__ import annotations

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def current_request_id() -> str | None:
    return request_id_var.get()


# Credencial del service account que usó el request ("read" | "write"), sólo
# cuando el tenant tiene credenciales SEPARADAS (docs/specs/service-accounts-
# lectura-escritura.md, requisito 6). `audit.record` la agrega al `detail`.
credential_var: ContextVar[str | None] = ContextVar("credential", default=None)


def note_credential(access: str) -> None:
    """Registra la credencial usada; "write" prevalece sobre "read"."""
    if access == "write" or credential_var.get() is None:
        credential_var.set(access)


def current_credential() -> str | None:
    return credential_var.get()
