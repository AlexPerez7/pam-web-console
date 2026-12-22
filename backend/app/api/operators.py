"""
Gestión de operadores de PAM Web Console. Solo `platform_admin`. Todo auditado.

Una cuenta `super_admin` (o asignar ese rol) solo la gestiona otro
`super_admin`: un `platform_admin` no puede desactivarla, bajarle el rol ni
resetearle contraseña o TOTP.

`DELETE /operators/{id}` elimina un operador ya desactivado, con confirmación
escribiendo su usuario. El nombre queda reservado si ya actuó en el audit log
(el audit atribuye por nombre, no por id).

El alta y el reset de contraseña dejan `must_change_password=True`: el
operador debe cambiarla en el próximo login antes de poder operar (el admin
nunca conoce la contraseña definitiva). El TOTP no lo ve nadie: se enrola en
el primer login.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit, rbac, security
from app.core.dbutil import rowcount
from app.core.deps import current_operator, require_role
from app.core.validation import DbId
from app.db import get_session
from app.models import (
    ApprovalRequest,
    AuditLog,
    Operator,
    OperatorRole,
    RefreshToken,
    RoleAssignment,
    Tenant,
)

router = APIRouter(
    prefix="/operators",
    tags=["operators"],
    dependencies=[Depends(require_role(OperatorRole.platform_admin))],
)


class OperatorCreateIn(BaseModel):
    username: str
    password: str
    role: OperatorRole = OperatorRole.viewer
    display_name: str | None = None
    email: str | None = None


class OperatorPatchIn(BaseModel):
    username: str | None = None
    role: OperatorRole | None = None
    display_name: str | None = None
    email: str | None = None
    is_active: bool | None = None


class PasswordResetIn(BaseModel):
    new_password: str


def _dict(op: Operator) -> dict[str, Any]:
    return {
        "id": op.id,
        "username": op.username,
        "display_name": op.display_name,
        "email": op.email,
        "role": op.role.value,
        "is_active": op.is_active,
        "totp_enrolled": op.totp_enrolled,
        "must_change_password": op.must_change_password,
        "created_at": op.created_at.isoformat() if op.created_at else None,
    }


# Sólo ASCII visible: rechaza espacios de ancho cero y letras de otros
# alfabetos que se ven igual a una latina (pentest 2026-10-21).
_USERNAME_RE = re.compile(r"[A-Za-z0-9._@+-]{1,120}")


def _clean_username(raw: str) -> str:
    username = raw.strip()
    if not username:
        raise HTTPException(status_code=400, detail="usuario requerido")
    if not _USERNAME_RE.fullmatch(username):
        raise HTTPException(
            status_code=400,
            detail="usuario inválido: use sólo letras ASCII, números y . _ @ + -",
        )
    return username


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _guard_super(me: Operator, target_role: OperatorRole | None, new_role: OperatorRole | None):
    """403 si un no-super_admin toca una cuenta super_admin o asigna ese rol."""
    if me.role is OperatorRole.super_admin:
        return
    if OperatorRole.super_admin in (target_role, new_role):
        raise HTTPException(status_code=403, detail="solo un super_admin puede gestionar ese rol")


async def _get(session: AsyncSession, operator_id: int) -> Operator:
    op = await session.get(Operator, operator_id)
    if op is None:
        raise HTTPException(status_code=404, detail="operador no encontrado")
    return op


async def _guard_username_sin_historial(session: AsyncSession, username: str) -> None:
    """409 si el nombre ya actuó en el audit log. El audit atribuye por nombre
    (no por id): reutilizar el de un operador eliminado o renombrado le
    atribuiría a otra persona acciones que no hizo (principio 2)."""
    usado = (
        await session.execute(
            select(AuditLog.id).where(func.lower(AuditLog.operator) == username.lower()).limit(1)
        )
    ).first()
    if usado is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"el usuario '{username}' ya tiene historial en el audit log: "
                "elija otro nombre para no atribuirle a otra persona acciones que no hizo"
            ),
        )


@router.get("")
async def list_operators(session: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    rows = (await session.execute(select(Operator).order_by(Operator.username))).scalars().all()
    return [_dict(o) for o in rows]


@router.post("", status_code=201)
async def create_operator(
    body: OperatorCreateIn,
    request: Request,
    me: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _guard_super(me, None, body.role)
    username = _clean_username(body.username)
    policy = security.password_policy_error(body.password)
    if policy:
        raise HTTPException(status_code=400, detail=policy)
    exists = (
        await session.execute(
            select(Operator).where(func.lower(Operator.username) == username.lower())
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=409, detail=f"ya existe un operador '{username}'")
    await _guard_username_sin_historial(session, username)

    op = Operator(
        username=username,
        password_hash=security.hash_password(body.password),
        role=body.role,
        display_name=body.display_name,
        email=body.email,
        is_active=True,
        totp_enrolled=False,
        must_change_password=True,
    )
    session.add(op)
    await session.flush()
    await audit.record(
        session,
        operator=me.username,
        role=me.role.value,
        action="operator.create",
        result="ok",
        target=username,
        detail={"role": body.role.value},
        source_ip=_ip(request),
    )
    await session.commit()
    await session.refresh(op)
    return _dict(op)


@router.patch("/{operator_id}")
async def patch_operator(
    operator_id: DbId,
    body: OperatorPatchIn,
    request: Request,
    me: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    op = await _get(session, operator_id)
    _guard_super(me, op.role, body.role)

    if op.id == me.id and body.is_active is False:
        raise HTTPException(status_code=400, detail="no es posible desactivar la propia cuenta")
    if op.id == me.id and body.role is not None and body.role != op.role:
        raise HTTPException(
            status_code=400, detail="no es posible cambiar el rol de la propia cuenta"
        )

    changes: dict[str, Any] = {}
    if body.username is not None:
        new_username = _clean_username(body.username)
        if new_username != op.username:
            exists = (
                await session.execute(
                    select(Operator).where(
                        func.lower(Operator.username) == new_username.lower(), Operator.id != op.id
                    )
                )
            ).scalar_one_or_none()
            if exists is not None:
                raise HTTPException(
                    status_code=409, detail=f"ya existe un operador '{new_username}'"
                )
            if new_username.lower() != op.username.lower():
                await _guard_username_sin_historial(session, new_username)
            changes["username"] = {"from": op.username, "to": new_username}
            op.username = new_username
    if body.role is not None and body.role != op.role:
        changes["role"] = {"from": op.role.value, "to": body.role.value}
        op.role = body.role
    if body.display_name is not None:
        op.display_name = body.display_name
        changes["display_name"] = body.display_name
    if body.email is not None:
        op.email = body.email
        changes["email"] = body.email
    if body.is_active is not None and body.is_active != op.is_active:
        changes["is_active"] = body.is_active
        op.is_active = body.is_active

    if not changes:
        return _dict(op)

    await audit.record(
        session,
        operator=me.username,
        role=me.role.value,
        action="operator.update",
        result="ok",
        target=op.username,
        detail=changes,
        source_ip=_ip(request),
    )
    await session.commit()
    await session.refresh(op)
    return _dict(op)


@router.post("/{operator_id}/reset-password")
async def reset_password(
    operator_id: DbId,
    body: PasswordResetIn,
    request: Request,
    me: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    policy = security.password_policy_error(body.new_password)
    if policy:
        raise HTTPException(status_code=400, detail=policy)
    op = await _get(session, operator_id)
    _guard_super(me, op.role, None)
    op.password_hash = security.hash_password(body.new_password)
    op.must_change_password = True
    # corta las sesiones vigentes: no dependen sólo de `must_change_password`
    op.token_version += 1
    await audit.record(
        session,
        operator=me.username,
        role=me.role.value,
        action="operator.reset_password",
        result="ok",
        target=op.username,
        source_ip=_ip(request),
    )
    await session.commit()
    return {"status": "ok"}


@router.post("/{operator_id}/reset-totp")
async def reset_totp(
    operator_id: DbId,
    request: Request,
    me: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    op = await _get(session, operator_id)
    _guard_super(me, op.role, None)
    op.totp_secret = None
    op.totp_enrolled = False
    op.totp_last_step = None
    # un reset de TOTP suele ser por un dispositivo perdido: corta también
    # las sesiones activas del operador (docs/specs/done/session-hardening.md)
    op.token_version += 1
    await audit.record(
        session,
        operator=me.username,
        role=me.role.value,
        action="operator.reset_totp",
        result="ok",
        target=op.username,
        source_ip=_ip(request),
    )
    await session.commit()
    return {"status": "ok"}


@router.delete("/{operator_id}")
async def delete_operator(
    operator_id: DbId,
    request: Request,
    confirm: str = "",
    me: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Elimina un operador. Es irreversible, así que exige: que esté
    desactivado (se desactiva primero y se elimina después), que no sea la
    cuenta propia, que escriba su usuario como confirmación y, si es
    `super_admin`, que quien elimina también lo sea.

    Qué pasa con lo que lo referencia: las asignaciones por tenant y los
    refresh tokens se borran; sus solicitudes de aprobación pendientes se
    cancelan y el historial de aprobaciones se conserva (`requested_by`); el
    audit log no se toca (atribuye por nombre). El nombre queda reservado: no
    se puede volver a crear (`_guard_username_sin_historial`)."""
    op = await _get(session, operator_id)
    _guard_super(me, op.role, None)
    if op.id == me.id:
        raise HTTPException(status_code=400, detail="no es posible eliminar la propia cuenta")
    if op.is_active:
        raise HTTPException(
            status_code=409,
            detail="desactive al operador antes de eliminarlo",
        )
    if confirm != op.username:
        raise HTTPException(
            status_code=400,
            detail="confirmación inválida: escriba el usuario exacto del operador",
        )

    asignaciones = {
        r.tenant_id: r.role.value
        for r in (
            await session.execute(select(RoleAssignment).where(RoleAssignment.operator_id == op.id))
        )
        .scalars()
        .all()
    }
    # Las FK de la base ya hacen CASCADE / SET NULL; se explicita aquí para que
    # no dependa del motor (y se cancelan las pendientes, que si no quedarían
    # esperando una aprobación de alguien que ya no existe).
    canceladas = rowcount(
        await session.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.requested_by_id == op.id, ApprovalRequest.status == "pending")
            .values(status="cancelled")
        )
    )
    await session.execute(
        update(ApprovalRequest)
        .where(ApprovalRequest.requested_by_id == op.id)
        .values(requested_by_id=None)
    )
    await session.execute(delete(RoleAssignment).where(RoleAssignment.operator_id == op.id))
    await session.execute(delete(RefreshToken).where(RefreshToken.operator_id == op.id))

    username = op.username
    snapshot = {
        "role": op.role.value,
        "display_name": op.display_name,
        "email": op.email,
        "totp_enrolled": op.totp_enrolled,
        "assignments": asignaciones,
        "approvals_cancelled": canceladas,
    }
    await session.delete(op)
    await audit.record(
        session,
        operator=me.username,
        role=me.role.value,
        action="operator.delete",
        result="ok",
        target=username,
        detail=snapshot,
        source_ip=_ip(request),
    )
    await session.commit()
    return {"status": "ok", "username": username}


# --- asignaciones RBAC por tenant ------------------------------------- #


class AssignmentIn(BaseModel):
    tenant_id: str  # id de tenant o "*" (todos)
    role: OperatorRole


class AssignmentsIn(BaseModel):
    assignments: list[AssignmentIn]


@router.get("/{operator_id}/assignments")
async def get_assignments(
    operator_id: DbId, session: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    op = await _get(session, operator_id)
    rows = (
        (await session.execute(select(RoleAssignment).where(RoleAssignment.operator_id == op.id)))
        .scalars()
        .all()
    )
    return [{"tenant_id": r.tenant_id, "role": r.role.value} for r in rows]


@router.put("/{operator_id}/assignments")
async def set_assignments(
    operator_id: DbId,
    body: AssignmentsIn,
    request: Request,
    me: Operator = Depends(current_operator),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    op = await _get(session, operator_id)
    _guard_super(me, op.role, None)
    if any(a.role is OperatorRole.super_admin for a in body.assignments):
        raise HTTPException(
            status_code=400, detail="super_admin es un rol de plataforma, no de un tenant"
        )

    # dedup por tenant_id (última gana)
    wanted: dict[str, OperatorRole] = {a.tenant_id: a.role for a in body.assignments}

    real_ids = {t for t in wanted if t != rbac.ALL_TENANTS}
    if real_ids:
        found = set(
            (await session.execute(select(Tenant.id).where(Tenant.id.in_(real_ids))))
            .scalars()
            .all()
        )
        missing = real_ids - found
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"tenants inexistentes: {', '.join(sorted(missing))}",
            )

    await session.execute(delete(RoleAssignment).where(RoleAssignment.operator_id == op.id))
    for tid, role in wanted.items():
        session.add(RoleAssignment(operator_id=op.id, tenant_id=tid, role=role))

    await audit.record(
        session,
        operator=me.username,
        role=me.role.value,
        action="operator.assignments",
        result="ok",
        target=op.username,
        detail={"assignments": {t: r.value for t, r in wanted.items()}},
        source_ip=_ip(request),
    )
    await session.commit()
    return [{"tenant_id": t, "role": r.value} for t, r in wanted.items()]
