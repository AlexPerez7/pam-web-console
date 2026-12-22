import type { OperatorRoleName } from "./types";

// misma jerarquía que app/core/rbac.py
const RANK: Record<OperatorRoleName, number> = {
  viewer: 0,
  operator: 1,
  approver: 2,
  tenant_admin: 3,
  platform_admin: 4,
  super_admin: 5,
};

export function roleAtLeast(
  role: string | null | undefined,
  min: OperatorRoleName,
): boolean {
  if (!role) return false;
  return (RANK[role as OperatorRoleName] ?? -1) >= RANK[min];
}

/** Nombre legible (español) de cada rol, para la UI. */
export const ROLE_LABELS: Record<OperatorRoleName, string> = {
  viewer: "Lectura",
  operator: "Operador",
  approver: "Aprobador",
  tenant_admin: "Admin. de tenant",
  platform_admin: "Admin. de plataforma",
  super_admin: "Super admin",
};

export function roleLabel(role: string | null | undefined): string {
  return (role && ROLE_LABELS[role as OperatorRoleName]) || role || "";
}
