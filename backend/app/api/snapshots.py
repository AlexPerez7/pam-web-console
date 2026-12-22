"""Snapshots previos a operaciones destructivas: listar y restaurar
(docs/specs/done/snapshot-antes-de-destructivas.md).

Los snapshots los guarda `writeop.run_write` antes de `safe.delete`,
`safe.member.remove` y `safe.member.update`. Restaurar es una escritura más:
pasa por `run_write` (dry-run + diff, razón obligatoria, confirmación
reforzada con el nombre del objeto, aprobación de un segundo operador si no es
`platform_admin`) y exige el mismo rol que la operación original (`approver+`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.writes import ConfirmedActionIn
from app.core import audit, cache
from app.core.deps import require_tenant_access
from app.core.snapshots import (
    SNAPSHOT_KINDS,
    get_snapshot,
    list_snapshots,
    member_add_body,
    member_update_body,
    safe_create_body,
)
from app.core.validation import DbId
from app.core.writeop import Apply, BuildPlan, Fetch, Plan, run_write
from app.cyberark import Conflict, CyberArkClient, NotFound
from app.db import get_session
from app.domain.safe_permissions import ALL_KEYS, PERMISSION_KEYS
from app.domain.safes import build_safe_member_update_plan, find_member
from app.models import ObjectSnapshot, Operator, OperatorRole

router = APIRouter(prefix="/tenants/{tenant_id}/snapshots", tags=["snapshots"])

_operator = require_tenant_access(OperatorRole.operator)
_approver = require_tenant_access(OperatorRole.approver)


def _to_out(s: ObjectSnapshot) -> dict[str, Any]:
    return {
        "id": s.id,
        "kind": s.kind,
        "target": s.target,
        "operator": s.operator,
        "reason": s.reason,
        "approval_id": s.approval_id,
        "created_at": s.created_at.isoformat(),
        "expires_at": s.expires_at.isoformat(),
        "restored_by": s.restored_by,
        "restored_at": s.restored_at.isoformat() if s.restored_at else None,
    }


@router.get("")
async def snapshots_list(
    tenant_id: str,
    request: Request,
    kind: str | None = None,
    op: Operator = Depends(_operator),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if kind is not None and kind not in SNAPSHOT_KINDS:
        raise HTTPException(status_code=422, detail="tipo de snapshot desconocido")
    rows = await list_snapshots(session, tenant_id, kind=kind)
    await audit.record(
        session,
        operator=op.username,
        role=op.role.value,
        action="snapshot.list",
        result="ok",
        tenant_id=tenant_id,
        source_ip=request.client.host if request.client else None,
        detail={"kind": kind, "count": len(rows)},
    )
    await session.commit()
    return {"snapshots": [_to_out(s) for s in rows]}


# --- restauración por tipo ---------------------------------------------- #


def _granted(member: dict[str, Any]) -> str:
    perms = member.get("permissions") or {}
    labels = [label for key, label in PERMISSION_KEYS if perms.get(key)]
    return ", ".join(labels) or "—"


def _split_target(target: str) -> tuple[str, str]:
    safe_id, _, name = target.partition("/")
    return safe_id, name


def _plan_member_restore(current: dict[str, Any], _changes: dict[str, Any]) -> Plan:
    """`safe.member.remove`: volver a agregar al miembro con sus permisos."""
    member = current["member"]
    diff = [
        {
            "field": "miembro",
            "from": None,
            "to": f"{member['memberName']} ({member.get('memberType') or '—'})",
        },
        {"field": "permisos", "from": None, "to": _granted(member)},
    ]
    return Plan(
        patch=[],
        diff=diff,
        warnings=[],
        object_count=1,
        effect=f"Se vuelve a agregar a **{member['memberName']}** a la safe.",
        confirm_phrase=str(member["memberName"]),
    )


def _plan_safe_restore(current: dict[str, Any], _changes: dict[str, Any]) -> Plan:
    """`safe.delete`: recrear la safe (vacía) y sus miembros."""
    safe = current["payload"]["safe"]
    members = current["payload"].get("members") or []
    diff: list[dict[str, Any]] = [
        {"field": label, "from": None, "to": safe.get(key)}
        for key, label in (
            ("safeName", "nombre"),
            ("description", "descripción"),
            ("managingCPM", "CPM"),
        )
        if safe.get(key)
    ]
    diff.append({"field": "miembros", "from": None, "to": len(members)})
    name = str(safe["safeName"])
    return Plan(
        patch=[],
        diff=diff,
        warnings=[
            "la safe se recrea vacía: el borrado sólo se permite con la safe vacía, "
            "así que no había cuentas que recuperar."
        ],
        object_count=1,
        effect=f"Se recrea la safe **{name}** con sus {len(members)} miembros.",
        confirm_phrase=name,
    )


def _build(snap: ObjectSnapshot) -> tuple[Fetch, BuildPlan, Apply, str, str]:
    """(fetch, build_plan, apply, feature, target) para restaurar `snap`."""
    safe_id, _ = _split_target(snap.target)
    payload = snap.payload
    feature = f"{snap.kind}.restore"

    if snap.kind == "safe.member.remove":
        member = payload["member"]

        async def fetch_add(client: CyberArkClient) -> dict[str, Any]:
            members = await client.safe_members(safe_id)
            if find_member(members, str(member["memberName"])) is not None:
                raise HTTPException(
                    status_code=409,
                    detail=f"'{member['memberName']}' ya es miembro de la safe; nada que restaurar",
                )
            return {"member": member}

        async def apply_add(client: CyberArkClient, _plan: Plan) -> dict[str, Any]:
            return await client.add_safe_member(safe_id, member_add_body(member))

        return fetch_add, _plan_member_restore, apply_add, feature, snap.target

    if snap.kind == "safe.member.update":
        old = payload["member"]
        changes = {
            "preset": "custom",
            "permissions": {k: bool((old.get("permissions") or {}).get(k)) for k in ALL_KEYS},
            "membership_expiration_date": old.get("membershipExpirationDate"),
        }

        async def fetch_cur(client: CyberArkClient) -> dict[str, Any]:
            members = await client.safe_members(safe_id)
            cur = find_member(members, str(old["memberName"]))
            if cur is None:
                raise NotFound(f"'{old['memberName']}' ya no es miembro de la safe '{safe_id}'")
            return {"member": cur}

        def plan_revert(current: dict[str, Any], _c: dict[str, Any]) -> Plan:
            return build_safe_member_update_plan(current, changes)

        async def apply_revert(client: CyberArkClient, _plan: Plan) -> dict[str, Any]:
            return await client.update_safe_member(
                safe_id, str(old["memberName"]), member_update_body(old)
            )

        return fetch_cur, plan_revert, apply_revert, feature, snap.target

    if snap.kind == "safe.delete":
        name = str(payload["safe"]["safeName"])

        async def fetch_absent(client: CyberArkClient) -> dict[str, Any]:
            try:
                await client.get_safe(name)
            except NotFound:
                return {"payload": payload}
            raise HTTPException(
                status_code=409, detail=f"la safe '{name}' ya existe; nada que restaurar"
            )

        async def apply_create(client: CyberArkClient, _plan: Plan) -> dict[str, Any]:
            created = await client.create_safe(safe_create_body(payload))
            failed: list[dict[str, Any]] = []
            added = 0
            for m in payload.get("members") or []:
                try:
                    await client.add_safe_member(name, member_add_body(m))
                    added += 1
                except Conflict:
                    pass  # el creador y los miembros por defecto ya están
                except Exception as e:
                    failed.append({"member": m.get("memberName"), "error": str(e)[:200]})
            return {"safe": created, "members_added": added, "failed": failed}

        return fetch_absent, _plan_safe_restore, apply_create, feature, name

    raise HTTPException(status_code=422, detail="este tipo de snapshot no se puede restaurar")


@router.post("/{snapshot_id}/restore")
async def snapshot_restore(
    tenant_id: str,
    snapshot_id: DbId,
    body: ConfirmedActionIn,
    request: Request,
    op: Operator = Depends(_approver),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    snap = await get_snapshot(session, tenant_id, snapshot_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="snapshot no encontrado")
    if snap.restored_at is not None:
        raise HTTPException(status_code=409, detail="este snapshot ya se restauró")
    fetch, build_plan, apply, feature, target = _build(snap)

    result = await run_write(
        session=session,
        op=op,
        request=request,
        tenant_id=tenant_id,
        feature=feature,
        target=target,
        changes={"snapshot_id": snapshot_id},
        dry_run=body.dry_run,
        reason=body.reason,
        confirm=body.confirm,
        fetch=fetch,
        build_plan=build_plan,
        apply=apply,
    )
    if not result.get("dry_run") and result.get("result") == "ok" and not result.get("no_op"):
        snap.restored_by = op.username
        snap.restored_at = datetime.now(UTC)
        await session.commit()
        if snap.kind == "safe.delete":
            await cache.delete(f"pam:safes:{tenant_id}")
    return result
