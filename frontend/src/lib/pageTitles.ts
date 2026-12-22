import { matchPath } from "react-router-dom";

// Título de la pestaña por ruta (más específicas primero). Lo que no está
// aquí queda como "PAM Web Console".
const TITLES: [pattern: string, title: string][] = [
  ["/", "Cuentas"],
  ["/login", "Ingreso"],
  ["/privacy", "Privacidad"],
  ["/search", "Buscar"],
  ["/dashboard", "Dashboard"],
  ["/discovery", "Descubrimiento"],
  ["/safes", "Safes"],
  ["/platforms", "Plataformas"],
  ["/sessions", "Sesiones en vivo"],
  ["/recordings", "Grabaciones"],
  ["/compliance", "Compliance"],
  ["/troubleshooting", "Troubleshooting"],
  ["/system-health", "System Health"],
  ["/alerts", "Alertas"],
  ["/cyberark-status", "Estado de CyberArk"],
  ["/campaigns", "Campañas"],
  ["/approvals", "Aprobaciones"],
  ["/psm-balance", "Balance de PSM"],
  ["/backups", "Respaldos de credenciales"],
  ["/audit", "Auditoría"],
  ["/knowledge-base/:id", "Base de conocimiento"],
  ["/knowledge-base", "Base de conocimiento"],
  ["/reports/itr", "Reporte ITR"],
  ["/reports/monthly-tickets", "Informe mensual de tickets"],
  ["/reports", "Reportes"],
  ["/sso-users", "Usuarios de Identity"],
  ["/identity-roles", "Roles de Identity"],
  ["/alero-vendors/:vendorId", "Vendor de Alero"],
  ["/alero-vendors", "Vendors de Alero"],
  ["/alero-users/:userId", "Usuario de Alero"],
  ["/alero-users", "Usuarios de Alero"],
  ["/alero-roles", "Roles de Alero"],
  ["/alero-activities", "Activities de Alero"],
  ["/sia/policies/:policyId", "Política de SIA"],
  ["/sia/policies", "Políticas de SIA"],
  ["/sia/sessions", "Sesiones de SIA"],
  ["/sia/strong-accounts/:kind/:accountId", "Strong account de SIA"],
  ["/sia/strong-accounts", "Strong accounts de SIA"],
  ["/sia/settings", "Configuración de SIA"],
  ["/setup/connectors/:connectorId", "Conector"],
  ["/setup/connectors", "Conectores"],
  ["/setup/connector-pools", "Pools de conectores"],
  ["/account", "Mi cuenta"],
  ["/tenants", "Tenants"],
  ["/operators", "Operadores"],
];

export function pageTitle(pathname: string): string {
  for (const [pattern, title] of TITLES) {
    if (matchPath({ path: pattern, end: true }, pathname)) return `${title} · PAM Web Console`;
  }
  return "PAM Web Console";
}
