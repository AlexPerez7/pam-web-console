# Arquitectura de PAM Web Console — Frontend (1/3)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
frontend/             SPA React 18 + TS + Vite + Tailwind v4 + shadcn/ui
                      (primitivas Radix) + lucide-react + TanStack
                      Query/Table/Virtual.
  src/index.css         Tailwind + tokens del el MSP Design System
                       (navy #002142 / sky #14baed / business-line accents /
                       Noto Sans **self-hosted** en src/assets/fonts/) mapeados
                       a variables semánticas shadcn. Bloque `@media print`.
  src/components/ui/    primitivas shadcn (button, card, badge, input, label,
                       select, tabs, table, sheet, dialog, dropdown-menu,
                       alert, skeleton, switch, toast) — código propio, estilo
                       new-york. `toast.tsx` (2026-09-28): notificaciones
                       efímeras sin dependencias — `toast({title,
                       description?, variant})` / `toastError(title, e)`
                       desde cualquier lado, `<Toaster />` montado una vez
                       en `main.tsx`; `role="status"` (éxito) o
                       `role="alert"` (error), pausa con hover/foco, Esc
                       cierra. Para confirmar acciones cuyo diálogo se
                       cierra solo; los errores de formulario siguen
                       inline, junto al campo. `switch.tsx` es un botón `role="switch"`
                       simple, sin `@radix-ui/react-switch` (no está
                       instalado).
  src/lib/utils.ts      cn() (clsx + tailwind-merge)
  src/lib/api.ts        fetch a /api, adjunta el JWT, desloguea ante 401.
                       apiBlob() para descargas (CSV) con el mismo manejo.
  src/lib/download.ts   saveBlob(blob, filename) — descarga con <a download>.
  src/lib/auth.tsx      AuthProvider / useAuth
  src/pages/Login.tsx   login password + TOTP (+ flujo de enrolamiento).
                       **Rediseño (2026-09-28):** pantalla dividida — panel
                       navy plano (marca + 3 garantías: MFA, auditoría,
                       aprobación dual; se oculta bajo `lg`) + formulario
                       con indicador de pasos, `<form>` real (autocomplete
                       `username`/`current-password`, gestores de
                       contraseñas), mostrar/ocultar contraseña, aviso de
                       Bloq Mayús, errores traducidos por status (401/429/
                       5xx), enrolamiento en 3 pasos con clave TOTP en
                       grupos + copiar, "Usar otro usuario", aviso de uso
                       restringido y badge de entorno si no es `prod`
                       (`GET /version`). Tras el login vuelve a la página
                       que se intentó abrir (`location.state.from`).
  src/components/TotpInput.tsx  (2026-09-28) código TOTP en 6 casillas:
                       sólo dígitos, avance/retroceso con teclado, pegar
                       un código completo, `autocomplete="one-time-code"`
                       y `onComplete` (el login envía solo al completar).
  src/pages/Accounts.tsx, Safes.tsx, Platforms.tsx,
  Sessions.tsx          (2026-09-15) un recurso = una página = un ítem
                       propio de la barra navy (espacio Operación) — ya no
                       existe `Inventory.tsx` (tenía los 5 como tabs
                       horizontales de una sola página, deshecho a pedido
                       de Alex: quería cada recurso al mismo nivel que
                       Buscar/Dashboard en el sidebar, como "Accounts" en
                       el PVWA). Cada página usa `TenantScope` (título +
                       selector de tenant + estados vacíos) +
                       `QueryState`/`useServerGrid`/`boolBadge`
                       (`lib/gridHelpers.tsx`) para no duplicar. Plataformas
                       agrupa por `systemType` en secciones colapsables
                       (`PlatformGroup`, igual al "Platform Management" del
                       PVWA clásico — Windows/*NIX/Database/...).
                       **Cuentas, rediseño (2026-09-28, a pedido de Alex):**
                       chips de estado arriba (Todas/Con falla/Gestión
                       automática deshabilitada/Deshabilitada por el CPM,
                       con conteo; clic filtra con
                       `?status=`, conteos de `GET .../accounts/summary`),
                       columna Estado con pastillas ("Con falla"/"Gestión
                       automática deshabilitada" -- la deshabilitó un
                       usuario -- /"Deshabilitada por el CPM" -- motivo
                       `(CPM)…`, ej. `(CPM)MaxRetries`, el CPM se rindió
                       tras los reintentos --, o "En orden"), columna "Último cambio"
                       (hace N días), "Crear cuenta" como botón principal
                       con desplegable para "Alta masiva", Actualizar/
                       Exportar/Columnas sólo con ícono, filtro de fecha con
                       atajos (7/30/90 días), fila de filtros por columna
                       detrás de "Filtros" con chips de los activos, barra
                       flotante al tildar cuentas (Editar/Mover), acciones
                       al pasar el mouse por la fila (copiar usuario, ver
                       contraseña `tenant_admin+`, cambiar ahora
                       `operator+`) y paginación con páginas y tamaño.
                       `DataTable` ganó props opcionales para esto
                       (`leadingToolbar`, `countNoun`,
                       `collapsibleColumnFilters`, `compactColumnsButton`,
                       `server.onLimitChange`); el resto de las grillas no
                       cambia salvo la paginación.
  src/pages/Recordings.tsx  (2026-09-16) Grabaciones de sesiones PSM YA
                       TERMINADAS (distinto de `Sessions.tsx`, en vivo) —
                       ruta `/recordings`, espacio Operación, después de
                       Sesiones. Toolbar con Safe/búsqueda/rango de fechas
                       (server-side, default últimas 48h) — sin
                       `useServerGrid`/paginación server-side (el endpoint
                       no pagina, sólo `Limit`). Columna **Riesgo**
                       (`RiskScore`/`Severity`, que CyberArk sólo calcula
                       para grabaciones). `onRowClick` abre
                       `components/RecordingDetailPanel.tsx` — reusa la
                       fila que ya trajo la lista para el detalle (evita
                       una llamada extra a CyberArk) + actividades +
                       `components/RecordingDownloadSection.tsx` (razón ->
                       `apiBlob` POST -> `saveBlob`, calcado de
                       `CredentialsBackupSection.tsx`), gateado por
                       `recording.play` + `tenant_admin+`. Ver
                       `docs/specs/done/session-recordings.md`.
  src/pages/Discovery.tsx  (2026-09-22, reescrito el mismo día) cuentas
                       pendientes de CyberArk Discovery — ruta
                       `/discovery`, espacio Operación, entre Cuentas y
                       Safes. Columnas armadas desde `identifiers`/
                       `customProperties` (la forma real de la API, no
                       campos planos), badge de `lastActivityStatus`.
                       Botón "Onboard" (`operator+`) abre
                       `components/DiscoveryOnboardDialog.tsx` — pega al
                       endpoint REAL de onboarding de Discovery vía
                       `<DryRunDialog>` (preview -> razón -> confirmar),
                       ya no el workaround que reusaba `account.create`.
                       Menú `···` con "Ver actividad"
                       (`components/DiscoveredAccountActivitiesDialog.tsx`,
                       sólo lectura, por qué una cuenta no se
                       auto-remedió) + Ignorar/Restaurar/Borrar
                       (`operator+`, cada uno un `<DryRunDialog>` genérico
                       con `changes={}`, mismo patrón que las acciones de
                       CPM del detalle de cuenta). Ver
                       `docs/specs/done/discovery.md`.
  (`src/pages/Users.tsx`/`Groups.tsx` — Usuarios/Grupos **del Vault** —
   se sacaron del frontend el 2026-09-24: "Users and Groups" es un
   concepto de PAM Self-Hosted, no de Privilege Cloud, donde la
   administración de usuarios es 100% vía Identity. Ver
   `docs/specs/done/vault-users-groups-crud.md` "Estado 2026-09-24".)
  src/pages/SsoUsers.tsx, IdentityRoles.tsx  Usuarios/Roles de
                       **Identity/SSO** (espacio de nav "Identity",
                       `/sso-users` + `/identity-roles`) — ver
                       `docs/specs/done/identity-users.md`. `SsoUsers.tsx`
                       abre `DetailDrawer` (prop `identityUserId`) con
                       badge bloqueado/activo +
                       `IdentityUserLockSection` (bloquear/desbloquear,
                       calcado de `PlatformActivateSection`).
                       `IdentityRoles.tsx` es sólo lectura; clic en un rol
                       abre `IdentityRoleDetailPanel.tsx` (2026-09-28, a
                       pedido de Alex, como "Members" de Identity
                       Administration) con descripción + miembros
                       (usuarios/grupos/roles), pedidos al abrir; con
                       `operator+`, "Agregar miembros"
                       (`IdentityRoleMemberAdd.tsx`, usuarios/roles de
                       Identity → `DryRunDialog`). Ver
                       `docs/specs/identity-role-members.md`.
  src/pages/AleroVendors.tsx, AleroUsers.tsx, AleroRoles.tsx,
  AleroActivities.tsx     (2026-09-21) espacio de nav propio "Alero"
                       (CyberArk Remote Access — acceso de terceros/
                       proveedores), mismo criterio que "Identity": sólo
                       contenido de esa API, nada del Vault. Cuatro ítems
                       planos — Vendors/Usuarios/Roles/Activities — ver
                       `docs/specs/done/alero-vendors.md`. `AleroVendors.tsx`/
                       `AleroUsers.tsx` con avatares de iniciales (color
                       determinístico por nombre, paleta `line-*` de
                       marca) y badges de estado con color
                       (`components/AleroBadges.tsx`, compartido entre
                       ambas); clic en la cantidad de vendors de un rol en
                       `AleroRoles.tsx` navega a Vendors filtrado por ese
                       rol (client-side). `AleroActivities.tsx`: selector
                       de ventana (1h/24h/7d/30d), mismo patrón
                       `DataTable` + toolbar que `Audit.tsx`.
  src/pages/AleroVendorDetail.tsx, AleroUserDetail.tsx  (2026-09-21) detalle
                       de un vendor/usuario, como **página completa**
                       (rutas propias `/alero-vendors/:id`,
                       `/alero-users/:id`, `?tenant=` para volver a la
                       lista) — no un panel lateral: la primera versión
                       usó un `Sheet` genérico y Alex pidió pantalla
                       completa, como el portal nativo, porque mostraba
                       muy poca información en un panel angosto. Mismo
                       patrón que `KnowledgeBaseArticle.tsx` (Link "<
                       Volver" + card con secciones en grilla de
                       columnas).
  src/pages/SiaPolicies.tsx, SiaSessions.tsx, SiaStrongAccounts.tsx
  (+ SiaStrongAccountDetail.tsx), SiaSettings.tsx  (2026-10-06) espacio de nav "SIA",
                       sólo lectura. Tipos y etiquetas en `src/lib/sia.ts`;
                       detalle de política como **página completa**
                       (`SiaPolicyDetail.tsx`, ruta `/sia/policies/:id
                       ?tenant&source&kind`, mismo criterio que Alero): las
                       secciones del portal (datos generales, identidades,
                       targets, permisos, condiciones) visibles a la vez,
                       una frase de resumen arriba y el JSON original
                       colapsado; las de API legado muestran sus reglas;
                       avisos de partes caídas en
                       `components/SiaWarnings.tsx`. Ver
                       `docs/specs/done/sia-read-only.md`.
  src/pages/Dashboard.tsx  selector de tenant + KPIs + gráficos (BarList) +
                       "Imprimir / PDF" (window.print + `@media print`).
                       **(2026-09-17)** el KPI "Compliance" y cada barra
                       del "Compliance (desglose)" son clickeables →
                       `/compliance?tenant=<id>&reason=<label>`
                       (`Kpi` ganó un `onClick` opcional; `BarList` ganó
                       `onItemClick`).
  src/pages/Compliance.tsx  (2026-09-17) drill-down navegable de
                       Compliance — tabs por motivo (PolicyFailures/
                       ActiveOverdue/DisabledStale/DisableByUser/
                       DisableByCPM/Locked), `?reason=` pre-seleccionado
                       si se llega desde el Dashboard. Tabla con
                       `DataTable` (columna "Umbral aplicado" para
                       ActiveOverdue/DisabledStale — el umbral real de la
                       plataforma de esa cuenta, o el default del tenant),
                       clic en una fila abre `AccountDetailPanel`
                       genérico. `TenantScope` (lee `?tenant=`) +
                       `useSearchParams` propio para `?reason=`. Ruta
                       `/compliance`, espacio Operación, después de
                       Dashboard.
  src/pages/Search.tsx     búsqueda cross-tenant de cuentas, resultados
                       agrupados por tenant (una Card por tenant)
  src/pages/Search.tsx     búsqueda cross-tenant de cuentas, resultados
                       agrupados por tenant (una Card por tenant)
  src/pages/SystemHealth.tsx  (2026-09-17) grilla cross-tenant — una fila
                       por tenant (Vault/Web Portal/CPM/PSM y PSM for SSH/
                       cuentas gestionadas/sesiones activas), `Badge`
                       success/warning/danger/neutral por componente según
                       conectadas vs. total. Sin `TenantScope` (cross-
                       tenant, igual que `Search.tsx`).
                       Botón "Actualizar" (`?refresh=1`, patrón
                       `wantRefresh` de `Dashboard.tsx`). Ruta
                       `/system-health`, espacio Operación.
                       **Absorbe la página Componentes (2026-09-28):**
                       `pages/Components.tsx` se eliminó (el detalle de
                       instancias ya está en cada tile); `/components`
                       redirige a `/system-health`. El endpoint
                       `GET /tenants/{id}/components` sigue en el backend,
                       sin uso en el frontend.
                       **Rediseño (2026-09-28, a pedido de Alex, con el
                       System Health del PVWA como referencia):** resumen
                       arriba (operativos/degradados/críticos), una tarjeta
                       por tenant con borde de color según el peor estado
                       (un componente entero caído = "Crítico"), tiles de
                       Vault/CPM/PSM (AIM sólo si hay) con barra
                       segmentada, una marca verde/roja por instancia (sin
                       Web Portal: en Privilege Cloud lo administra
                       CyberArk, no cuenta para el estado); clic
                       en un tile muestra sus instancias (IP, versión,
                       usuario del componente, última conexión — el backend
                       suma `instances` a cada componente del snapshot).
                       Tenants con problemas primero.
  src/pages/CyberArkStatus.tsx  (2026-09-30) estado de status.cyberark.com
                       (el FABRICANTE, no un tenant de PAM Web Console) — banner con
                       el estado general de la página + grilla de los 13
                       productos de nivel raíz (`Badge` success/warning/
                       danger/info por estado) + listas de incidentes/
                       mantenimientos en curso y próximos mantenimientos
                       programados (cada notice linkea a
                       status.cyberark.com). Sin `TenantScope` (mismo
                       criterio que `KnowledgeBase.tsx`/`Audit.tsx`: dato
                       global, no de un tenant). Botón "Actualizar"
                       (`?refresh=1`, mismo patrón `wantRefresh` que
                       `SystemHealth.tsx`) + `refetchInterval` de 5 min.
                       Ruta `/cyberark-status`, espacio Operación, después
                       de "System Health".
  src/pages/Account.tsx    "Mi cuenta" + cambio de contraseña
  src/pages/Operators.tsx  panel de gestión de operadores (platform_admin)
  src/pages/Reports.tsx    catálogo de reportes -> DataTable (columnas
                       dinámicas) + "Exportar CSV" + `CredentialsBackupSection`
                       (backup cifrado de TODAS las cuentas del tenant, fuera
                       del catálogo — ver `app.api.credentials_backup`).
                       **Rediseño (2026-09-22, `/impeccable critique` +
                       `layout`)**: el `<Select>` de reporte (catálogo
                       invisible hasta abrirlo, heurística "Recognition
                       rather than recall" 1/4) se reemplaza por un picker
                       agrupado por categoría (`Report.category`, nuevo en
                       `app.reports.base` — Cuentas/Safes/Identity y
                       Licencias/Infraestructura) con nombre+descripción
                       siempre visibles, mismo lenguaje visual que ya usa
                       PAM Web Console (fila con hover/selected `bg-accent`, label
                       `text-xs uppercase tracking-wide` — no una grilla de
                       cards genéricas, que el propio skill banea como "the
                       lazy container"). Tenant/params/Ejecutar aparecen
                       recién al elegir un reporte (progressive disclosure).
                       Pestaña "Operaciones Avanzadas" renombrada a
                       "Exportaciones y Backups" + subtítulo explicando la
                       diferencia con los reportes analíticos. `meta`
                       post-ejecución con label capitalizado y números
                       localizados (antes: snake_case crudo). Verificado con
                       un mock visual (Tailwind CDN + tokens de
                       `DESIGN.md`) vía Chrome, no contra el stack real
                       (Docker no accesible desde la sesión) — pendiente
                       probar contra datos reales. **Mismo día:** Alex notó
                       que los dos reportes de "Identity y Licencias" se
                       solapaban — se fusionan en uno solo
                       (`license-candidates`, ver `app/reports/
                       license_candidates.py` más arriba), esa categoría
                       queda con un único ítem en el picker.
                       **Batch 4 (2026-09-24):** los reportes `heavy`
                       (`target-inactivity`/`account-activity`) ya no
                       están deshabilitados en el picker — al elegir uno
                       y ejecutar, `POST .../run-job` encola el job y el
                       botón "Ejecutar" queda en spinner mientras
                       `GET .../jobs/{job_id}` pollea cada 3s
                       (`refetchInterval`); al completar, reusa el mismo
                       render de tabla/meta/"Exportar CSV" que un
                       reporte síncrono (`app.jobs.reports.
                       run_heavy_report` cachea el resultado en la misma
                       key que usaría el `GET` normal). Ver
                       `docs/specs/done/batch4-reports.md`.
                       **Rediseño en dos columnas (2026-09-28, a pedido
                       de Alex — antes, al elegir un reporte había que
                       bajar para ver tenant/filtros/Ejecutar):** catálogo
                       fijo a la izquierda (búsqueda, categorías, ícono de
                       reloj en los `heavy`), configuración + resultado a
                       la derecha (grilla de parámetros `ParamField`, "Falta:
                       …" junto a Ejecutar, `meta` como tarjetas). El
                       tenant va en el encabezado y vale para las dos
                       pestañas. El catálogo se oculta para dar todo el
                       ancho a la tabla (`localStorage`
                       `pam:reports-catalog-collapsed`). Sólo viajan los
                       parámetros del reporte elegido (antes se mandaban
                       también los que quedaban cargados de otro).
  src/pages/Tenants.tsx    registro de tenants (id/nombre/cliente) + config
                       que no es una operación sobre CyberArk —
                       `ComplianceSettings` **(2026-09-17)**: input del
                       umbral de días de `disabled_stale` (PUT .../
                       compliance-settings) + `LogoSettings`
                       **(2026-09-18)**: subir/reemplazar/quitar el logo
                       del cliente para el reporte ITR — vista previa vía
                       `apiBlob` + `URL.createObjectURL` (un `<img src>`
                       no puede mandar el Bearer token), subida con
                       `apiForm` (multipart). Arriba de las features.
  src/pages/AccountBackups.tsx  (Fase 3) selector de tenant (sólo los que el
                       operador ve con `tenant_admin+`) + tabla de backups de
                       cuentas borradas + "Revelar" (diálogo propio: reason ->
                       contraseña de sólo lectura con botón copiar, nunca
                       persiste en el DOM tras cerrar) + "Restaurar"
                       (`<DryRunDialog method="POST">`). Ruta `/backups`,
                       gateada en `App.tsx` (`TenantAdminOnly`) + entrada de
                       sidebar sólo si el operador es `tenant_admin+` en
                       algún tenant (`useAnyTenantAdmin`, o platform_admin).
```
