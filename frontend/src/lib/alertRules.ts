/** Nombre legible de cada regla del motor de alertas (`RULE_*` del backend). */
export const RULE_LABEL: Record<string, string> = {
  component_down: "Componente o tenant caído",
  approval_pending: "Aprobación pendiente",
  vendor_status: "Aviso de CyberArk",
  unmanaged_account: "Cuentas sin gestión automática",
  safe_without_cpm: "Safe sin CPM",
  audit_export_stale: "Export del audit log atrasado",
  license_expiring: "Licencia por vencer",
  tls_cert_expiring: "Certificado TLS de PAM Web Console por vencer",
};
