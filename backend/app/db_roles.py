"""Rol de Postgres de la app, sin ownership (R4 de docs/security.md).

Corre en el servicio `migrate` de compose, con el usuario DUEÑO (`pam`),
justo después de `alembic upgrade head`. Deja a `pam_app` (el que usan `api`,
`worker` y `secrets-admin`) con DML sobre las tablas pero sin poder tocar el
trigger anti UPDATE/DELETE de `audit_log`: sólo el dueño puede deshabilitarlo
(`ALTER TABLE ... DISABLE TRIGGER`) y `pam_app` no es dueño de nada.

Es idempotente y se corre en cada deploy: crea el rol si falta, fija su
password (rotarla = cambiar `PAM_APP_DB_PASSWORD` en .env y redesplegar) y
reaplica los permisos, incluida la excepción de `audit_log` (que quedó
cubierta por el GRANT sobre todas las tablas).

    python -m app.db_roles
"""

from __future__ import annotations

import asyncio
import os
import re
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings

APP_ROLE = "pam_app"

# Va en la URL de conexión y en un literal SQL (DDL no admite parámetros):
# sólo caracteres seguros para ambos, como el hex de `openssl rand -hex 32`.
_PASSWORD_RE = re.compile(r"^[A-Za-z0-9._~-]{16,}$")


def build_statements(password: str) -> list[str]:
    """SQL que deja a `APP_ROLE` con los permisos mínimos. Orden importa."""
    if not _PASSWORD_RE.fullmatch(password):
        raise ValueError(
            "PAM_APP_DB_PASSWORD debe tener 16+ caracteres [A-Za-z0-9._~-] (use openssl rand -hex 32)"
        )
    return [
        f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
            END IF;
        END $$
        """,
        f"ALTER ROLE {APP_ROLE} PASSWORD '{password}'",
        f"""
        DO $$ BEGIN
            EXECUTE format('GRANT CONNECT ON DATABASE %I TO {APP_ROLE}', current_database());
        END $$
        """,
        f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}",
        # tablas y secuencias que cree una migración futura (corre como el dueño)
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}",
        # audit_log: sólo leer y agregar (el trigger ya bloquea UPDATE/DELETE
        # por fila; esto cierra también TRUNCATE y que el rol lo intente)
        f"REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON audit_log FROM {APP_ROLE}",
        # la versión de esquema es del dueño: la app no la necesita
        f"REVOKE ALL ON alembic_version FROM {APP_ROLE}",
    ]


async def ensure_app_role() -> None:
    password = os.environ.get("PAM_APP_DB_PASSWORD", "")
    statements = build_statements(password)
    engine = create_async_engine(get_settings().db_url)
    try:
        async with engine.begin() as conn:
            for stmt in statements:
                await conn.execute(text(stmt))
    finally:
        await engine.dispose()
    print(f"[db_roles] rol {APP_ROLE} listo (DML sin ownership; audit_log sólo SELECT/INSERT)")


if __name__ == "__main__":
    try:
        asyncio.run(ensure_app_role())
    except ValueError as exc:
        print(f"[db_roles] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
