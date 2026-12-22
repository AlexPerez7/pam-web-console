#!/usr/bin/env python3
"""
CLI de administración de PAM Web Console. Correr dentro del contenedor:

    docker compose exec api python manage.py <comando>

Comandos:
    seed-tenants                       Upsert del registro de tenants
    verify-audit                       Valida la cadena de hashes del audit log
    check-secrets                      Prueba que el secret store se descifre
    set-tenant-secret <tenant> [--write] [--no-verify]
                                       Cambia el client_secret de UN tenant en
                                       el secret store (pide el valor sin
                                       mostrarlo), tras comprobar que Identity
                                       lo acepta. Necesita el secret store
                                       escribible: correr con
                                       `docker compose run --rm secrets-admin
                                       set-tenant-secret <tenant>`. api y
                                       worker lo toman solos, sin reiniciar.
                                       Ver docs/runbooks/rotate-service-account.md.
                                       Con --write opera sobre la credencial de
                                       ESCRITURA (bloque `write` del secreto; sin
                                       bloque, la da de alta y pide el client_id).
                                       Ver docs/specs/service-accounts-lectura-escritura.md.
    check-tenant-permissions <tenant> [--write]
                                       Qué permisos tiene el service user del
                                       tenant (por safe y roles de Identity).
                                       Sólo lectura; queda en el audit log.
    probe-license-data <tenant>        Sondeo de lo que la API entrega sobre
                                       licencias y último login (spec
                                       license-capacity-login-activity). Sólo
                                       lectura, usuarios enmascarados; queda en
                                       el audit log.
    check-tenant-login <tenant> [--write]
                                       Un solo login contra Identity con las
                                       credenciales guardadas del tenant
                                       (solo lectura, no imprime el secreto).
                                       Sirve para saber si la credencial
                                       vigente de PAM Web Console todavía funciona.
    audit-tenant-credential <tenant> <validar|validar-alta|ok|rechazado|alta|alta-rechazado> [...]
                                       Lo usa `infra/cambiar-credencial-tenant.py`
                                       (corre en el host y edita secrets.age sin
                                       pasar por PAM Web Console) para dejar el cambio en el
                                       audit log: `validar` sólo comprueba al
                                       operador; `validar-alta` además exige que
                                       el tenant ya esté registrado; `ok`/
                                       `rechazado` <anterior> <nuevo> registran
                                       el cambio de una credencial existente y
                                       `alta`/`alta-rechazado` <nuevo> la carga
                                       de la de un tenant nuevo. No recibe ni
                                       imprime secretos.
    audit-itr-copy <ok|error> <tenant> <periodo> <archivo> <bytes> <sha256> <destino> [error]
    notify-itr-copy-failure <mensaje>  Los usa `infra/copiar-itr.py` (copia de
                                       los ITR al Windows): el primero deja
                                       cada envío en el audit log y el segundo
                                       avisa a Teams que la copia falló. Ver
                                       docs/specs/itr-copia-windows.md.
    set-license-helper "<huella>"      Carga la clave SSH del helper de licencias
                                       del Vault (clave privada pegada en la
                                       terminal, huella del host por argumento). Ver
                                       docs/runbooks/helper-licencia-vault.md.
    create-operator <username> [rol]   Crea un operador (rol default: viewer)
                                       roles: viewer operator approver
                                              tenant_admin platform_admin super_admin
    reset-operator <username>          Nueva contraseña + limpia el TOTP
                                       (el operador re-enrola en el próximo login)
    set-active <username> <on|off>     Habilita / deshabilita un operador
    set-role <username> <rol>          Cambia el rol de un operador (único modo de
                                       asignar el primer super_admin)
    list-operators                     Lista los operadores
    demo-setup [username]              Sólo con PAM_DEMO_MODE=true: carga los
                                       tenants ficticios del seed y crea el
                                       primer operador (platform_admin,
                                       default "demo") si todavía no hay
                                       ninguno. Ver README, "Probar la demo".

    sync-accounts-now                  Corre a mano el job de sync nocturno
                                       de account_snapshots (todos los
                                       tenants) sin esperar al cron real del
                                       worker — mismo código que corre en
                                       app/jobs/inventory.py. Ver
                                       docs/specs/jobs-programados.md.

    check-alerts-now                   Corre a mano el motor de reglas de
                                       alerta (componente/tenant caído,
                                       aprobación pendiente) sin esperar al
                                       cron real del worker — mismo código
                                       que app/jobs/alerts.py. Muestra
                                       también las alertas abiertas y los
                                       avisos pendientes de entrega. Ver
                                       docs/specs/done/alert-rules.md.

    run-itr-now <tenant>               Genera a mano el ITR (con Sesiones) de UN
                                       tenant y manda el aviso a Teams, igual que
                                       el job mensual. Queda guardado como manual.
                                       Para probar el aviso sin correr todos los
                                       tenants. Ver docs/specs/done/itr-programado.md.

    test-alert [tipo]                  Manda a Teams/email avisos de EJEMPLO
                                       (marcados [PRUEBA], datos inventados)
                                       para ver el formato sin esperar una
                                       caída real. tipo: component | partial
                                       | worse | approval | auditexport |
                                       cert | vendor | resolved | all (default
                                       all). No
                                       toca la DB ni ningún tenant.

    export-audit [--out <dir>]         Exporta las filas nuevas del audit_log a un
                                       segmento cifrado con age (clave pública
                                       PAM_AUDIT_EXPORT_AGE_RECIPIENT) + manifiesto.
                                       Lo corre infra/export-audit.sh cada noche.
                                       Ver docs/specs/audit-worm-export.md.
    verify-audit --contra-export <dir> --identity <archivo>
                                       Compara los segmentos exportados con la base
                                       (descifra con la clave privada age, que se
                                       trae a mano desde Bitwarden).
    export-audit-since <id>            Vuelca a stdout (JSON Lines) las filas
                                       de audit_log con id > <id>. Correr en
                                       el standby para el fail-back.
    import-standby-audit <archivo>     Re-registra en ESTA primaria las filas
                                       exportadas con export-audit-since
                                       (nunca copia hash/prev_hash: cada fila
                                       se re-encadena de verdad al final de
                                       la cadena local). Correr en la primaria
                                       tras el fail-back.

Los comandos que cambian algo (operadores, secretos, tenants, fail-back)
quedan en el audit log a nombre del operador de PAM Web Console que los corre: lo
piden al empezar, o se pasa con `--operador <usuario>` (o la variable
PAM_OPERATOR) cuando no hay terminal interactiva (`exec -T`). Tiene que
ser un platform_admin activo.
"""

from __future__ import annotations

import asyncio
import getpass
import json
import os
import sys
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import or_, select

from app.config import get_settings
from app.core import notify, security
from app.core.audit import record as record_audit
from app.core.audit import verify_chain
from app.core.audit_export import AuditExportError, export_new_rows, verify_against_export
from app.core.rbac import role_meets
from app.core.secrets import (
    SecretStoreError,
    clean_secret_input,
    get_secret,
    set_secret_entry,
    update_secret_field,
)
from app.core.secrets import available as secrets_available
from app.core.seed import seed_tenants
from app.core.tenants import credential_for
from app.cyberark.auth import ISPSSAuth
from app.cyberark.errors import AuthError, CyberArkError
from app.db import SessionLocal, engine
from app.jobs.alerts import check_alert_rules, sample_messages
from app.jobs.inventory import sync_all_tenants_accounts
from app.models import AlertState, AuditLog, Operator, OperatorRole, Tenant

Actor = tuple[str, str]  # (username, rol) de quien corre el comando
_OPERATOR_FLAG: str | None = None  # `--operador <usuario>`, sacado de sys.argv en main()


def _pop_operator_flag() -> str | None:
    """Saca `--operador <usuario>` de sys.argv para que el parseo de cada
    comando no lo vea."""
    if "--operador" not in sys.argv:
        return None
    i = sys.argv.index("--operador")
    if i + 1 >= len(sys.argv):
        print("uso: --operador <usuario de PAM Web Console>")
        sys.exit(2)
    name = sys.argv[i + 1]
    del sys.argv[i : i + 2]
    return name


async def _lookup_operator(name: str | None) -> tuple[bool, Operator | None]:
    """(hay algún operador, el operador `name`). Cierra el pool al terminar:
    corre en su propio `asyncio.run`, y las conexiones de asyncpg no se
    pueden reusar desde el loop del comando que viene después."""
    try:
        async with SessionLocal() as session:
            anyone = (await session.execute(select(Operator.id).limit(1))).first() is not None
            op = None
            if name:
                op = (
                    await session.execute(select(Operator).where(Operator.username == name))
                ).scalar_one_or_none()
            return anyone, op
    finally:
        await engine.dispose()


def _cli_operator(*, bootstrap_ok: bool = False) -> Actor:
    """Operador de PAM Web Console que corre un comando que cambia algo, para
    atribuírselo en el audit log (CLAUDE.md, principio 2) en vez de a
    "system". Tiene que ser un platform_admin activo. Con `bootstrap_ok`,
    si todavía no hay ningún operador (primer arranque, `create-operator`)
    se registra como "primer-arranque".

    Es lo que declara quien tiene acceso SSH al server, no una
    autenticación: alcanza para saber quién hizo qué en un equipo chico."""
    if bootstrap_ok and not asyncio.run(_lookup_operator(None))[0]:
        return ("primer-arranque", "platform_admin")
    name = _OPERATOR_FLAG or os.environ.get("PAM_OPERATOR", "").strip()
    if not name:
        if not sys.stdin.isatty():
            print(
                "falta el operador: este comando queda en el audit log a su nombre. "
                "Agregue --operador <su usuario de PAM Web Console> (o córralo con -it)."
            )
            sys.exit(2)
        name = input("Su usuario de PAM Web Console (queda en el audit log): ").strip()
    _, op = asyncio.run(_lookup_operator(name))
    if op is None or not op.is_active:
        print(f"'{name}' no es un operador activo de PAM Web Console")
        sys.exit(1)
    if not role_meets(op.role, OperatorRole.platform_admin):
        print(f"'{name}' no es platform_admin ni super_admin: no puede correr este comando")
        sys.exit(1)
    return (op.username, op.role.value)


async def _audit_denied(actor: Actor, target: str, why: str) -> None:
    try:
        async with SessionLocal() as session:
            await record_audit(
                session,
                operator=actor[0],
                role=actor[1],
                action="operator.super_admin_guard",
                result="error",
                target=target,
                detail={"why": why, "via": "manage.py"},
            )
            await session.commit()
    finally:
        await engine.dispose()


async def _verify_actor(name: str, password: str, code: str) -> str | None:
    """None si la contraseña y el TOTP de `name` son correctos; si no, el motivo."""
    try:
        async with SessionLocal() as session:
            op = (
                await session.execute(select(Operator).where(Operator.username == name))
            ).scalar_one_or_none()
            if op is None or not security.verify_password(password, op.password_hash):
                return "contraseña incorrecta"
            if not op.totp_enrolled or not op.totp_secret:
                return "el actor no tiene TOTP enrolado"
            step = security.verify_totp_step(op.totp_secret, code, op.totp_last_step)
            if step is None:
                return "código TOTP inválido"
            op.totp_last_step = step  # un mismo código no se acepta dos veces
            await session.commit()
            return None
    finally:
        await engine.dispose()


def _guard_super_cli(actor: Actor, target: str, new_role: OperatorRole | None = None) -> None:
    """Una cuenta `super_admin` (o asignar ese rol) solo la toca otro
    `super_admin`, y reconfirmando su contraseña + TOTP: el `--operador` es
    declarativo y cualquiera con shell podría escribir ese nombre. No frena a
    quien escriba directo en la DB (eso lo cubre el aislamiento del SO)."""
    if actor[0] == "primer-arranque":
        return
    _, tgt = asyncio.run(_lookup_operator(target))
    if not (tgt is not None and tgt.role is OperatorRole.super_admin) and (
        new_role is not OperatorRole.super_admin
    ):
        return
    if actor[1] != OperatorRole.super_admin.value:
        asyncio.run(_audit_denied(actor, target, "el actor no es super_admin"))
        print("solo un super_admin puede gestionar cuentas super_admin o asignar ese rol")
        sys.exit(1)
    if not sys.stdin.isatty():
        print("este comando pide su contraseña y TOTP: córralo con -it")
        sys.exit(2)
    print(f"Confirme su identidad ({actor[0]}) para tocar una cuenta super_admin.")
    password = getpass.getpass("contraseña de PAM Web Console: ")
    code = input("código TOTP: ").strip()
    why = asyncio.run(_verify_actor(actor[0], password, code))
    if why is not None:
        asyncio.run(_audit_denied(actor, target, why))
        print(f"no se pudo confirmar la identidad: {why}")
        sys.exit(1)


async def _seed_tenants(actor: Actor) -> None:
    async with SessionLocal() as session:
        touched = await seed_tenants(session)
        if touched:
            await record_audit(
                session,
                operator=actor[0],
                role=actor[1],
                action="tenant.seed",
                result="ok",
                detail={"tenants": touched, "via": "manage.py seed-tenants"},
            )
            await session.commit()
    print("tenants:", ", ".join(touched) if touched else "(sin cambios)")


async def _set_license_helper(host_key: str, actor: Actor) -> None:
    """Carga la entrada `license_helper` (clave SSH del helper de licencias del
    Vault). La clave privada se pega en la terminal (es multilínea; stdin tiene
    que quedar libre para la confirmación de identidad) y la huella del host
    va por argumento. Se valida antes de guardar."""
    import asyncssh

    print("Pegue la clave privada completa (hasta la línea END ... PRIVATE KEY):")
    lines: list[str] = []
    try:
        while True:
            line = input().rstrip("\r")
            lines.append(line)
            if line.startswith("-----END") or len(lines) > 100:
                break
    except EOFError:
        pass
    private_key = "\n".join(lines).strip()
    try:
        asyncssh.import_private_key(private_key)
        asyncssh.import_known_hosts(f"helper {host_key}")
    except (asyncssh.KeyImportError, ValueError) as e:
        print(f"clave u huella inválida: {e}")
        sys.exit(1)
    try:
        prev = set_secret_entry(
            "license_helper", {"private_key": private_key + "\n", "host_key": host_key.strip()}
        )
    except SecretStoreError as e:
        print(f"no se pudo actualizar el secret store: {e}")
        sys.exit(1)
    async with SessionLocal() as session:
        await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="secrets.entry.set",
            result="ok",
            target="license_helper",
            detail={
                "fields": ["private_key", "host_key"],
                "via": "manage.py set-license-helper",
            },
        )
        await session.commit()
    print("license_helper: entrada guardada (campos: private_key, host_key).")
    print(f"Copia previa (cifrada): {prev.name} — bórrela cuando confirme que todo anda.")


async def _verify_audit() -> None:
    async with SessionLocal() as session:
        v = await verify_chain(session)
    if v.intact:
        print(f"audit log: cadena íntegra ({v.checked} registros, id {v.first_id}-{v.last_id})")
    else:
        print(f"audit log: CADENA ROTA a partir del id {v.first_broken_id}")
        sys.exit(1)


async def _export_audit(out_dir: str | None) -> None:
    from pathlib import Path

    from app.config import get_settings

    s = get_settings()
    target = Path(out_dir or s.audit_export_dir)
    try:
        async with SessionLocal() as session:
            res = await export_new_rows(session, target, s.audit_export_age_recipient)
            if res is None:
                print("audit export: nada nuevo que exportar")
                return
            await record_audit(
                session,
                operator="system",
                role="system",
                action="audit.worm.segment",
                result="ok",
                detail={
                    "from_id": res.from_id,
                    "to_id": res.to_id,
                    "count": res.count,
                    "segment": res.segment.name,
                },
            )
            await session.commit()
    except AuditExportError as e:
        print(f"audit export: FALLÓ: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"audit export: {res.count} filas (id {res.from_id}-{res.to_id}) -> {res.segment.name}")
    for w in res.warnings:
        print(f"  aviso: {w}")


async def _verify_audit_against_export(export_dir: str, identity: str) -> None:
    from pathlib import Path

    try:
        async with SessionLocal() as session:
            problems = await verify_against_export(session, Path(export_dir), Path(identity))
    except AuditExportError as e:
        print(f"audit export: FALLÓ: {e}", file=sys.stderr)
        sys.exit(1)
    if problems:
        print(f"audit export: {len(problems)} DIFERENCIAS con la base")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    print("audit export: los segmentos coinciden con la base")


def _check_secrets() -> None:
    if secrets_available():
        print("secret store: OK (descifra)")
    else:
        print("secret store: NO disponible (falta el archivo o la clave age)")
        sys.exit(1)


async def _try_login(identity_url: str, client_id: str, client_secret: str) -> str | None:
    """Un solo login contra Identity con la credencial candidata. Devuelve el
    motivo del rechazo, o None si la acepta. Sin caché de tokens."""
    auth = ISPSSAuth(identity_url, client_id, client_secret)
    try:
        async with httpx.AsyncClient() as client:
            await auth.login(client)
    except AuthError as e:
        return str(e)
    except httpx.HTTPError as e:
        return f"no se pudo contactar a Identity: {e}"
    return None


async def _set_tenant_secret(
    tenant_id: str, actor: Actor, *, verify: bool, access: str = "read"
) -> None:
    async with SessionLocal() as session:
        tenant = (
            await session.execute(select(Tenant).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
        if tenant is None:
            print(f"no existe el tenant '{tenant_id}'")
            sys.exit(1)
        try:
            current = get_secret(tenant.secret_ref)
        except SecretStoreError as e:
            print(f"secret store: {e}")
            sys.exit(1)

        # Credencial de ESCRITURA (docs/specs/service-accounts-lectura-escritura.md):
        # vive en el bloque `write` del secreto. Sin bloque es un alta y hay que
        # pedir también el client_id; con bloque se rota sólo el secreto.
        write_client_id = ""
        if access == "write":
            block = current.get("write") or {}
            write_client_id = str(block.get("client_id", ""))
            if not write_client_id:
                write_client_id = input(
                    f"client_id de la cuenta de ESCRITURA de {tenant_id} (alta): "
                ).strip()
                if not write_client_id:
                    print("falta el client_id")
                    sys.exit(1)
            label = f"client_secret de ESCRITURA de {tenant_id} ({write_client_id}): "
        else:
            label = f"client_secret nuevo de {tenant_id}: "

        try:
            value = clean_secret_input(getpass.getpass(label))
        except ValueError as e:
            print(f"valor inválido: {e}")
            sys.exit(1)

        verified = False
        if verify:
            if not tenant.identity_tenant_url:
                print("el tenant no tiene identity_tenant_url: se omite la verificación")
            else:
                print("verificando contra Identity (un solo intento)...")
                error = await _try_login(
                    tenant.identity_tenant_url,
                    write_client_id if access == "write" else current.get("client_id", ""),
                    value,
                )
                if error:
                    print(f"Identity rechazó la credencial: {error}")
                    print("No se guardó nada. Revise el valor y que el usuario no esté bloqueado.")
                    sys.exit(1)
                verified = True

        try:
            if access == "write":
                entry = dict(current)
                entry["write"] = {"client_id": write_client_id, "client_secret": value}
                prev = set_secret_entry(tenant.secret_ref, entry)
            else:
                prev = update_secret_field(tenant.secret_ref, "client_secret", value)
        except SecretStoreError as e:
            print(f"no se pudo actualizar el secret store: {e}")
            sys.exit(1)

        await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="secrets.tenant_secret.update",
            result="ok",
            tenant_id=tenant.id,
            detail={
                "field": "write.client_secret" if access == "write" else "client_secret",
                "credential": access,
                "verified": verified,
                "via": "manage.py set-tenant-secret",
            },
        )
        await session.commit()

    print(
        f"{tenant_id}: client_secret de {access} actualizado "
        f"(largo {len(value)}, verificado: {verified})."
    )
    print(f"Copia previa (cifrada): {prev.name} — bórrela cuando confirme que todo anda.")
    print("api y worker toman el valor nuevo solos en la próxima consulta (sin reiniciar).")


async def _require_tenant_registered(tenant_id: str) -> None:
    """Sale con 1 si el tenant no está en la base. El alta de una credencial
    (`cambiar-credencial-tenant.py --alta`) lo exige ANTES de tocar el
    secret store: sin el registro, el login de prueba no tiene a quién probar."""
    try:
        async with SessionLocal() as session:
            tenant = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one_or_none()
    finally:
        await engine.dispose()
    if tenant is None:
        print(
            f"el tenant '{tenant_id}' no está registrado: agréguelo a backend/seed/tenants.json, "
            "haga el deploy y corra `manage.py seed-tenants` antes de cargar su credencial"
        )
        sys.exit(1)


async def _audit_tenant_credential(
    tenant_id: str, resultado: str, previo: str, nuevo: str, actor: Actor, access: str = "read"
) -> None:
    """Registra en el audit log un cambio o un alta de credencial hecho por
    `infra/cambiar-credencial-tenant.py`. Sólo guarda los usuarios (client_id),
    nunca la contraseña. `resultado` `alta`/`alta-rechazado` es la carga de la
    credencial de un tenant nuevo (acción `...create`, sin usuario anterior);
    `ok`/`rechazado`, el cambio de una existente (`...update`)."""
    alta = resultado.startswith("alta")
    ok = resultado in {"ok", "alta"}
    try:
        async with SessionLocal() as session:
            tenant = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one_or_none()
            if tenant is None:
                print(f"no existe el tenant '{tenant_id}'")
                sys.exit(1)
            await record_audit(
                session,
                operator=actor[0],
                role=actor[1],
                action="secrets.tenant_credential.create"
                if alta
                else "secrets.tenant_credential.update",
                result="ok" if ok else "error",
                tenant_id=tenant.id,
                detail={
                    **({} if alta else {"client_id_anterior": previo}),
                    "client_id_nuevo": nuevo,
                    "login_verificado": ok,
                    "credential": access,
                    "via": "infra/cambiar-credencial-tenant.py"
                    + (" --alta" if alta else "")
                    + (" --write" if access == "write" else ""),
                },
            )
            await session.commit()
    finally:
        await engine.dispose()
    print(f"audit log: credencial de {tenant_id} registrada ({resultado})")


async def _audit_itr_copy(
    result: str,
    tenant_id: str,
    period: str,
    name: str,
    size: int,
    sha256: str,
    destination: str,
    error: str,
) -> None:
    """Registra un envío de `infra/copiar-itr.py`. Lo corre una tarea
    programada, sin operador detrás: queda a nombre de `system`."""
    try:
        async with SessionLocal() as session:
            await record_audit(
                session,
                operator="system",
                role="system",
                action="report.itr.copy_remote",
                result=result,
                tenant_id=tenant_id,
                target=name,
                detail={
                    "period": period,
                    "size_bytes": size,
                    "sha256": sha256,
                    "destination": destination,
                    **({"error": error} if error else {}),
                },
            )
            await session.commit()
    finally:
        await engine.dispose()


async def _notify_itr_copy_failure(message: str) -> bool:
    return await notify.send(
        notify.Notification(
            title="[PAM Web Console] Falló la copia de los ITR al Windows",
            severity="warning",
            facts=[("Detalle", message), ("Reintento", "en la próxima corrida de la tarea")],
            footer="Generado automáticamente por PAM Web Console, ver journalctl -u pam-itr-copy.",
        )
    )


async def _check_tenant_login(tenant_id: str, access: str = "read") -> None:
    """Un solo login contra Identity con las credenciales que PAM Web Console tiene
    guardadas para el tenant (`access`: la de lectura o la de escritura). Solo
    lectura: no escribe nada ni imprime el secreto."""
    async with SessionLocal() as session:
        tenant = (
            await session.execute(select(Tenant).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
    if tenant is None:
        print(f"no existe el tenant '{tenant_id}'")
        sys.exit(1)
    if not tenant.identity_tenant_url:
        print(f"{tenant_id}: no tiene identity_tenant_url")
        sys.exit(1)
    try:
        creds = credential_for(get_secret(tenant.secret_ref), access)  # type: ignore[arg-type]
    except SecretStoreError as e:
        print(f"secret store: {e}")
        sys.exit(1)
    print(
        f"{tenant_id} ({access}): {tenant.identity_tenant_url} como {creds.get('client_id', '?')}"
    )
    error = await _try_login(
        tenant.identity_tenant_url, creds.get("client_id", ""), creds.get("client_secret", "")
    )
    if error:
        print(f"RECHAZADO: {error}")
        sys.exit(1)
    print("LOGIN OK")


# Lo que una cuenta de LECTURA no debe tener: escribir, leer contraseñas o
# saltarse la confirmación. Son nombres de permisos de safe de CyberArk.
_WRITE_OR_SECRET_PERMISSIONS = frozenset(
    {
        "addAccounts",
        "updateAccountContent",
        "updateAccountProperties",
        "initiateCPMAccountManagementOperations",
        "specifyNextAccountContent",
        "renameAccounts",
        "deleteAccounts",
        "unlockAccounts",
        "manageSafe",
        "manageSafeMembers",
        "backupSafe",
        "createFolders",
        "deleteFolders",
        "moveAccountsAndFolders",
        "retrieveAccounts",
        "useAccounts",
        "accessWithoutConfirmation",
    }
)
_ADMIN_ROLES = frozenset({"system administrator", "privilege cloud administrators"})


def _excess_read_permissions(
    granted: dict[str, int], roles: list[str]
) -> tuple[list[str], list[str]]:
    """(permisos de safe, roles de Identity) que una cuenta de lectura no debería
    tener. `granted` es el resultado de `_summarize_service_user_permissions`."""
    perms = sorted(k for k in granted if k in _WRITE_OR_SECRET_PERMISSIONS)
    admin_roles = sorted(r for r in roles if r.lower() in _ADMIN_ROLES)
    return perms, admin_roles


def _summarize_service_user_permissions(
    safes_members: list[list[dict[str, Any]]], names: set[str]
) -> tuple[int, dict[str, int]]:
    """De los miembros de cada safe, cuenta en cuántas es miembro el service
    user (`names`, en minúsculas) y cuántas safes le dan cada permiso. Sólo
    nombres de permisos y números: no devuelve nada sensible."""
    member_of = 0
    granted: dict[str, int] = {}
    for members in safes_members:
        mine = [m for m in members if str(m.get("memberName") or "").lower() in names]
        if not mine:
            continue
        member_of += 1
        perms: dict[str, bool] = {}
        for m in mine:  # miembro directo y por grupo: vale la unión
            for key, val in (m.get("permissions") or {}).items():
                perms[key] = perms.get(key, False) or bool(val)
        for key, val in perms.items():
            if val:
                granted[key] = granted.get(key, 0) + 1
    return member_of, granted


async def _check_tenant_permissions(tenant_id: str, actor: Actor, access: str = "read") -> None:
    """Qué puede hacer el service user de un tenant, SIN escribir nada en el
    cliente: lee los miembros de cada safe (ahí viven sus permisos exactos) y
    los roles de Identity del usuario. Imprime sólo nombres de permisos y de
    roles. Deja una fila en el audit log (`tenant.permissions.check`).

    `access` elige la credencial a revisar. Con la de LECTURA agrega "Permisos
    de más" (escritura, lectura de contraseñas, roles de administración) y sale
    con 3 si hay alguno (docs/specs/service-accounts-lectura-escritura.md)."""
    from fastapi import HTTPException

    from app.core.tenants import tenant_client

    result = "error"
    excess: tuple[list[str], list[str]] = ([], [])
    detail: dict[str, Any] = {"via": "manage.py check-tenant-permissions", "credential": access}
    try:
        async with SessionLocal() as session:
            try:
                async with tenant_client(tenant_id, session, access=access) as (tenant, client):  # type: ignore[arg-type]
                    cred = credential_for(get_secret(tenant.secret_ref), access)  # type: ignore[arg-type]
                    client_id = str(cred.get("client_id", ""))
                    names = {client_id.lower(), client_id.split("@")[0].lower()} - {""}
                    print(f"{tenant_id}: service user {client_id} (credencial de {access})")

                    roles: list[str] = []
                    roles_error = ""
                    try:
                        user = await client.identity_find_user(client_id)
                        if user is None:
                            roles_error = "no se encontró el usuario en Identity"
                        else:
                            roles = await client.identity_user_roles(str(user["ID"]))
                    except CyberArkError as e:
                        roles_error = str(e)
                    print("roles de Identity:", ", ".join(sorted(roles)) or "(ninguno)")
                    if roles_error:
                        print("  aviso:", roles_error)

                    # En Privilege Cloud el acceso suele darse por ROL de Identity: el
                    # safe lista al rol como miembro, no al usuario.
                    names |= {r.lower() for r in roles}

                    safes = await client.list_safes()
                    sem = asyncio.Semaphore(5)
                    failed = 0

                    async def _members(row: dict[str, Any]) -> list[dict[str, Any]]:
                        nonlocal failed
                        sid = str(row.get("safeUrlId") or row.get("safeName") or "")
                        async with sem:
                            try:
                                return [
                                    m for m in await client.safe_members(sid) if isinstance(m, dict)
                                ]
                            except CyberArkError:
                                failed += 1
                                return []

                    rows = [r for r in safes if isinstance(r, dict)]
                    per_safe = await asyncio.gather(*(_members(r) for r in rows))
                    member_of, granted = _summarize_service_user_permissions(list(per_safe), names)
                    print(f"safes en el tenant: {len(rows)} (sin poder leer miembros: {failed})")
                    print(f"safes donde es miembro (directo o por rol de Identity): {member_of}")
                    for key in sorted(granted):
                        print(f"  {key:45} {granted[key]}/{member_of}")

                    if access == "read":
                        excess = _excess_read_permissions(granted, roles)
                        if excess[0] or excess[1]:
                            print("\nPermisos de más para una cuenta de LECTURA:")
                            for key in excess[0]:
                                print(f"  permiso  {key}")
                            for role in excess[1]:
                                print(f"  rol      {role}")
                        else:
                            print("\nPermisos de más: ninguno (la cuenta es de sólo lectura).")
                        detail["permisos_de_mas"] = {"permisos": excess[0], "roles": excess[1]}

                    detail.update(
                        {
                            "client_id": client_id,
                            "safes_total": len(rows),
                            "safes_sin_lectura": failed,
                            "safes_miembro": member_of,
                            "permisos": granted,
                            "roles_identity": sorted(roles),
                            **({"roles_error": roles_error} if roles_error else {}),
                        }
                    )
                    result = "ok"
            except HTTPException as e:
                print(f"{tenant_id}: {e.detail}")
                detail["error"] = str(e.detail)
            except CyberArkError as e:
                print(f"{tenant_id}: CyberArk respondió con error: {e}")
                detail["error"] = str(e)
            await record_audit(
                session,
                operator=actor[0],
                role=actor[1],
                action="tenant.permissions.check",
                result=result,
                tenant_id=tenant_id,
                detail=detail,
            )
            await session.commit()
    finally:
        await engine.dispose()
    if result != "ok":
        sys.exit(1)
    if excess[0] or excess[1]:
        sys.exit(3)


_PROBE_MAX_CHARS = 3000
_PROBE_SENSITIVE_KEYS = {"username", "displayname", "email", "loginname", "id", "userid"}


def _probe_mask(obj: Any) -> Any:
    """Copia de `obj` apta para pegarla en una spec: los valores de claves que
    identifican personas (usuario, nombre, correo, ids) quedan como `***`."""
    if isinstance(obj, dict):
        return {
            k: ("***" if str(k).lower() in _PROBE_SENSITIVE_KEYS else _probe_mask(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_probe_mask(v) for v in obj]
    return obj


def _probe_print(title: str, obj: Any) -> None:
    text = json.dumps(_probe_mask(obj), indent=2, ensure_ascii=False, default=str)
    if len(text) > _PROBE_MAX_CHARS:
        text = text[:_PROBE_MAX_CHARS] + "\n... (recortado)"
    print(f"\n=== {title} ===")
    print(text)


async def _probe_license_data(tenant_id: str, actor: Actor) -> None:
    """Sondeo de docs/specs/license-capacity-login-activity.md: qué entrega la
    API REST de un tenant sobre licencias y último login, para decidir cómo
    reemplazar el script `Get-UserTypesAndUsersLoginActivity.ps1` de CyberArk.
    Sólo lectura. Imprime estructura y números; los usuarios van enmascarados.
    Deja una fila en el audit log (`tenant.license-probe`)."""
    from fastapi import HTTPException

    from app.core.tenants import tenant_client

    result = "error"
    detail: dict[str, Any] = {"via": "manage.py probe-license-data"}
    try:
        async with SessionLocal() as session:
            try:
                async with tenant_client(tenant_id, session) as (_tenant, client):
                    # 1. licencias (Identity)
                    try:
                        _probe_print("GET /API/licenses/pcloud/", await client.get_license_report())
                    except CyberArkError as e:
                        print(f"\n=== GET /API/licenses/pcloud/ === error: {e}")

                    # 2. usuarios del Vault: tipos y último login
                    users = [u for u in await client.list_users() if isinstance(u, dict)]
                    by_type: dict[str, int] = {}
                    for u in users:
                        key = str(u.get("userType") or "(sin userType)")
                        by_type[key] = by_type.get(key, 0) + 1
                    with_login = sum(1 for u in users if u.get("lastSuccessfulLoginDate"))
                    print(f"\n=== GET /API/Users?ExtendedDetails=true: {len(users)} usuarios ===")
                    print("por userType:", json.dumps(by_type, ensure_ascii=False))
                    print(f"con lastSuccessfulLoginDate en el listado: {with_login}/{len(users)}")
                    if users:
                        print("claves del 1er usuario (listado):", sorted(users[0]))
                        sample = next((u for u in users if u.get("id") is not None), None)
                        if sample is not None:
                            one = await client.get_user(str(sample["id"]))
                            print("claves del detalle /API/Users/{id}:", sorted(one))
                            print(
                                "lastSuccessfulLoginDate en el detalle:",
                                repr(one.get("lastSuccessfulLoginDate")),
                            )
                    detail.update(
                        {
                            "usuarios": len(users),
                            "por_tipo": by_type,
                            "login_en_listado": with_login,
                        }
                    )

                    # 3. otros endpoints que podrían traer capacidad/expiración
                    for path in (
                        "/API/Server",
                        "/API/licenses",
                        "/API/ComponentsMonitoringSummary",
                    ):
                        try:
                            _probe_print(f"GET {path}", await client.get(path))
                        except CyberArkError as e:
                            print(f"\n=== GET {path} === error: {e}")
                    result = "ok"
            except HTTPException as e:
                print(f"{tenant_id}: {e.detail}")
                detail["error"] = str(e.detail)
            except CyberArkError as e:
                print(f"{tenant_id}: CyberArk respondió con error: {e}")
                detail["error"] = str(e)
            await record_audit(
                session,
                operator=actor[0],
                role=actor[1],
                action="tenant.license-probe",
                result=result,
                tenant_id=tenant_id,
                detail=detail,
            )
            await session.commit()
    finally:
        await engine.dispose()
    if result != "ok":
        sys.exit(1)


async def _create_operator(username: str, role: str, password: str, actor: Actor) -> None:
    try:
        role_enum = OperatorRole(role)
    except ValueError:
        print(f"rol inválido: {role} (usar: {', '.join(r.value for r in OperatorRole)})")
        sys.exit(1)
    async with SessionLocal() as session:
        exists = (
            await session.execute(select(Operator).where(Operator.username == username))
        ).scalar_one_or_none()
        if exists is not None:
            print(f"ya existe un operador '{username}'")
            sys.exit(1)
        session.add(
            Operator(
                username=username,
                password_hash=security.hash_password(password),
                role=role_enum,
                is_active=True,
                totp_enrolled=False,
            )
        )
        await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="operator.create",
            result="ok",
            target=username,
            detail={"role": role, "via": "manage.py create-operator"},
        )
        await session.commit()
    print(f"creado: {username} (rol {role})")
    print("Primer login: POST /auth/login con username+password (sin totp_code)")
    print("-> devuelve el otpauth:// URI para cargar en el authenticator.")
    print("Después: POST /auth/login con username+password+totp_code -> sesión.")


async def _reset_operator(username: str, password: str, actor: Actor) -> None:
    async with SessionLocal() as session:
        op = (
            await session.execute(select(Operator).where(Operator.username == username))
        ).scalar_one_or_none()
        if op is None:
            print(f"no existe: {username}")
            sys.exit(1)
        op.password_hash = security.hash_password(password)
        op.totp_secret = None
        op.totp_enrolled = False
        op.totp_last_step = None
        op.token_version += 1  # corta cualquier sesión activa (docs/specs/done/login-hardening.md)
        await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="operator.reset_password",
            result="ok",
            target=username,
            detail={"totp_reset": True, "via": "manage.py reset-operator"},
        )
        await session.commit()
    print(f"{username}: contraseña nueva + TOTP limpio. Re-enrola en el próximo login.")


async def _set_active(username: str, active: bool, actor: Actor) -> None:
    async with SessionLocal() as session:
        op = (
            await session.execute(select(Operator).where(Operator.username == username))
        ).scalar_one_or_none()
        if op is None:
            print(f"no existe: {username}")
            sys.exit(1)
        op.is_active = active
        await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="operator.update",
            result="ok",
            target=username,
            detail={"is_active": active, "via": "manage.py set-active"},
        )
        await session.commit()
    print(f"{username}: {'activo' if active else 'DESHABILITADO'}")


async def _set_role(username: str, role: OperatorRole, actor: Actor) -> None:
    async with SessionLocal() as session:
        op = (
            await session.execute(select(Operator).where(Operator.username == username))
        ).scalar_one_or_none()
        if op is None:
            print(f"no existe: {username}")
            sys.exit(1)
        previous = op.role
        op.role = role
        await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="operator.update",
            result="ok",
            target=username,
            detail={
                "role": {"from": previous.value, "to": role.value},
                "via": "manage.py set-role",
            },
        )
        await session.commit()
    print(f"{username}: {previous.value} -> {role.value}")


async def _list_operators() -> None:
    async with SessionLocal() as session:
        rows = (await session.execute(select(Operator).order_by(Operator.username))).scalars().all()
    for r in rows:
        flags = "activo" if r.is_active else "DESHABILITADO"
        totp = "totp:sí" if r.totp_enrolled else "totp:pendiente"
        print(f"  {r.username:20} {r.role.value:15} {flags:14} {totp}")
    if not rows:
        print("  (ninguno) — crear el primero con: create-operator <user> platform_admin")


async def _sync_accounts_now() -> None:
    result = await sync_all_tenants_accounts({})
    print(f"sync nocturno corrido a mano: {result['tenants']} tenants procesados")
    print("ver el detalle por tenant en 'verify-audit'/la página Audit (action=account.sync)")


async def _run_itr_now(tenant_id: str) -> None:
    from app.jobs.itr_monthly import run_itr_now

    async with SessionLocal() as session:
        if await session.get(Tenant, tenant_id) is None:
            print(f"tenant no encontrado: {tenant_id}")
            sys.exit(1)
    print(f"generando el ITR de {tenant_id} (con Sesiones, puede tardar varios minutos)...")
    result = await run_itr_now({}, tenant_id=tenant_id)
    print(f"listo: {result}")


async def _check_alerts_now() -> None:
    result = await check_alert_rules({})
    print(f"chequeo de alertas corrido a mano: {result}")
    async with SessionLocal() as session:
        rows = (
            (
                await session.execute(
                    select(AlertState)
                    .where(
                        or_(
                            AlertState.resolved_at.is_(None), AlertState.pending_notify.is_not(None)
                        )
                    )
                    .order_by(AlertState.opened_at)
                )
            )
            .scalars()
            .all()
        )
    if not rows:
        print("sin alertas abiertas ni avisos pendientes de entrega")
    for row in rows:
        if row.resolved_at is None and row.confirmed_at is None:
            state = f"candidata ({row.consecutive_hits} corrida/s, aún sin avisar)"
        elif row.resolved_at is None:
            state = "abierta"
        else:
            state = "resuelta"
        pending = f" | aviso sin entregar: {row.pending_notify}" if row.pending_notify else ""
        print(f"  [{row.rule}] {state}: {row.summary}{pending}")
    print(
        "ver el detalle en la página Audit "
        "(action=alert.rule.opened/.renotified/.resolved/.notify_failed)"
    )


# Tipos de aviso de ejemplo que acepta `test-alert` (claves de `sample_messages`;
# un test comprueba que no se desfasen).
TEST_ALERT_KINDS = (
    "component",
    "partial",
    "worse",
    "approval",
    "auditexport",
    "cert",
    "vendor",
    "resolved",
)


async def _test_alert(kind: str) -> None:
    messages = sample_messages(kind)
    failed = 0
    for message in messages:
        if not await notify.send(message):
            failed += 1
    print(f"{len(messages) - failed}/{len(messages)} aviso(s) de prueba entregados")
    if failed:
        print("alguno falló: revise PAM_ALERTS_TEAMS_WEBHOOK_URL y los logs del worker/api")


async def _export_audit_since(min_id: int) -> None:
    async with SessionLocal() as session:
        rows = (
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.id > min_id).order_by(AuditLog.id)
                )
            )
            .scalars()
            .all()
        )
    for r in rows:
        print(
            json.dumps(
                {
                    "original_id": r.id,
                    "original_hash": r.hash,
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
                },
                default=str,
            )
        )
    print(f"exportadas {len(rows)} filas (id > {min_id})", file=sys.stderr)


async def _import_standby_audit(path: str, actor: Actor) -> None:
    with open(path, encoding="utf-8") as f:
        lines = [line for line in (raw.strip() for raw in f) if line]
    if not lines:
        print("archivo vacío, nada para importar")
        return

    async with SessionLocal() as session:
        first = await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="failback.import.start",
            result="ok",
            detail={"source": "pam-standby", "rows": len(lines)},
        )
        await session.commit()
        print(f"marcador de inicio: audit_log id={first.id}")

        imported = 0
        for line in lines:
            row = json.loads(line)
            await record_audit(
                session,
                operator=row["operator"],
                role=row["role"],
                action=row["action"],
                result=row["result"],
                tenant_id=row.get("tenant_id"),
                target=row.get("target"),
                dry_run=row.get("dry_run", False),
                request_id=row.get("request_id"),
                source_ip=row.get("source_ip"),
                ts=datetime.fromisoformat(row["ts"]),
                detail={
                    **(row.get("detail") or {}),
                    "_failback_import": {
                        "from_host": "pam-standby",
                        "original_id": row["original_id"],
                        "original_hash": row["original_hash"],
                    },
                },
            )
            imported += 1
        await session.commit()

        last = await record_audit(
            session,
            operator=actor[0],
            role=actor[1],
            action="failback.import.end",
            result="ok",
            detail={"source": "pam-standby", "rows_imported": imported},
        )
        await session.commit()
        print(f"marcador de fin: audit_log id={last.id}")

    print(f"importadas {imported} filas de {path}")
    print("correr 'verify-audit' para confirmar que la cadena sigue íntegra")


def main() -> None:
    global _OPERATOR_FLAG
    _OPERATOR_FLAG = _pop_operator_flag()
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "seed-tenants":
        asyncio.run(_seed_tenants(_cli_operator()))
    elif cmd == "verify-audit":
        if "--contra-export" in sys.argv:
            argv = sys.argv
            try:
                export_dir = argv[argv.index("--contra-export") + 1]
                identity = argv[argv.index("--identity") + 1]
            except (ValueError, IndexError):
                print("uso: verify-audit --contra-export <dir> --identity <archivo>")
                sys.exit(2)
            asyncio.run(_verify_audit_against_export(export_dir, identity))
        else:
            asyncio.run(_verify_audit())
    elif cmd == "export-audit":
        out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
        asyncio.run(_export_audit(out))
    elif cmd == "check-secrets":
        _check_secrets()
    elif cmd == "set-tenant-secret":
        args = [a for a in sys.argv[2:] if not a.startswith("--")]
        flags = {a for a in sys.argv[2:] if a.startswith("--")}
        if len(args) != 1 or not flags <= {"--no-verify", "--write"}:
            print("uso: set-tenant-secret <tenant> [--write] [--no-verify]")
            sys.exit(2)
        actor = _cli_operator()
        asyncio.run(
            _set_tenant_secret(
                args[0],
                actor,
                verify="--no-verify" not in flags,
                access="write" if "--write" in flags else "read",
            )
        )
    elif cmd == "audit-tenant-credential":
        cred_access = "read"
        if "--write" in sys.argv:  # cambio de la credencial de ESCRITURA
            sys.argv.remove("--write")
            cred_access = "write"
        n = len(sys.argv)
        kinds = {"validar", "validar-alta", "ok", "rechazado", "alta", "alta-rechazado"}
        if n < 4 or sys.argv[3] not in kinds:
            print(
                "uso: audit-tenant-credential <tenant> "
                "<validar|validar-alta|ok|rechazado|alta|alta-rechazado> [...]"
            )
            sys.exit(2)
        kind = sys.argv[3]
        if kind in {"ok", "rechazado"} and n != 6:
            print("uso: audit-tenant-credential <tenant> <ok|rechazado> <anterior> <nuevo>")
            sys.exit(2)
        if kind in {"alta", "alta-rechazado"} and n != 5:
            print("uso: audit-tenant-credential <tenant> <alta|alta-rechazado> <usuario_nuevo>")
            sys.exit(2)
        actor = _cli_operator()
        if kind == "validar-alta":
            asyncio.run(_require_tenant_registered(sys.argv[2]))
        elif kind in {"ok", "rechazado"}:
            asyncio.run(
                _audit_tenant_credential(
                    sys.argv[2], kind, sys.argv[4], sys.argv[5], actor, cred_access
                )
            )
        elif kind in {"alta", "alta-rechazado"}:
            asyncio.run(_audit_tenant_credential(sys.argv[2], kind, "", sys.argv[4], actor))
    elif cmd == "audit-itr-copy":
        args = sys.argv[2:]
        if len(args) not in {7, 8} or args[0] not in {"ok", "error"} or not args[4].isdigit():
            print(
                "uso: audit-itr-copy <ok|error> <tenant> <periodo> <archivo> <bytes> "
                "<sha256> <destino> [error]"
            )
            sys.exit(2)
        error = args[7] if len(args) == 8 else ""
        asyncio.run(
            _audit_itr_copy(
                args[0], args[1], args[2], args[3], int(args[4]), args[5], args[6], error
            )
        )
    elif cmd == "notify-itr-copy-failure":
        if len(sys.argv) != 3:
            print("uso: notify-itr-copy-failure <mensaje>")
            sys.exit(2)
        if not asyncio.run(_notify_itr_copy_failure(sys.argv[2])):
            sys.exit(1)
    elif cmd == "set-license-helper":
        if len(sys.argv) != 3:
            print(
                'uso: set-license-helper "ssh-ed25519 AAAA..."  (la clave privada se pega después)'
            )
            sys.exit(2)
        asyncio.run(_set_license_helper(sys.argv[2], _cli_operator()))
    elif cmd == "check-tenant-login":
        args = [a for a in sys.argv[2:] if not a.startswith("--")]
        flags = {a for a in sys.argv[2:] if a.startswith("--")}
        if len(args) != 1 or not flags <= {"--write"}:
            print("uso: check-tenant-login <tenant> [--write]")
            sys.exit(2)
        asyncio.run(_check_tenant_login(args[0], "write" if "--write" in flags else "read"))
    elif cmd == "check-tenant-permissions":
        args = [a for a in sys.argv[2:] if not a.startswith("--")]
        flags = {a for a in sys.argv[2:] if a.startswith("--")}
        if len(args) != 1 or not flags <= {"--write"}:
            print("uso: check-tenant-permissions <tenant> [--write]")
            sys.exit(2)
        asyncio.run(
            _check_tenant_permissions(
                args[0], _cli_operator(), "write" if "--write" in flags else "read"
            )
        )
    elif cmd == "probe-license-data":
        if len(sys.argv) != 3:
            print("uso: probe-license-data <tenant>")
            sys.exit(2)
        asyncio.run(_probe_license_data(sys.argv[2], _cli_operator()))
    elif cmd == "create-operator":
        if len(sys.argv) < 3:
            print("uso: create-operator <username> [rol]")
            sys.exit(2)
        username = sys.argv[2]
        role = sys.argv[3] if len(sys.argv) > 3 else "viewer"
        actor = _cli_operator(bootstrap_ok=True)
        if role in {r.value for r in OperatorRole}:  # uno inválido lo informa _create_operator
            _guard_super_cli(actor, username, OperatorRole(role))
        pw1 = getpass.getpass("contraseña: ")
        pw2 = getpass.getpass("repetir: ")
        if pw1 != pw2:
            print("no coinciden")
            sys.exit(1)
        if len(pw1) < 12:
            print("mínimo 12 caracteres")
            sys.exit(1)
        asyncio.run(_create_operator(username, role, pw1, actor))
    elif cmd == "reset-operator":
        if len(sys.argv) < 3:
            print("uso: reset-operator <username>")
            sys.exit(2)
        actor = _cli_operator()
        _guard_super_cli(actor, sys.argv[2])
        pw1 = getpass.getpass("contraseña nueva: ")
        pw2 = getpass.getpass("repetir: ")
        if pw1 != pw2:
            print("no coinciden")
            sys.exit(1)
        if len(pw1) < 12:
            print("mínimo 12 caracteres")
            sys.exit(1)
        asyncio.run(_reset_operator(sys.argv[2], pw1, actor))
    elif cmd == "set-active":
        if len(sys.argv) < 4 or sys.argv[3] not in ("on", "off"):
            print("uso: set-active <username> <on|off>")
            sys.exit(2)
        actor = _cli_operator()
        _guard_super_cli(actor, sys.argv[2])
        asyncio.run(_set_active(sys.argv[2], sys.argv[3] == "on", actor))
    elif cmd == "set-role":
        valid = [r.value for r in OperatorRole]
        if len(sys.argv) < 4 or sys.argv[3] not in valid:
            print(f"uso: set-role <username> <{'|'.join(valid)}>")
            sys.exit(2)
        actor = _cli_operator()
        _guard_super_cli(actor, sys.argv[2], OperatorRole(sys.argv[3]))
        asyncio.run(_set_role(sys.argv[2], OperatorRole(sys.argv[3]), actor))
    elif cmd == "list-operators":
        asyncio.run(_list_operators())
    elif cmd == "demo-setup":
        if not get_settings().demo_mode:
            print("demo-setup sólo corre con PAM_DEMO_MODE=true (tenants ficticios)")
            sys.exit(1)
        username = sys.argv[2] if len(sys.argv) > 2 else "demo"
        actor: Actor = ("demo-setup", "platform_admin")
        asyncio.run(_seed_tenants(actor))
        if asyncio.run(_lookup_operator(None))[0]:
            print("ya hay operadores: no se crea ninguno (use create-operator)")
            return
        pw1 = getpass.getpass(f"contraseña para '{username}' (mínimo 12): ")
        if len(pw1) < 12 or pw1 != getpass.getpass("repetir: "):
            print("no coinciden o tienen menos de 12 caracteres")
            sys.exit(1)
        asyncio.run(_create_operator(username, "platform_admin", pw1, actor))
    elif cmd == "sync-accounts-now":
        asyncio.run(_sync_accounts_now())
    elif cmd == "check-alerts-now":
        asyncio.run(_check_alerts_now())
    elif cmd == "run-itr-now":
        if len(sys.argv) < 3:
            print("uso: run-itr-now <tenant>")
            sys.exit(2)
        asyncio.run(_run_itr_now(sys.argv[2]))
    elif cmd == "test-alert":
        kind = sys.argv[2] if len(sys.argv) > 2 else "all"
        if kind != "all" and kind not in TEST_ALERT_KINDS:
            print(f"uso: test-alert [all|{'|'.join(TEST_ALERT_KINDS)}]")
            sys.exit(2)
        asyncio.run(_test_alert(kind))
    elif cmd == "export-audit-since":
        if len(sys.argv) < 3 or not sys.argv[2].isdigit():
            print("uso: export-audit-since <id>")
            sys.exit(2)
        asyncio.run(_export_audit_since(int(sys.argv[2])))
    elif cmd == "import-standby-audit":
        if len(sys.argv) < 3:
            print("uso: import-standby-audit <archivo>")
            sys.exit(2)
        asyncio.run(_import_standby_audit(sys.argv[2], _cli_operator()))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
