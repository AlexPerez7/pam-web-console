# Arquitectura de PAM Web Console — Frontend (2/3)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
  src/pages/Audit.tsx  (2026-09-16, reescrita 2026-09-29 — Tandas 1, 2 y 3
                       de docs/specs/done/audit-page.md) rastro de auditoría de
                       PAM Web Console — distinto del audit nativo de CyberArk (que
                       sólo ve al service account, nunca al operador
                       real). Resumen de eventos sensibles (tarjetas
                       clickeables que aplican el filtro correspondiente;
                       "Aprobaciones pendientes" no filtra, esa cifra sale
                       de `/approvals`, no de `audit_log`) → barra de
                       filtros con estado en la URL (`useSearchParams`):
                       tenant, categoría (`Select`), resultado
                       (`MultiSelectField`, repetible), operador, acción
                       exacta, target, rango de fechas, "Incluir
                       consultas"/"Incluir previsualizaciones"
                       (`Switch`) → `DataTable` con columna "Acción" en
                       español (`entry.label`, código en el `title` del
                       `<span>`) y "Target" con nombre (`target_label`),
                       ambas — junto con "Operador" — clickeables para
                       filtrar por ese valor (R9, `stopPropagation` para no
                       abrir el detalle de la fila) → "Cargar más" (cursor
                       `before_id`, acumula en estado local — no es el modo
                       `server` de offset de `DataTable`) → detalle por
                       registro en `components/AuditEntryPanel.tsx`
                       (nuevo): razón, error, antes/después como tabla
                       (desde `detail.diff` o `before`/`after`), efecto,
                       cuentas fallidas, aprobación, "Ver todo el mismo
                       request" (filtra por `request_id`, reemplaza el
                       resto de los filtros) y JSON crudo colapsado.
                       `resultBadge`/`kindBadge` viven en
                       `lib/auditFormat.tsx` (no en un componente, por la
                       regla de fast-refresh de ESLint) y los comparten
                       `Audit.tsx` y `AuditEntryPanel.tsx`. **(Tanda 3)**
                       Botón "Exportar" (`DropdownMenu` CSV/JSON, mismo
                       patrón `apiBlob` → `saveBlob` que
                       `ExportCsvButton.tsx`, con los filtros activos —
                       `buildParams` sin `limit`/`before_id`) junto al de
                       "Verificar integridad", que ahora muestra cuántos
                       registros se verificaron, el rango de `id` y cuándo
                       (`AuditVerifyResult` ampliado); si la cadena está
                       rota, un link abre ese registro (`openById()`, un
                       `GET /audit?before_id=id+1&limit=1&include_reads=
                       true&include_dry_run=true` — sin depender de los
                       filtros activos ni de un endpoint nuevo). Ruta
                       `/audit`, espacio Administración, mismo gating que
                       `/backups` (`tenant_admin+` efectivo en algún
                       tenant, o `platform_admin`). Spec `audit-page.md`
                       cerrada en código, falta probarla contra el server.
  src/components/DataTable.tsx  grilla genérica sobre TanStack Table +
                       TanStack Virtual. Modo client (orden multi, filtro
                       global + por columna, virtualización) o modo `server`
                       (paginación/orden/búsqueda contra el backend). Resize
                       de columnas, menú "Columnas" (visibilidad), header
                       sticky. Anchos/visibilidad/orden se persisten en
                       localStorage por `tableId` (`pam:table:<id>`).
                       Selección de filas opcional (`selectedIds`/
                       `onSelectedIdsChange`, controlada por el padre —
                       sobrevive a la paginación server-side porque se
                       guarda por id real, no por índice); la usa el tab
                       Cuentas para editar varias a la vez
                       (`AccountBulkEditDialog.tsx`).
                       **(2026-10-13)** en celular (`useIsMobile()`, < 768
                       px) y con columnas marcadas `mobile` (`title`/
                       `subtitle`/`meta`/`badge`) muestra tarjetas
                       virtualizadas, con orden y filtros en un panel; sin
                       columnas marcadas, la tabla de siempre. Hoy sólo
                       Cuentas las marca. `docs/specs/done/vista-mobile.md`.
  src/components/BarList.tsx    barras horizontales sin librería de charting
  src/components/MiniBars.tsx   barras verticales compactas (series temporales)
  src/components/DetailDrawer.tsx  panel lateral (Sheet) genérico para
                       usuarios de Identity: objeto crudo (`KV`, recursivo)
                       + (prop `identityUserId`) badge bloqueado/activo +
                       `IdentityUserLockSection`. Perdió la rama de
                       plataformas el 2026-09-29 (ver
                       `PlatformDetailPanel.tsx`). Perdió las ramas de
                       usuarios/grupos del Vault el 2026-09-24 (ver
                       `docs/specs/done/vault-users-groups-crud.md`). Safes
                       usa su propio panel, `SafeDetailPanel.tsx` — sus
                       miembros delegan cada fila a `SafeMemberRow`. Cuentas
                       usa un panel propio, ver `AccountDetailPanel.tsx`.
  src/components/TenantScope.tsx  (2026-09-15) título + selector de tenant +
                       estados vacíos ("sin tenants"/"elija un tenant"),
                       común a toda página con selector de tenant —
                       `children` (render prop) sólo se monta con un tenant
                       elegido. Usa `lib/useTenantParam.ts` (query param
                       `?tenant=`). Reemplaza el bloque duplicado que tenía
                       cada página antes de separar `Inventory.tsx`.
  src/components/QueryState.tsx  loading/error de una query con el nombre
                       del tenant en el mensaje — común a toda página con
                       selector de tenant.
  src/components/IdentityUserLockSection.tsx  "Bloquear/Desbloquear
                       usuario" en el detalle de un usuario de Identity —
                       calcado de `PlatformActivateSection` (dos endpoints,
                       `/lock`/`/unlock`, no un body `{lock: bool}`).
                       Gateado por `identity_user.lock` + `operator+`.
  src/components/SafeMemberRow.tsx  (Fase 3) una fila de "Miembros" en el
                       detalle de una safe — sólo lectura por defecto; agrega
                       "Editar" (panel inline de presets/checkboxes, mismo
                       catálogo que `SafeMemberAddSection`) y "Quitar"
                       (confirmación + `<DryRunDialog>`) si el tenant tiene
                       `safe.member.update`/`safe.member.remove` **y** el
                       operador es `approver+`.
  src/components/SafeEditSection.tsx  (Fase 3) botón "Editar safe" en el
                       detalle de una safe — description/CPM (`CpmField`)/
                       retención/OLAC, prefilled con el objeto de la grilla.
                       Gateado por `safe.update` + `approver+`.
  src/components/SafeDeleteSection.tsx  (Fase 3) botón "Borrar safe" en el
                       detalle de una safe — confirmación inline (mismo
                       patrón que "Quitar" en `SafeMemberRow`) ->
                       `<DryRunDialog method="DELETE">`. Gateado por
                       `safe.delete` + `approver+`. `onDeleted` cierra el
                       `DetailDrawer` además de invalidar la grilla del
                       inventario. El equivalente de cuentas es
                       `AccountDeleteDialog.tsx`, ver `AccountDetailPanel.tsx`.
  src/components/RevealPasswordDialog.tsx  diálogo genérico "Revelar":
                       razón obligatoria -> contraseña de sólo lectura +
                       copiar al portapapeles (nunca persiste en el DOM
                       tras cerrar). Prop `path` (el POST que devuelve
                       `{"password"}`) — lo comparten el reveal de backups
                       (`AccountBackups.tsx`) y el botón "Ver contraseña" de
                       `AccountDetailPanel.tsx` (cuentas activas, gateado por
                       `account.reveal` + `tenant_admin+`).
  src/components/CpmField.tsx  selector de CPM compartido por
                       `SafeCreateDialog` y `SafeEditSection` — `<Select>`
                       con `GET /cpm-names` (CPMs que ya gestionan alguna
                       safe del tenant) + "…o ingresarlo a mano" (mismo
                       patrón buscador/manual que `SafeMemberAddSection`).
  src/components/DryRunDialog.tsx  flujo genérico previsualizar -> diff +
                       warnings -> (Fase 3: si `confirm_phrase` viene en el
                       dry-run, input "escriba X para confirmar" antes de
                       habilitar "Confirmar") -> razón -> confirmar. Prop
                       `method` (default POST; Fase 3 usa PUT/DELETE). Prop
                       `extraBody` — campos extra a nivel raíz del body
                       junto a `changes`/`dry_run`/`reason` (ej.
                       `account_ids` en un bulk-update). Lo usan todas las
                       operaciones de escritura. Props `approvalId`/
                       `requestedBy` (2026-09-28): aprobar una solicitud
                       de otro operador (header `X-PAM-Approval-Id`);
                       si el dry-run trae `requires_approval`, el botón
                       dice "Solicitar aprobación".
  src/pages/Approvals.tsx  (2026-09-28) cola de aprobaciones de un segundo
                       operador — ruta `/approvals`, espacio Operación,
                       badge con `GET /approvals/count`. "Revisar y
                       aprobar" abre `DryRunDialog` con el body guardado.
                       Ver `docs/specs/done/dual-approval.md`.
  src/components/AccountDetailPanel.tsx  panel de detalle de cuenta,
                       rediseñado (2026-09-14) sobre el "Platform Management"
                       nativo como referencia de estilo, sin copiarlo — Sheet
                       propio (más ancho que `DetailDrawer`), no el genérico.
                       Header: eyebrow + nombre@address + chips de
                       plataforma/safe + pill de estado de gestión. Tab
                       Resumen gana **`ComplianceCard`** (2026-09-17, a
                       pedido de Alex — "como el PVWA pero con diseño
                       propio de PAM Web Console"; primero fue un pill en el header,
                       después pidió una card para también ver hace
                       cuántos días rotó) — inspirada en el círculo "Days
                       ago" del PVWA (mismo dato: antigüedad de la
                       contraseña), pero con los verdes/rojos de marca de
                       PAM Web Console en vez del genérico de CyberArk, y mostrando
                       el/los motivo(s) reales de la no-compliance en
                       texto (el PVWA sólo muestra el número, sin
                       explicar el motivo ahí mismo). **(2026-09-17,
                       mismo día)** ya no calcula nada localmente — un
                       solo `useQuery` a `GET .../compliance/accounts/
                       {id}/status` (backend, `analysis.
                       account_compliance()`) trae `compliant`/
                       `age_days`/`threshold_days`/`reasons` ya resueltos,
                       cruzando `PolicyFailures` nativo con la política de
                       rotación de LA PLATAFORMA de la cuenta (o el
                       default del tenant) — el frontend no sabía nada de
                       políticas de plataforma, sólo podía usar el
                       default parejo antes de este cambio.
                       `CompliancePill` (el badge chico, reusado en el
                       header de la card). Barra de
                       acciones: "Ver contraseña" (`RevealPasswordDialog`) /
                       "Editar" (`AccountEditDialog.tsx`) / "Cambiar ahora" /
                       menú "Más" (`DropdownMenu`: Verificar, Reconciliar,
                       Cambiar sólo en la Vault / Especificar próxima
                       contraseña — `AccountPasswordDialog.tsx` con `mode`
                       fijo —, Vincular — `AccountLinkDialog.tsx`) / "Borrar"
                       (`AccountDeleteDialog.tsx`, separado a la derecha) —
                       cada botón oculto si falta la feature o el rol. Tabs
                       Resumen (tarjeta "Gestión del secreto" con 3 stat
                       tiles — último cambio/verificación/reconciliación,
                       cada uno con acceso directo a esa acción — + tarjeta
                       "Actividad reciente") / Detalles (tarjeta curada con
                       las propiedades de la cuenta — address, usuario,
                       plataforma, safe, fecha de creación, remote machines,
                       platformAccountProperties) / Actividad (reusa
                       `AccountActivityFeed`/`AuditTrailFeed` de
                       `ActivityFeed.tsx` **sin fusionar** los dos feeds —
                       filter-chips Todo/CyberArk/PAM Web Console alternan cuál se
                       muestra) / **Versiones** (2026-09-16, visible sólo
                       con `tenant_admin+`) — historial de contraseñas
                       anteriores (`GET .../password-versions`), botón
                       "Revelar" por fila (`RevealPasswordDialog` con
                       `extraBody={{version}}`) gateado además por
                       `account.reveal.history`. Los 4 diálogos de
                       escritura de cuenta son
                       componentes controlados (`open`/`onClose` desde el
                       panel, sin trigger propio) — reemplazan las 7
                       secciones inline que tenía el `DetailDrawer` genérico
                       antes de este rediseño (`AccountEditSection`,
                       `AccountRevealSection`, `AccountActions`,
                       `AccountPasswordSection`, `AccountLinkSection`,
                       `AccountDeleteSection`, `AccountManagementStatus`,
                       eliminadas).
  src/components/AccountBulkEditDialog.tsx  editar el mismo campo (Address/
                       Usuario/Nombre/Plataforma) a las cuentas tildadas en
                       la grilla, con UN valor igual para todas — botón
                       "Editar N cuenta(s)" en el toolbar de
                       `pages/Accounts.tsx`, gateado por `account.update` +
                       `operator+`. Ver `docs/specs/done/account-bulk-edit.md`.
  src/components/AccountBulkMoveDialog.tsx  (2026-09-22) mover a la MISMA
                       Safe destino las cuentas tildadas en la grilla —
                       botón "Mover N cuenta(s)" junto al de editar,
                       gateado por `account.move` + `platform_admin`.
                       Patrón preview→tabla de resultados→confirmar igual
                       a `AccountBulkCreateDialog.tsx` (no el genérico
                       `DryRunDialog`, la forma de la respuesta de
                       `bulk-move`/`bulk-move/preview` no es la de
                       `writeop.run_write`). Confirmación: escribir el
                       nombre exacto de la Safe destino (no hay
                       `confirm_phrase` para N objetos). Ver `account.move`
                       en `app/api/writes.py` más arriba.
  src/components/PlatformField.tsx  selector de plataforma compartido por
                       `AccountEditDialog` y `AccountBulkEditDialog` —
                       reusa la lista cacheada de `/platforms`, ahora un
                       Combobox con búsqueda (2026-09-22, antes un
                       `<Select>` plano) y un filtro opcional `systemType`
                       (en `AccountEditDialog` se precarga con el
                       `systemType` de la plataforma actual de la cuenta,
                       para no ofrecer p.ej. plataformas de Database al
                       editar una cuenta Windows). Ver
                       `docs/specs/done/account-change-platform.md` — el "Move"
                       de safe documentado ahí como "no implementado" SÍ se
                       terminó implementando después, ver `account.move`
                       más abajo y en `app/api/writes.py` más arriba (es un
                       workaround por clonación, no el `AccountsMgt.asmx/
                       Move` real del PVWA clásico, que sigue fuera de
                       alcance por el mismo motivo — depende de la sesión
                       de navegador del operador, no del service account).
  src/components/SafeField.tsx  (2026-09-22) Combobox con búsqueda para
                       elegir Safe destino, mismo patrón que
                       `PlatformField` — reusa `/safe-names`. Sólo se
                       muestra en `AccountEditDialog` a operadores
                       `platform_admin` (RBAC real la vuelve a validar en
                       el backend); elegir un Safe distinto del actual
                       dispara el flujo de `account.move`, no de
                       `account.update` — ver el docstring de
                       `AccountEditDialog.tsx`. **Bug real encontrado
                       probando `account.move` contra Globex
                       (2026-09-24, primera vez que se probaba):**
                       llamaba a `GET /tenants/{id}/safes/names` (con
                       barra) en vez de `/safe-names` (con guión) — esa
                       URL matchea por patrón de ruta con
                       `/safes/{safe_id}` (sólo `PUT`/`DELETE`
                       registrados ahí, para `safe.update`/`safe.delete`),
                       de ahí un `405` en vez de un `404` más obvio. El
                       selector nunca había funcionado — es el único
                       lugar que usa `SafeField` (`AccountCreateWizard.tsx`/
                       `Accounts.tsx` ya llamaban a `/safe-names` bien).
                       De paso, `SafeField`/`PlatformField` no manejaban
                       `isLoading`/`isError` de su query — mostraban "No
                       se encontraron…" tanto si de verdad no había
                       resultados como si la request seguía cargando o
                       había fallado; corregido en los dos.
  src/components/AccountCreateWizard.tsx  botón + wizard "Crear cuenta" del
                       toolbar de la tab Cuentas — tipo de sistema ->
                       plataforma -> safe -> campos. "Additional Properties"
                       es una lista libre clave/valor con sugerencias por
                       tipo de sistema (`suggestedProperties`, sólo UI —
                       "Get Platform Details" no expone ese esquema, ver
                       app/domain/accounts.py). Gateado por `account.create`
                       + `operator+`. **Rediseño (2026-09-16, a pedido de
                       Alex, calcado del Add Account real):** panel a
                       pantalla completa anclado a la derecha (`Sheet`, no
                       `Dialog` — el sidebar de PAM Web Console queda visible) con
                       stepper vertical clickeable (sólo los pasos ya
                       completados); reemplaza el modal chico centrado
                       original.
  src/components/SafeCreateDialog.tsx  botón + diálogo "Crear safe" del
                       toolbar de la tab Safes, precargado con
                       `/safes/defaults`, CPM vía `CpmField`. Gateado por
                       `safe.create` + `operator+`.
  src/lib/roles.ts     roleAtLeast() (jerarquía de rbac.py en el front).
  src/components/MultiSelectField.tsx  (2026-09-28) selector de varios
                       valores para parámetros `multiselect` de Reportes —
                       DropdownMenu con checkboxes (no se cierra al tildar),
                       valor = cadena separada por comas en el orden de
                       `options` (misma selección = misma cache key).
  src/components/ExportCsvButton.tsx  botón "Exportar CSV" por recurso
                       (apiBlob -> saveBlob). Va en el `toolbar` del DataTable.
  src/components/AccountPasswordDialog.tsx  diálogo "Cambiar sólo en la
                       Vault" / "Especificar próxima contraseña (CPM)"
                       (distinto de "Cambiar ahora" del `AccountDetailPanel`,
                       donde el CPM elige el valor): aquí el operador tipea
                       la contraseña en un input antes de previsualizar.
                       Controlado, con `mode` fijo desde el ítem del menú
                       "Más" que lo abrió. Gateado por
                       `account.change.vault_only` / `account.change.next`
                       + `tenant_admin+`.
  src/components/PlatformDetailPanel.tsx  (2026-09-29, a pedido de Alex)
                       detalle de una plataforma, mismo lenguaje visual que
                       `AccountDetailPanel` (encabezado fijo con estado/ID/
                       tipo/clase/PSM + barra de acciones Descargar
                       configuración/Duplicar/Activar-Desactivar/Borrar,
                       gateadas por rol). Pestañas Resumen (política del
                       CPM en mosaicos — rotación/verificación/
                       reconciliación —, PSM + opciones de sesión, flujos
                       de acceso, cuentas vinculadas) / Configuración
                       (cada sección de `GET /API/Platforms` con nombres en
                       español, `LABELS`; lo desconocido se muestra con la
                       clave humanizada) / JSON (objeto crudo + copiar).
                       Todo sale de la fila de la grilla; `Platforms.tsx`
                       guarda el ID elegido (no la fila) para que el panel
                       refleje el estado nuevo tras activar/desactivar.
                       `PlatformActivateSection`/`DuplicateSection`/
                       `DeleteSection` pasaron a ser controlados
                       (`open`/`onClose`), sin botón propio.
                       **Pestaña Configuración (mismo día):**
                       `PlatformConfigExplorer.tsx` — la configuración
                       COMPLETA (el árbol de `editor.aspx` del PVWA, que
                       PAM Web Console no puede llamar: se autentica con la sesión del
                       navegador), leída del paquete de "Export Platform"
                       vía `GET .../platforms/{id}/config`
                       (`app/domain/platform_config.py`). Sólo lectura —
                       la API no permite editar esos parámetros. Ver
                       `docs/specs/platform-config-viewer.md`.
```
