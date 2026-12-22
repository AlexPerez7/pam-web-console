# Arquitectura de PAM Web Console — Backend e infraestructura (2/5)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
  app/api/
    …
    alero.py          (2026-09-21) Espacio "Alero" — CyberArk Remote Access
                      (acceso remoto de terceros/proveedores), API propia
                      (`api.alero.io`), nada del Vault ni de Identity
                      (mismo criterio que `identity.py`). Cuatro recursos
                      DISTINTOS de la misma API, todo sólo lectura
                      `require_tenant_access(viewer)`:
                      `GET /alero-vendors` (+ `/{vendor_id}`) — cuentas de
                      terceros que se autentican vía Remote Access (218 en
                      Globex); `GET /alero-users` (+ `/{user_id}`) —
                      personas del equipo propio con la app móvil
                      (Identities > Users del portal, recurso DISTINTO de
                      Vendors), rol TenantAdmin/User/VendorManager; `GET
                      /alero-roles` — "Identity roles" del portal, en la
                      API son "groups" de tipo `IdaptiveRole` (roles
                      importados de CyberArk Identity) filtrados de los
                      `ProvisionedByAlero` (grupos nativos de Alero, esa
                      pantalla no los muestra); `GET /alero-activities?
                      hours=` — feed de auditoría de Alero (login,
                      altas/bajas, cambios de config; `activityTypes` es
                      obligatorio en la API de Alero, se manda el enum
                      completo — `ALL_ACTIVITY_TYPES` en
                      `app/alero/client.py` — para replicar el feed sin
                      filtro del portal; `_ACTIVITY_LABELS` traduce cada
                      tipo a un verbo legible, `OfflineAccessUserViewedPassword`
                      —el evento más sensible del feed para un tenant
                      PAM— muestra cuenta+safe como detalle). El detalle de
                      vendor/usuario resuelve `applications` (pares
                      siteId/applicationId sin nombre) contra
                      `list_sites()`/`list_site_applications()`, y
                      `invitedBy` de un usuario (un ID crudo, a diferencia
                      del de un vendor que ya trae el nombre) contra
                      `list_users()` — se omite si no aparece (usuario
                      borrado/inactivo) en vez de mostrar un ID sin
                      sentido. Auditado (`alero_vendor.list`/`.get`,
                      `alero_user.list`/`.get`, `alero_role.list`,
                      `alero_activity.list`) con un `_run_alero` propio
                      (mismo patrón que `app.api.inventory._run`, para la
                      jerarquía de errores de `AleroError`).
                      `idaptiveRoles`/`groups` vienen de la API como
                      string separado por comas cuando hay varios (nunca
                      lista) — se normalizan en el backend (`_as_list`) a
                      `string[] | null`, nunca en el frontend. Ver
                      `docs/specs/done/alero-vendors.md`.
    sia.py            (2026-10-06) Espacio "SIA" (Secure Infrastructure
                      Access), sólo lectura, `viewer+`: `GET /tenants/{id}/
                      sia/policies` (+ `/{policy_id}?source=uap|legacy&
                      kind=vm|db`), `/sessions?status=active|recent` (+
                      `/{session_id}` con actividades), `/strong-accounts`
                      (cuentas fuertes de VM con sus target sets y de DB
                      con sus bases), `/settings`. Cada servicio vive en su host
                      (`{sub}.dpa|uap|sessionmonitoring.cyberark.cloud`,
                      derivado de `sia_connector_url` por
                      `isp_service_url` en `client.py`), mismo bearer
                      token. Políticas: UAP primero y, si no hay, las rutas
                      legado de `dpa`. Partes independientes (DB/VM) se
                      piden por separado: si una falla vuelve en
                      `warnings`, sólo si fallan todas hay error. Secretos
                      sólo por lista blanca (`app/domain/sia.py`) y sin
                      caché. 409 sin `sia_connector_url`; 403 traducido a
                      "SIA no está licenciado o falta el rol SIA Admin".
                      Ver `docs/specs/done/sia-read-only.md`.
    recordings.py     (2026-09-16) Grabaciones de sesiones PSM YA
                      TERMINADAS (distinto de `inventory.py` `/sessions`,
                      que sólo lista sesiones EN VIVO) — `GET /recordings`
                      (`?from_time&to_time&safe&search`, default últimas
                      48h) + `GET /recordings/{session_id}/activities`,
                      ambos `viewer+` (metadata). `POST
                      /recordings/{session_id}/play` (descarga el archivo)
                      es `tenant_admin+` + `reason` obligatoria — mismo
                      techo que `account.reveal`, el video puede mostrar
                      contraseñas tipeadas en pantalla. No pasa por
                      `writeop.run_write` (no hay dry-run posible), mismo
                      criterio que `account_reveal`. El identificador real
                      es `SessionID`, no `RecordingID` (nombre que sólo
                      usaba `psPAS`) — confirmado contra la doc oficial de
                      CyberArk (`docs.cyberark.com/snapshot/
                      privilege-cloud-secrets-rotation`, que sí responde al
                      fetch, a diferencia del portal genérico). Ver
                      `docs/specs/done/session-recordings.md`. **Gotcha real
                      probando contra Globex (2026-09-17):**
                      `client.play_recording` necesita
                      `data={"isVideo": "true"}` (body
                      `application/x-www-form-urlencoded`, NO JSON) — la
                      doc oficial dice "Body parameters: None", pero es
                      incompleta; sin ese parámetro CyberArk devuelve el
                      componente de TEXTO/keystrokes de la grabación en
                      vez del video, aun con `VideoSize` > 0. El video es
                      un AVI con códec propietario **SCPR (ScreenPressor)**
                      — no lo decodifica VLC estándar; según CyberArk
                      KB000003904 se instala desde los archivos de PSM o
                      `infognition.com/ScreenPressor`, reproduce con
                      Windows Media Player Classic/MPC-HC/MPV. El nombre
                      de archivo NO debe salir de `RecordingFiles[0]`
                      (es el nombre del componente de texto, no el del
                      video) — se usa `${sessionId}.avi` fijo.
    dashboards.py     GET /tenants/{id}/dashboard[?refresh=1] — KPIs + series.
                      Cache miss: accounts+safes+platforms + 4 savedFilters de
                      compliance + 4 componentes, en paralelo. Cachea el
                      resultado en Redis (PAM_DASHBOARD_CACHE_TTL, def 900s).
                      Audita dashboard.view SIEMPRE (también cache hit).
                                                                    (rol viewer)
    compliance.py     (2026-09-17) `GET /tenants/{id}/compliance/accounts?
                      reason=<PolicyFailures|DisableByUser|DisableByCPM|
                      Locked|DisabledStale|ActiveOverdue>` — drill-down
                      navegable de `compliance_breakdown` del Dashboard
                      (que sólo agrega). Los primeros 4 reusan `client.
                      saved_filter_accounts()` (mismo savedFilter que ya
                      cuenta el Dashboard); `DisabledStale`/`ActiveOverdue`
                      no tienen savedFilter propio, se derivan del listado
                      completo con `analysis.disabled_stale_rows`/
                      `active_overdue_rows` — vencida contra la política
                      de SU plataforma (`analysis.platform_policy_days`,
                      de `GET /API/Platforms`) o el default del tenant si
                      no define una. `GET .../accounts/{id}/status`
                      (mismo día) — compliance de UNA cuenta puntual,
                      alimenta la `ComplianceCard` del detalle de cuenta;
                      `analysis.account_compliance()` es la única fuente
                      de verdad, compartida con `compliance_breakdown`.
                      RBAC viewer+, **sin caché propia a propósito**
                      (drill-down puntual, prioriza el dato más fresco).
                      Se llega clickeando el KPI Compliance o el desglose
                      del Dashboard. Ver "Estado actual" más abajo para el
                      detalle completo del cruce con la política de
                      plataforma.
                                                (require_tenant_access viewer)
    exports.py        GET /tenants/{id}/export/{accounts,safes,platforms,users,
                      groups} — CSV (dataset completo, columnas curadas),
                      auditado <recurso>.export.       (require_tenant_access)
    reports.py        GET /reports (catálogo) + GET /tenants/{id}/reports/
                      {name} ({columns,rows,meta}, caché Redis + ?refresh) +
                      .../export (csv|json). Auditado report.<name>.
                      `heavy=True` -> `501` **sólo si no hay nada
                      cacheado todavía** (2026-09-24) — antes era
                      siempre 501; ahora, con Batch 4 corriendo como job
                      ARQ, sirve el resultado cacheado por el job igual
                      que un reporte síncrono. Para un `heavy` sin nada
                      cacheado: `POST .../reports/{name}/run-job` (`operator+`,
                      desde 2026-11-18) encola
                      el job (`app.jobs.reports.run_heavy_report`) y
                      devuelve `{job_id}`; `GET .../jobs/{job_id}`
                      consulta el estado (`queued`/`in_progress`, o
                      `complete` con el resultado) vía `app.core.arq.
                      get_arq_pool` — ver `docs/specs/done/
                      batch4-reports.md`. `_compute()`
                      (2026-09-22) especial-casea `license-candidates`: si
                      el tenant tiene `alero_tenant_id`, abre un
                      `alero_client` aparte y llama a
                      `app.reports.license_candidates.enrich_with_alero()`
                      después de `report.run()` — best-effort, si Alero
                      falla el reporte se sigue devolviendo con el login
                      de Identity como respaldo (`meta.alero_enriched =
                      False`).                              (rol viewer)
    writes.py         **Fase 2.** POST /tenants/{id}/accounts/{id}/
                      {update,change,verify,reconcile} + POST /tenants/{id}/
                      safes/{safe_id}/members (agregar miembro) + POST
                      /tenants/{id}/users/{user_id}/activate (reactivar
                      usuario suspendido) + POST /tenants/{id}/accounts/{id}/
                      link (vincular logon/reconcile; audit action account.link)
                      + POST /tenants/{id}/accounts (alta, wizard estilo
                      PVWA; audit action account.create) + POST /tenants/{id}/safes
                      (alta; audit action safe.create) + POST /tenants/{id}/
                      accounts/bulk-update (editar el mismo campo a varias
                      cuentas con UN valor igual para todas — tilde-múltiple
                      estilo PVWA clásico; mismo audit action account.update,
                      reusa build_account_plan por cuenta, ver
                      `build_account_bulk_plan` en app/domain/accounts.py).
                      `EDITABLE_TOP_LEVEL` incluye `platformId` (verificado
                      contra la doc oficial de Update Account — no estaba al
                      principio por cautela, no por límite de la API) con
                      warning propio; `safeName` NO — mover de safe no está
                      en las "Properties that can be updated" de esa API, el
                      PVWA clásico lo hace con un servicio `.asmx` interno
                      sin Bearer token, fuera de alcance (ver
                      docs/specs/done/account-change-platform.md).
                      update = editar metadata (JSON Patch + diff); change/
                      verify/reconcile = disparar el CPM; member/activate/
                      link/create(ambos) = ops de acción/alta con
                      Plan.effect. Body {changes?, dry_run, reason}. Todo por
                      writeop.run_write; RBAC operator+. account_create:
                      `fetch` valida que la safe y la plataforma existan
                      (get_safe / get_platform_details — este último NO
                      expone el esquema de campos del Add Account, sólo
                      confirma existencia, ver la nota en
                      app/domain/accounts.py) y levanta 422 (sin auditar,
                      igual criterio que la validación de `reason`) si se
                      deshabilita la gestión automática sin
                      `manual_management_reason` — el secreto, si vino, sólo
                      lo lee `build_account_create_body`, nunca
                      `plan_account_create` (nunca aparece en diff/audit).
                      El wizard también manda
                      `secretManagement.automaticManagementEnabled` ("Allow
                      automatic password management") y `remoteMachinesAccess`
                      ("Remote Machine Access") — son campos del Account, no
                      propiedades de plataforma. "Additional Properties" es
                      una lista libre clave/valor que arma el operador (con
                      sugerencias de nombres comunes por tipo de sistema
                      sólo en el frontend, nunca leídas de CyberArk).
                      **Fase 3:** PUT/DELETE /tenants/{id}/safes/{safe_id}/
                      members/{member_name} (`safe.member.update` /
                      `safe.member.remove`) — RBAC `approver+` (no
                      `operator+`) y confirmación reforzada: `Plan.
                      confirm_phrase` (el `memberName` real) debe coincidir
                      con `confirm` del body para ejecutar (chequeo en
                      `writeop.run_write`, antes de tocar CyberArk). El
                      `member_name` de la URL es la fuente de verdad, no va
                      duplicado en `changes`. Probado contra Globex
                      (2026-09-12). Ver `docs/specs/done/safe-member-edit.md`.
                      **Fase 3, `safe.update`:** `PUT /tenants/{id}/safes/
                      {safe_id}` — description/managingCPM/retención/OLAC.
                      Mismo RBAC `approver+` + confirmación reforzada
                      (`confirm` = `safeName`). El `apply` reusa el `current`
                      que ya trajo el `fetch` (closure `fetched["safe"]`, sin
                      un segundo `GET /API/Safes/{id}`) porque
                      `safe_update_body` necesita el objeto completo — la
                      API real de Update Safe no acepta un patch parcial.
                      Invalida `safes_rows_cached` al ejecutar (el CPM puede
                      cambiar). Probado contra Globex (2026-09-12). Ver
                      `docs/specs/done/safe-update.md`.
                      **Fase 3, `account.delete`/`safe.delete`:** `DELETE
                      /tenants/{id}/accounts/{id}` — el `apply` recupera la
                      contraseña vigente (`client.retrieve_password`, mismo
                      `reason` del body), guarda un `AccountBackup` cifrado
                      (`app.core.backups.save_account_backup`, commitea
                      ANTES de borrar) y recién ahí
                      `client.delete_account`. `DELETE /tenants/{id}/safes/
                      {id}` — el `fetch` cuenta las cuentas de la safe
                      (`accounts_page(..., limit=1)`, usa el `total` de la
                      paginación) y levanta 422 sin auditar si no está
                      vacía, antes de tocar CyberArk. Mismo RBAC
                      `approver+` + confirmación reforzada (`confirm` =
                      `name`/`safeName`) que el resto de Fase 3. Ver
                      `docs/specs/done/account-safe-delete.md`.
                      **`account.move`** (2026-09-22): `POST /tenants/{id}/
                      accounts/{id}/move` — mueve una cuenta a otra Safe.
                      CyberArk no expone un "Move" real vía API con Bearer
                      token (el PVWA clásico usa `AccountsMgt.asmx/Move`,
                      autenticado con la sesión de navegador del operador —
                      ver `docs/specs/done/account-change-platform.md`), así
                      que es un workaround: retrieve + `create_account` en
                      el safe destino + `delete_account` de la original.
                      Pierde el historial nativo de CyberArk (versiones de
                      contraseña, actividad) y los vínculos Logon/Reconcile
                      — por eso RBAC **`platform_admin`**, el techo más alto
                      de PAM Web Console (más que el `approver+` del resto de Fase 3).
                      Antes de borrar la original se guarda un
                      `AccountBackup` cifrado, mismo criterio que
                      `account.delete` — nunca se borra sin backup. Si el
                      alta en el destino falla, no se tocó nada; si el alta
                      funciona pero el borrado de la original falla, se
                      revierte automáticamente borrando la copia recién
                      creada (para no dejar dos copias vivas de la misma
                      credencial); si el rollback también falla, se audita
                      el estado completo (`action=account.move.
                      rollback_failed`, con el id de la copia nueva) antes
                      de cortar con un error explícito — mismo patrón que
                      `platform.psm.update`. Confirmación reforzada
                      (`confirm` = el `name` real de la cuenta).
                      `AccountEditDialog.tsx`: cambiar el Safe es una
                      operación aparte de "editar metadata" — mientras el
                      Safe elegido difiera del original, el resto del
                      formulario queda deshabilitado (nunca se combinan los
                      dos endpoints en un mismo request; antes de este fix,
                      cambiar el Safe Y otro campo a la vez descartaba el
                      otro campo en silencio). Implementado originalmente
                      con Antigravity (otro agente) y corregido en esta
                      sesión: le faltaban el backup antes de borrar, el
                      rollback, la separación de los dos flujos en el
                      frontend, `confirm_phrase`, y tenía texto con
                      acentos corrompidos en los warnings. 11 tests nuevos
                      (`test_account_move.py`, incluye los dos escenarios
                      de rollback). **Warnings (mismo día):** Alex pasó una
                      captura real del diálogo nativo "Move Account" de
                      **Privilege Cloud** (Accounts View Classic UI, no el
                      PVWA on-prem clásico de `account-change-platform.md`
                      — son hallazgos distintos) — los 9 puntos que lista
                      CyberArk ahí se portaron tal cual (traducidos) como
                      `warnings` de `build_account_move_plan`, en vez de
                      los 4 inferidos originalmente. Confirma algo
                      importante: el Move NATIVO de CyberArk **también**
                      pierde versiones de contraseña e historial de
                      actividad — no es una limitación exclusiva de este
                      workaround por clonación, es inherente al modelo de
                      datos de CyberArk. **Investigación cerrada, mismo
                      día:** Alex capturó con DevTools la llamada real que
                      dispara el botón "Move Account" nativo de Privilege
                      Cloud contra Globex —
                      `POST .../PasswordVault/services/AccountsMgt.asmx/
                      Move`, **sin header `Authorization`**, autenticado
                      entero por cookies de sesión del navegador
                      (`ASP.NET_SessionId` + `idToken` de Identity +
                      `XSRF-TOKEN`/`__AntiXsrfToken`). Confirma que
                      Privilege Cloud usa el mismo servicio legacy sin
                      Bearer token que ya se había concluido para el PVWA
                      on-prem clásico — PAM Web Console no puede llamarlo (su modelo
                      es un `CyberArkClient` nuevo por request con OAuth2
                      Bearer del service account, no una cookie jar de
                      sesión de un operador). **No hay endpoint REST real
                      que reemplace el workaround de clonar+borrar** — se
                      descarta la idea, `account.move` se queda como está.
                      **Probado contra Globex (2026-09-24), primera vez
                      — 2 bugs reales encontrados y corregidos en el
                      camino, ninguno del propio `account.move`:**
                      `SafeField.tsx` (el combobox de Safe destino)
                      pegaba a `/safes/names` en vez de `/safe-names`,
                      405 de siempre (nunca se había usado este selector
                      hasta ahora); y el diálogo de confirmación base
                      (`ui/dialog.tsx`) no tenía `max-height`/scroll — con
                      los 9 warnings reales de `account.move` el
                      contenido se salía de la pantalla, sin forma de
                      llegar al botón "Confirmar" (fix a nivel del
                      componente base `ui/dialog.tsx`, no sólo
                      `DryRunDialog`). Con los dos fixes aplicados, el
                      movimiento (backup + clonar + borrar) **funcionó de
                      punta a punta** — cerrado.
                      **Mover VARIAS cuentas de una (`account.move.bulk`,
                      2026-09-22, mismo día)** — Alex: la vista clásica del
                      PVWA permite tildar varias cuentas y moverlas juntas
                      con la misma advertencia; PAM Web Console no lo tenía. `POST
                      /accounts/bulk-move/preview` (sin tocar CyberArk, un
                      diff por cuenta vía `build_account_move_plan`) +
                      `POST /accounts/bulk-move` (ejecuta). Extrae
                      `_move_account()` como función compartida entre el
                      move individual y el de a varias — el mismo
                      retrieve+backup+create+delete+rollback de una
                      cuenta, sin duplicar esa lógica. **No pasan por
                      `writeop.run_write`** (mismo criterio que
                      `account.create.bulk`/`account.reveal.bulk`: cada
                      cuenta es independiente, una que falla no aborta el
                      lote — ya tiene su propio backup+rollback a nivel de
                      UNA cuenta, así que un fallo puntual no deja el
                      resto a mitad de camino). Se mueven **una por una,
                      secuencial, nunca con `asyncio.gather`** — a
                      diferencia del resto de los endpoints bulk de PAM Web Console:
                      cada cuenta hace sus propios `session.commit()`
                      (backup, y el audit de rollback si hace falta), y
                      correrlos en paralelo sobre el mismo `AsyncSession`
                      no es seguro (no es thread/task-safe para uso
                      concurrente). Sin `Plan.confirm_phrase` (no aplica a
                      N objetos): confirmación manual, `confirm` debe
                      repetir el nombre exacto de la Safe destino. Tope de
                      cuentas por lote: reusa `PAM_WRITE_OBJECT_CAP`
                      (default 25), el mismo que el circuit breaker de
                      `account.update`/`bulk-update`. RBAC `platform_admin`,
                      igual que el move de una cuenta. Frontend:
                      `AccountBulkMoveDialog.tsx` (mismo patrón de
                      preview→tabla de resultados→confirmar que
                      `AccountBulkCreateDialog.tsx`, no el genérico
                      `DryRunDialog` — la forma de la respuesta no es la
                      de `writeop.run_write`), botón "Mover N cuenta(s)"
                      en el toolbar de Cuentas junto a "Editar N
                      cuenta(s)", visible sólo si `roleAtLeast(my_role,
                      "platform_admin")`. 11 tests nuevos
                      (`test_account_move.py`, 22 en total con los del
                      move individual). Backend (ruff+format+mypy+pytest)
                      y frontend (lint+tsc+build) verdes. Pendiente probar
                      contra un tenant real.
                      **`account.reveal`:** `POST /tenants/{id}/accounts/
                      {id}/reveal` — revela la contraseña VIGENTE de una
                      cuenta activa (`client.retrieve_password`). No pasa
                      por `writeop.run_write` (no hay dry-run: revelar ES
                      la acción) — repite a mano el gating de feature +
                      `reason` + auditoría. RBAC `tenant_admin+`
                      (dependencia `_tenant_admin`, el techo más alto de
                      PAM Web Console — más que `approver+`, porque expone un secreto
                      real en uso, no uno histórico). Ver
                      `docs/specs/done/account-reveal.md`.
                      **`account.reveal.history`** (2026-09-16): `POST
                      /tenants/{id}/accounts/{id}/reveal-version` — revela
                      el valor de una versión HISTÓRICA puntual de la
                      contraseña (`client.retrieve_password(...,
                      version=N)`, mismo endpoint de CyberArk que
                      `account.reveal` con un `Version` opcional). Feature
                      propia (separada de `account.reveal`: mismo nivel de
                      riesgo, radio de exposición distinto — mismo criterio
                      que `account.reveal.bulk`), mismo RBAC
                      `tenant_admin+` + `reason`, tampoco pasa por
                      `writeop.run_write`. Alimenta la pestaña "Versiones"
                      de `AccountDetailPanel.tsx` (lista en
                      `GET .../password-versions`, ver `inventory.py`
                      arriba). Ver `docs/specs/done/account-password-versions.md`
                      (cerrada — nombres de campo confirmados contra
                      Globex, 2026-09-18).
```
