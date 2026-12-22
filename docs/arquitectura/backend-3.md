# Arquitectura de PAM Web Console — Backend e infraestructura (3/5)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
  app/api/
    …
    backups.py        Fase 3: `GET /tenants/{id}/account-backups` (listar,
                      sin el secreto — `require_tenant_access(tenant_admin)`)
                      + `POST .../account-backups/{id}/reveal` (descifra
                      on-demand, exige `reason`, audita
                      `account.backup.reveal` sin el valor de la contraseña
                      — mismo RBAC `tenant_admin+`, NO pasa por
                      `writeop.run_write` porque no escribe en CyberArk) +
                      `POST .../account-backups/{id}/restore` (RBAC
                      `approver+`: recrea la cuenta reusando tal cual
                      `plan_account_create`/`build_account_create_body` de
                      Fase 2 — gateado por la feature `account.create`, SIN
                      una feature `account.restore` propia — con una
                      confirmación reforzada de "restaurar" chequeada a mano
                      en el endpoint, no vía `Plan.confirm_phrase`, para no
                      tocar `account.create`). Ver
                      `docs/specs/done/account-safe-delete.md`.
    credentials_backup.py  `POST /tenants/{id}/credentials-backup/export` —
                      backup cifrado de TODAS las cuentas del tenant (a
                      pedido de un cliente, antes de una limpieza masiva):
                      lista el inventario completo, recupera el secreto de
                      cada cuenta (`asyncio.gather`, la concurrencia real la
                      limita el semáforo interno del cliente) y devuelve un
                      ZIP protegido con contraseña (AES real vía
                      `pyzipper`, contraseña al azar por export, viaja en
                      el header `X-Backup-Password` de la misma respuesta
                      y nunca se guarda en PAM Web Console — pensado para entregarle
                      el archivo directo al cliente y la clave por un
                      canal separado; cambio del 2026-09-24, antes cifraba
                      con el keypair `age` de `account.delete`, que sólo
                      se puede descifrar en el server) con userName/
                      address/platformId/safeName/remoteMachines/secret +
                      `retrieveStatus` (OK/EMPTY/ERROR — una cuenta que
                      falla no aborta el resto, mismo criterio que
                      `Account_Secret_Backup.ps1`). Mismo RBAC
                      `tenant_admin+` + `reason` (audit action
                      `account.reveal.bulk`) que `account.reveal`, pero aquí
                      el radio de exposición es todo el tenant de una vez.
                      **NO vive en `app.api.reports`** a propósito (ese
                      catálogo es siempre sin secretos, rol `viewer`,
                      cacheado en Redis) aunque la UI lo muestre dentro de
                      la página Reportes. Puede tardar varios minutos con
                      miles de cuentas — el nginx del server tiene
                      `proxy_read_timeout` extendido a 600s para `/api/`.
                      **Probado contra Globex (2026-09-24):** el ZIP
                      abre correctamente con la contraseña del header.
                      Ver `docs/specs/done/account-credentials-backup.md`.
                      **`account.change.vault_only` / `account.change.next`:**
                      `POST .../accounts/{id}/change-in-vault` ("Change
                      credentials in the Vault" del PVWA —
                      `client.update_password_in_vault`,
                      `POST /API/Accounts/{id}/Password/Update`, nunca toca
                      el target) y `POST .../accounts/{id}/set-next-password`
                      ("Set next password" — `client.set_next_password`,
                      `POST /API/Accounts/{id}/SetNextPassword` con
                      `ChangeImmediately: false`, el CPM lo usa en su
                      próximo cambio automático). Distinto de
                      `account.change` (Fase 2, `operator+`, el CPM elige
                      un valor aleatorio): aquí el operador escribe la
                      contraseña, así que van con RBAC `tenant_admin+`
                      (mismo techo que `account.reveal`) — el valor nunca
                      aparece en diff/audit. Ver
                      `docs/specs/done/account-password-manual.md` (incluye cómo
                      se verificaron los endpoints exactos: docs.cyberark.com
                      bloquea el fetch automatizado, así que se confirmaron
                      con `Safe_Password_Reset.ps1` propio + el código
                      fuente del módulo open-source `psPAS`).
                      **`platform.psm.update`:** `PUT /tenants/{id}/
                      platforms/{platform_id}/psm` — reasigna el PSM de una
                      plataforma. El `apply` hace GET del objeto
                      `PrivilegedSessionManagement` completo -> muta sólo
                      `PSMServerId`/`PSMServerName` -> PUT -> relee y
                      compara con `app.domain.platforms.normalize_psm`; si
                      algo más cambió (bug conocido de CyberArk que borra
                      `PSMConnectors`/Connection Components al hacer PUT
                      parcial), revierte automáticamente con un segundo PUT
                      del objeto original, y si el rollback en sí falla,
                      audita `platform.psm.rollback_failed` con el objeto
                      original completo ANTES de responder el error. Mismo
                      RBAC `approver+` + confirmación reforzada (`confirm`
                      = `platform_id`) que el resto de Fase 3 — el mayor
                      blast radius de todos (afecta a TODAS las cuentas de
                      esa plataforma). Puerto de
                      `Platform_PSM_Migration.ps1` (ya probado en
                      producción). Ver `docs/specs/done/platform-psm-migration.md`.
                      **`platform.psm.update.bulk`** (2026-09-30, a pedido
                      de Alex — Globex va a parchear uno de sus dos PSM
                      y hay que migrar todas las plataformas que apuntan
                      ahí al otro): `_apply_platform_psm_update()` se
                      extrae del `apply` de arriba (mismo GET completo ->
                      mutar -> PUT -> verificar -> rollback automático),
                      compartida por el endpoint individual y por
                      `POST .../platforms/bulk-psm-update/preview` +
                      `POST .../platforms/bulk-psm-update`. Preview en
                      paralelo (sólo lecturas); ejecución **secuencial**
                      (no `asyncio.gather`, mismo motivo que
                      `account_bulk_move`: puede auditar+commitear un
                      `platform.psm.rollback_failed` por plataforma sobre
                      la misma `session`). Una plataforma que falla no
                      aborta el lote. Mismo RBAC `approver+` que el
                      individual (no sube a `platform_admin` — a
                      diferencia de `account.move.bulk`, aquí cada
                      plataforma ya lleva su propia verificación/rollback,
                      el lote no suma riesgo estructural nuevo). Sin
                      `Plan.confirm_phrase` (no aplica a N objetos):
                      confirmación manual, `confirm` = el `psm_server_id`
                      destino exacto. Ver
                      `docs/specs/done/platform-psm-bulk-migration.md`.
                      **`identity_user.lock`** (2026-09-15): `POST
                      /tenants/{id}/identity-users/{user_id}/lock` y
                      `.../unlock` — bloquear/desbloquear un usuario de
                      **Identity/SSO** (`UserMgmt/SetCloudLock`), distinto
                      de `user.activate` (Vault). Dos endpoints en vez de un
                      body `{lock: bool}`, mismo criterio que
                      `platform.activate`/`deactivate` (para que el
                      `<DryRunDialog>` genérico con `changes={}` funcione
                      sin cambios). RBAC `operator+`, sin confirmación
                      reforzada. Ver `docs/specs/done/identity-users.md`.
                      **Fase 4, `account.create.bulk`** (2026-09-15):
                      `POST /accounts/bulk-create/preview` +
                      `POST /accounts/bulk-create` (multipart, CSV) —
                      onboarding masivo. **No pasan por `writeop.
                      run_write`** (N filas con resultado mixto no encaja
                      con el modelo de un objeto) — replican a mano el
                      gating (reusa la feature `account.create`, `reason`
                      obligatoria para ejecutar) y auditan una sola vez
                      por lote. `app/domain/accounts.py` `parse_bulk_csv`
                      arma un `changes`-dict por fila (mismo shape que
                      `AccountCreateChanges`); resuelven safe/plataforma
                      únicas y crean las cuentas en paralelo
                      (`asyncio.gather`, deduplicado). v1 síncrono, sin
                      cola de jobs — tope `bulk_create_max_rows` (100)
                      antes de tocar CyberArk. Ver `docs/specs/
                      account-bulk-onboard.md`.
    search.py         GET /search/{accounts,safes,platforms,users,groups}?q= — busca
                      en los tenants accesibles en paralelo (client nuevo por
                      tenant, audita <recurso>.search por tenant, un tenant que
                      falla no rompe la búsqueda).              (rol viewer)
    system_health.py  (2026-09-17) `GET /system-health` — equivalente
                      cross-tenant de "System Health" del PVWA (que sólo
                      puede mostrar UN tenant). Fan-out con el mismo
                      aislamiento que `search.py` (`_snapshot_for_fanout`,
                      client nuevo por tenant, nunca lanza) + `GET
                      /tenants/{id}/system-health` (usa `tenant_client`,
                      sí levanta ante un tenant caído — mismo criterio que
                      el resto del proyecto). Ambos comparten
                      `_compute_snapshot(client)` y la cache key Redis
                      (`pam:system-health:{tenant_id}`,
                      `PAM_SYSTEM_HEALTH_CACHE_TTL`, propia, no atada al
                      caché del Dashboard). Cuentas gestionadas/sesiones
                      activas/conectadas-por-componente salen de
                      endpoints YA confirmados (`list_accounts`,
                      `live_sessions`, `component_details` vía
                      `analysis.analyze_components`) — a propósito NO usa
                      los campos de "Managed Accounts"/"Active Users" de
                      `ComponentsMonitoringSummary.Components` (no
                      confirmados). El único dato nuevo es el estado del
                      **Vault** (`client.components_monitoring_summary()`,
                      campos `Role`/`IP`/`IsLoggedOn` confirmados vía el
                      código fuente de `psPAS`, ignora entradas `DR`).
                      Auditado `system_health.view` por tenant, ok y error
                      (un tenant caído no rompe el fan-out). Ver
                      `docs/specs/done/system-health.md`.
    vendor_status.py  (2026-09-30) `GET /vendor-status/cyberark` — estado
                      público de status.cyberark.com (el FABRICANTE, no un
                      tenant de PAM Web Console): ayuda a distinguir "esto anda mal en
                      la config del cliente" de "CyberArk tiene una
                      incidencia real en su SaaS" antes de escalar un
                      ticket. Recurso GLOBAL (sin tenant_id, mismo patrón
                      que `knowledge_base.py`), sólo exige estar
                      autenticado (`current_operator`, sin RBAC adicional —
                      es información pública, sin exposición de datos de
                      PAM de ningún cliente). La consulta real vive en
                      `app/vendor_status.py` (`fetch_summary`, httpx puro,
                      sin secret store). Cacheado en Redis
                      (`PAM_VENDOR_STATUS_CACHE_TTL`, 300s), auditado
                      SIEMPRE (`vendor_status.view`, también en cache hit,
                      mismo criterio que `dashboard.view`).
    odoo_reports.py   `/odoo-reports` — informe mensual de tickets de
                      Odoo (Excel), segundo reporte que antes sólo salía
                      por CLI (`odoo_informe_mensual`). NO es por tenant
                      de CyberArk: clientes en `odoo_clients` (fila
                      especial `_default` = SLA por defecto), RBAC de
                      PLATAFORMA (`tenant_admin+` genera/lista,
                      `platform_admin` edita config). `POST
                      /monthly-tickets` valida y encola el job ARQ
                      `run_odoo_monthly_report` (`app/jobs/odoo_report.py`,
                      timeout 1800 s); `GET .../jobs/{id}` estado (sólo el
                      solicitante o `platform_admin`). El `.xlsx` se guarda
                      en `odoo_report_runs` (historial, retención
                      `PAM_ODOO_REPORT_RETENTION_MONTHS`=24, job diario
                      `purge_odoo_reports`); `GET /runs`, `GET /runs/{id}/
                      download` (auditado) y `DELETE /runs/{id}`
                      (`platform_admin`). Explorador de sólo lectura de
                      `odoo_ticket_summaries` (pestaña Tickets): `GET
                      /tickets` (búsqueda `ILIKE` en asunto y resumen,
                      filtro por cliente —clave por NOMBRE— y fecha de
                      cierre, paginado y ordenado en el servidor), `GET
                      /tickets/clients` y `GET /tickets/export` (CSV, tope
                      10.000 filas, auditado `report.odoo_tickets.export`).
                      Spec: `docs/specs/done/odoo-report-history.md`.
                      Auditado `report.odoo_tickets.generate` (en el job,
                      atribuido al operador real) y `odoo_client.upsert`/
                      `.delete`. Código en `app/odoo_report/`
                      (self-contained, como `app/itr/`): `odoo_client.py`
                      (JSON-RPC sólo lectura, httpx), `messages.py`
                      (limpieza de mensajes), `metrics.py` (periodos, SLA,
                      tendencia: funciones puras), `summaries.py` (OpenAI
                      vía httpx, respuesta JSON: `resumen` para el
                      cliente + `nota_interna` sobre la documentación,
                      que sólo sale en los avisos y el explorador, nunca
                      en el Excel), `store.py` (caché de resúmenes de
                      tickets cerrados en `odoo_ticket_summaries`; los que
                      tienen nota interna no se reutilizan), `builder.py` (openpyxl
                      sobre `plantilla_informe_mensual.xlsx`, generada con
                      `template_src/build_template.py`), `service.py`
                      (orquestación). Credenciales: entradas `odoo` y
                      `openai` del secret store (`manage.py set-secret`).
                      Spec: `docs/specs/done/odoo-monthly-report.md`.
    itr.py            `POST /tenants/{id}/reports/itr/export` — el reporte
                      ITR mensual (antes sólo por CLI vía
                      `Telemetry-Reporter`), generado desde Reportes.
                      `tenant_admin+`, `reason` opcional; sin caché por
                      default (ver `use_cache` más abajo).
                      Orquesta el fetch (Accounts/Platforms
                      imprescindibles, el resto degrada) y llama a
                      `app.itr.report_builder.build_html_report` (en un
                      hilo, `asyncio.to_thread`). Auditado
                      `report.itr.generate`. `include_sessions` (opt-in,
                      2026-09-18) suma `_all_account_activities` — 1
                      request por cuenta. `GET/POST /itr/infra-files` +
                      `DELETE .../{file_id}` (mismo RBAC) gestionan los
                      `HealthCheck_*.json` (`ItrInfraFile`) que alimentan
                      la pestaña Infraestructura vía
                      `app.itr.infra_data.load_infra_data`.
                      **(2026-09-18)** `excluded_tabs` (ids de
                      `report_builder.TAB_ORDER`, 422 si no existen) +
                      `use_cache` (Redis, `PAM_ITR_CACHE_TTL`, clave
                      separada por `include_sessions` — opt-in, sólo para
                      testear cambios al reporte, primera excepción real
                      al criterio de `app.core.cache` de nunca guardar
                      objetos de cuentas). **(2026-09-29, adenda a la
                      spec)** fix de header por cliente, alcance chico a
                      propósito (Alex): Acme/Hooli traen un logo con
                      fondo sólido propio que se veía con un borde blanco
                      bajo el estilo base — se portó sólo ESE override
                      (`app/itr/clientes/<tenant_id>/templates/partials/
                      _header.html.j2`) vía el `ChoiceLoader` que
                      `report_builder._make_jinja_env` ya traía sin usar;
                      `report_builder.client_templates_dir_for(tenant_id)`
                      resuelve la carpeta (mismo `id` que el tenant en
                      PAM Web Console, sin mapeo aparte). **A propósito NO se portó**
                      el layout completo de Initech ("dashboard
                      jerarquizado", que sí existe en el repo de ITR): el
                      reporte de un tenant generado desde PAM Web Console tiene que
                      salir tan completo como el de cualquier otro (mismas
                      10 pestañas, layout genérico) — para sacar una
                      pestaña puntual ya existe `excluded_tabs`, no un
                      template por cliente que reorganiza dónde vive cada
                      dato. Ver `docs/specs/done/itr-report.md`.
    approvals.py      (2026-09-28) `GET /approvals?status=pending|all`,
                      `GET /approvals/count` (badge), `GET /approvals/{id}`,
                      `POST .../reject` (otro operador, motivo) y
                      `.../cancel` (sólo el solicitante). Aprobar NO vive
                      aquí: es re-enviar el request original con
                      `X-PAM-Approval-Id`. Ver `docs/specs/done/dual-approval.md`.
    audit.py          **(2026-09-29, Tanda 1 de docs/specs/done/audit-page.md)**
                      `GET /audit` oculta por defecto las lecturas (`kind ==
                      "consulta"` y `result == "ok"`, calculado en Python por
                      `app.core.audit_catalog.classify()` sobre las acciones
                      DISTINCT presentes — sin migración, no hay columna
                      propia) — `include_reads=true` las muestra. Filtros:
                      `tenant_id`, `target`, `action` (repetible, como
                      `result`), `category` (`audit_catalog.CATEGORIES`),
                      `operator`, `since`/`until`, `result` (repetible),
                      `include_dry_run`. Paginado por cursor `before_id` (no
                      offset: la tabla es append-only e `id` es monótono),
                      `limit` 1–200 (default 100). Responde `{items,
                      next_before_id}` — **cambio de contrato** respecto a
                      la lista simple de antes. Cada fila suma `kind`/
                      `category`/`label`/`target_label`/`request_id`
                      (calculados al serializar, `_row()`; `label()` y
                      `_target_label()` son Tanda 2). `request_id=` (Tanda
                      2, R8 "ver todo el mismo request") filtra por ese
                      request y de paso ignora el filtro de ruido de
                      Tanda 1 (`include_reads`/`include_dry_run` forzados a
                      `true`) — para ver TODO lo que pasó en ese request,
                      incluida una lectura que lo disparó o un dry-run
                      previo.
                      `GET /audit/summary?tenant_id=&since=&until=` —
                      conteos de eventos sensibles del período (24h
                      default): contraseñas reveladas, grabaciones
                      descargadas, backups de credenciales accedidos,
                      accesos denegados, errores, rollbacks fallidos,
                      logins fallidos y aprobaciones pendientes (única
                      cifra que sale de `ApprovalRequest`, no de
                      `audit_log`). `GET /audit/operators` — operadores
                      DISTINCT en el alcance, para el filtro.
                      **(Tanda 3, R10)** `GET /audit/export?format=csv|
                      json&…` — mismos filtros que `GET /audit` (factoreados
                      en `_filtered_stmt()`, que ahora comparten `recent()`
                      y este endpoint), sin paginar, tope `_EXPORT_CAP`
                      (50.000). El CSV arranca con dos filas de metadata
                      (integridad de la cadena + rango de `id` exportado,
                      `_export_csv_meta()`) antes del header real; el JSON
                      lleva el mismo resumen en `meta`. Audita
                      `audit.export` con los filtros aplicados en el
                      `detail`. **(Tanda 3, R11)** `GET /audit/verify`
                      suma `checked`/`first_id`/`last_id`/`verified_at` a
                      `intact`/`first_broken_id` (`ChainVerification`, ver
                      `app/core/audit.py` arriba); sin cambios de RBAC.
                      `GET /tenants/{id}/audit` — rastro de un tenant
                      puntual, **sin cambios de contrato** (sigue siendo
                      una lista simple; lo consume
                      `AccountDetailPanel.tsx`), aunque ahora también suma
                      `kind`/`category` a cada fila (mismo `_row()`
                      compartido, compatible hacia atrás).
                                              (require_tenant_access viewer)
```
