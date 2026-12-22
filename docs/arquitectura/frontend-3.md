# Arquitectura de PAM Web Console — Frontend (3/3)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
  src/components/PlatformPsmSection.tsx  sección "Gestión de sesiones (PSM)"
                       en el detalle de una plataforma (`DetailDrawer` ganó
                       la prop `platformId`) — PSM actual + botón "Cambiar"
                       (`PsmServerField.tsx`, selector) ->
                       `<DryRunDialog method="PUT">`, con el warning del bug
                       conocido de CyberArk siempre visible al editar.
                       Gateado por `platform.psm.update` + `approver+`. Ver
                       `docs/specs/done/platform-psm-migration.md`.
  src/pages/PsmBalance.tsx (2026-10) "Balance de PSM" (`/psm-balance`):
                       análisis del reparto de cuentas por PSM
                       (`app/api/psm_balance.py`, `app/domain/psm_balance.py`)
                       y sugerencia de rebalanceo que se aplica con
                       `PlatformBulkPsmDialog`.
  src/components/SafeMemberBulkAddDialog.tsx + SafeMemberPicker.tsx
                       (2026-10) agregar un miembro a varias safes
                       (`POST /safes/members/bulk-add[/preview]` en
                       `app/api/writes.py`); selección persistente en
                       `Safes.tsx`.
  src/components/SafeMemberCopyDialog.tsx
                       (2026-12) "Copiar membresías": da a uno o más
                       destinos los permisos que un usuario origen tiene en
                       las safes donde es miembro directo
                       (`POST /safes/members/copy[/preview]` en
                       `app/api/writes.py`, dominio en `app/domain/safes.py`,
                       tope `member_copy_cap`). Usa `SafeMemberPicker` en
                       modo `principalOnly`. Ver
                       `docs/specs/safe-member-copy.md`.
  src/components/PlatformBulkPsmDialog.tsx  (2026-09-30) "Mover N
                       plataforma(s) de PSM" — mismo patrón preview→tabla
                       de resultados→confirmar que
                       `AccountBulkMoveDialog.tsx` (no el genérico
                       `DryRunDialog`, la forma de `bulk-psm-update`/
                       `.../preview` no es la de `writeop.run_write`),
                       `PsmServerField` para el destino. `pages/
                       Platforms.tsx` suma selección de filas
                       (`DataTable` `selectedIds`, compartida entre los
                       `DataTable` de cada grupo colapsable de
                       `systemType`) + barra flotante inferior "Mover de
                       PSM", visible sólo `approver+`. Ver
                       `docs/specs/done/platform-psm-bulk-migration.md`.
  src/components/CredentialsBackupSection.tsx  caja en `Reports.tsx`:
                       razón -> "Descargar backup cifrado" de TODAS las
                       cuentas del tenant (`apiBlob` extendido con
                       `method`/`body`, antes sólo GET). Gateado por
                       `account.reveal.bulk` + `tenant_admin+`.
  src/components/ItrReportSection.tsx  (2026-09-17) caja en
                       `Reports.tsx`, junto a `CredentialsBackupSection` —
                       razón OPCIONAL -> "Generar reporte ITR" ->
                       `apiBlob` POST -> `saveBlob`. Gateado sólo por
                       `tenant_admin+` (es lectura, no toca CyberArk).
                       **(2026-09-18)** checkbox "Incluir Sesiones"
                       (`include_sessions` en el body) + `InfraFilesSection`
                       interna: lista/sube (`apiForm`, multipart, varios
                       archivos)/borra los `HealthCheck_*.json` que
                       alimentan la pestaña Infraestructura + checklist
                       "Pestañas a incluir" (`OPTIONAL_TABS`, mismos ids
                       que `report_builder.TAB_ORDER` menos "sessions") +
                       checkbox "Usar caché de datos crudos"
                       (`use_cache`, con aviso de que es sólo para
                       testear cambios al reporte).
  src/components/AppShell.tsx  (2026-09-28) el shell de la app, extraído de
                       `App.tsx` y rediseñado: sidebar navy con marca +
                       botón contraer (sólo íconos, `w-16`, preferencia en
                       `localStorage` `pam:sidebar-collapsed`), selector de
                       espacio (tarjeta "Espacio: X"; el menú muestra ícono
                       + descripción de cada espacio), ítems con ícono
                       agrupados con títulos (Operación: Inventario/
                       Sesiones/Salud y cumplimiento/Gestión), la página
                       activa se lleva a la vista sola, y el usuario al pie
                       (avatar de iniciales, nombre, rol en español vía
                       `lib/roles.ts` `roleLabel`) con menú Mi cuenta /
                       Cerrar sesión (`scope=current`) / Cerrar sesión en
                       todos los equipos (`scope=all`). Barra superior con
                       la ubicación (espacio › página); en celular, menú
                       hamburguesa + avatar. `useSpaces()`/
                       `useAnyTenantAdmin()` viven aquí ahora.
                       **(2026-09-30)** el `Topbar` suma
                       `components/NotificationsBell.tsx` — campanita con
                       badge (inspirada en "Messages" del PVWA): dropdown
                       con incidentes/mantenimientos de status.cyberark.com
                       (comparte la queryKey `["vendor-status","cyberark"]`
                       con `pages/CyberArkStatus.tsx`, no duplica el
                       request), link "Ver todo" a `/cyberark-status`.
                       Pensada para sumar más tipos de evento de PAM Web Console más
                       adelante — hoy "Aprobaciones" sigue con su propio
                       badge en el nav, sin fusionar.
  src/App.tsx           rutas + guards (Protected/AdminOnly/
                       TenantAdminOnly); el shell está en `AppShell.tsx`.
                       Historia del nav: sidebar navy con selector de **espacios**
                       (2026-09-15, `docs/specs/done/nav-spaces.md`) —
                       Operación/Identity/Alero/Reportes/Administración
                       (Alero sumado 2026-09-21), con
                       ícono por espacio (`lucide-react`); el espacio
                       activo se deriva de la ruta actual (nunca se
                       persiste). Cada espacio agrupa ítems planos (un
                       recurso = una página = un ítem, sin sub-tabs
                       internas). La navegación conserva el query string
                       (`nav({ pathname, search: loc.search })`) para que
                       el `?tenant=` elegido sobreviva al cambiar de
                       página. Topbar, menú de usuario. Rutas protegidas.
  src/lib/format.ts        fmtDate / dash para las grillas
  Dockerfile           multi-stage: node build -> nginx. nginx.conf: SPA
                       fallback + proxy /api/ + `include security-headers.conf`
                       (CSP + headers, en :80 y :443). Túnel SSH a 8080.
connector/            futuro, si se desparkea Self-Hosted.
```
