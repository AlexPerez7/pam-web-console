# Arquitectura de PAM Web Console — Backend e infraestructura (4/5)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
  app/analysis.py     funciones puras analyze_* (portadas de analysis.py de
                      ITR): métricas de accounts/safes/platforms, compliance
                      breakdown, errores de CPM, salud de componentes.
                      **`compliance_breakdown`** no es sólo el
                      `savedFilter=PolicyFailures` nativo de CyberArk —
                      resta también `disabled_stale` (de
                      `analyze_accounts`: gestión automática deshabilitada
                      + más de `Tenant.compliance_stale_days` sin rotar, o
                      nunca rotada — default 30, ajustable por tenant vía
                      `PUT /tenants/{id}/compliance-settings`), porque
                      CyberArk no cuenta esas cuentas como fallo de
                      política (sin gestión activa no hay política que
                      incumplir) aunque lleven años sin rotar — criterio
                      propio de PAM Web Console, no heredado 1:1 del PVWA.
                      **(2026-09-17)** el umbral ya no es siempre el
                      parejo del tenant: `platform_policy_days(platforms)`
                      arma `{platform_id: requirePasswordChangeEveryXDays}`
                      desde `GET /API/Platforms` (campo sin confirmar
                      contra un tenant real todavía) y se usa en su lugar
                      cuando la plataforma tiene rotación periódica
                      activa. `compliance_breakdown` ahora recibe la
                      lista de `accounts` + `policy_failure_ids` (un
                      `set`, no un conteo) y calcula la unión real cuenta
                      por cuenta — ya no aproxima sumando conteos que
                      pueden solaparse. Nueva categoría `active_overdue`
                      (gestión ACTIVA pero igual vencida) + función
                      `account_compliance()` para una cuenta puntual
                      (misma lógica, la usa `app/api/compliance.py`). Ver
                      "Estado actual" más abajo.
  app/itr/            paquete NUEVO (2026-09-17) para el reporte ITR —
                      `analysis.py` + `report_builder.py` +
                      `templates/*.j2` + `logos/` portados CASI VERBATIM
                      de `Telemetry-Reporter`, self-contained,
                      **sin** importar nada de `app.analysis` (que
                      divergió demasiado para reusarlo — ver "Estado
                      actual"). Único cambio real:
                      `build_html_report(..., output_path=None)` devuelve
                      el HTML como `str` si no se le pasa una ruta (PAM Web Console
                      lo sirve como `Response`, no escribe un archivo).
                      `infra_data.py` (2026-09-18, mismo criterio, copiado
                      tal cual) — `load_infra_data(dir)` parsea los
                      `HealthCheck_*.json` de una CARPETA, sin cambios.
                      Usado sólo por `app/api/itr.py`. Excluido de
                      `mypy` (`pyproject.toml`, `ignore_errors` — código
                      vendorizado sin type hints).
  app/reports/        sección de Reportes (port de los scripts de
                      PowerShell-Scripts). base.py (Report / ReportResult
                      / REGISTRY); un módulo por reporte con su `compute_*`
                      puro + `run()`. `Report.category` (2026-09-22) agrupa
                      el catálogo en el picker del frontend — Cuentas/Safes/
                      Identity y Licencias/Infraestructura, sin valor cae a
                      "Otros" en `catalog()`. `_identity.py`: helpers de
                      Redrock (parse_redrock_epoch / days_since /
                      source_label, ver `license_candidates.py` más abajo).
                      Batch 1: safe_duplicates, safe_permissions,
                      account_inventory. Batch 2: psm_balance
                      (list_psm_servers). Batch 3: license_candidates
                      (Identity Redrock, client.redrock_query) —
                      `identity_user_activity` (mismo batch) se dio de baja
                      el 2026-09-22, fusionado dentro de
                      `license_candidates`. **Batch 4** (2026-09-24):
                      `target_inactivity.py`/`account_activity.py`,
                      `heavy=True` — corren como job ARQ
                      (`app.jobs.reports.run_heavy_report`, genérico, ver
                      `app/jobs/` más abajo), no síncronos. `_activities.py`
                      nuevo: `all_account_activities(client, accounts)`
                      compartida por los tres reportes `heavy` (1 `GET
                      .../Activities` por cuenta, en paralelo, una que
                      falla queda en `None` sin abortar el resto).
                      `account_inventory.py` gana `report_full`
                      (`account-inventory-full`, `heavy=True`, mismo día)
                      — reusa `compute_account_inventory` y le suma
                      último acceso + falla de cambio/verificación con
                      motivo real, acercándolo al reporte nativo del
                      PVWA que no se puede llamar directo (ver
                      `docs/specs/done/batch4-reports.md`).
                      **`non_rotating_accounts.py`** (2026-09-28, a pedido
                      de un cliente, `docs/specs/done/non-rotating-accounts.md`)
                      — cuentas que no rotan (error del CPM, PolicyFailures,
                      vencidas según `analysis.account_compliance`, gestión
                      deshabilitada, bloqueadas), con todos sus motivos y el
                      último error real del CPM (`last_cpm_failure`, extraída
                      de `account_inventory.py` y compartida). `heavy=True`,
                      pero `Activities` sólo se consulta para las filas con
                      falla del CPM. Excluir incluye "Cuentas internas de
                      CyberArk" (`is_cyberark_internal`: usuarios de
                      componentes como `PluginManagerUser`/`PSMConnect`/
                      `PSMAdminConnect`/`PSMApp_*`, o safes internos del
                      producto). Estrena el tipo de parámetro
                      `multiselect` (`Param.option_labels`, valores separados
                      por comas, `base.multi_values`) y `Report.tenant_params`
                      (configuración del tenant, ej. `compliance_stale_days`,
                      que se suma a los params sólo al llamar a `run()`, en
                      `_compute` y en el job; nunca en la cache key).
                      **`rotation_failures_by_system.py`** (2026-10-07, a
                      pedido de un cliente,
                      `docs/specs/done/rotation-failures-by-system.md`) — cuentas
                      con error del CPM, deshabilitadas por el CPM o
                      gestionadas y vencidas, agrupadas por `systemType` de
                      su plataforma, con el resumen por sistema (total,
                      con problemas, %) en `meta.by_system`. Reusa los
                      helpers de `non_rotating_accounts.py`. Primer reporte
                      con Excel propio: `Report.xlsx` (resultado serializado
                      + nombre del cliente -> bytes) habilita
                      `format=xlsx` en el export genérico (`Report.formats`
                      viaja en el catálogo); el Excel (Portada + una pestaña
                      por sistema) lo arma **`xlsx.py`** con openpyxl, a
                      partir del resultado cacheado del job.
                      **`user_access.py`** (2026-09-28, pedido de Globex,
                      `docs/specs/done/user-access-report.md`) — safes de un
                      usuario (directo, por rol de Identity o por grupo del
                      Vault) + las cuentas (targets) de cada uno. Roles vía
                      `client.identity_find_user`/`identity_user_roles`
                      (`UserMgmt/GetUsersRolesAndAdministrativeRights`, sin
                      confirmar contra un tenant real); si fallan, degrada a
                      directo + grupos con un `aviso` en la meta.
                      `license_candidates.py` (2026-09-22, fast-follow de
                      Alero) — `enrich_ext_users_with_alero()`
                      (pura)/`enrich_with_alero()` (I/O, abre un
                      `AleroClient`): las filas `ExtUser` (vendors de
                      Remote Access) reemplazan el `lastLogin`/status/
                      candidato que traían de Identity (no confiable para
                      estas cuentas) por datos reales de Alero, si el
                      tenant lo tiene configurado — disparado desde
                      `app.api.reports._compute()`, no desde `report.run()`
                      (que sólo recibe un `CyberArkClient`, Alero es una
                      API separada). Ver `docs/specs/done/alero-vendors.md`.
                      Gana también `origen` ("Origen": AD/Entra ID/
                      Federated/CyberArk, vía `app.reports._identity.
                      source_label` — mismo `KNOWN_SOURCE_DS_CODES` que
                      `app.itr.analysis`, sin importar de ahí a propósito,
                      vendorizado) y `gruposVault` ("Grupos (Vault)",
                      `groupsMembership` de `client.list_users()`) — dos
                      columnas que tenía `License_Candidates_Report.ps1`
                      y el port a PAM Web Console nunca incluyó, sin relación con
                      Alero (aplican también a las filas `EPVUser`).
                      **Fusión con `identity-user-activity` (2026-09-22,
                      mismo día)** — a pedido de Alex, que notó que los dos
                      reportes de "Identity y Licencias" mostraban
                      prácticamente lo mismo. Se da de baja
                      `identity_user_activity.py` (sacado de `REGISTRY`) y
                      `license_candidates` absorbe su alcance completo: ya
                      no filtra por `userType` (antes sólo EPVUser/ExtUser,
                      ahora TODOS los usuarios de Vault+Identity, con
                      `licenseType = "Sin licencia"` para el resto), suma
                      `displayName`/`email` al `SELECT` de Identity (tabla
                      `Users`, que ya era superset de la `User` que usaba
                      el reporte dado de baja), y `candidato` ahora también
                      considera el status de Identity (disabled/suspended/
                      locked/deactivated vía `_identity.INACTIVE_STATUS`),
                      no sólo los días sin login. `meta` cambia
                      `usuarios_con_licencia` por `usuarios_totales` +
                      `con_licencia` (conteo separado, sólo EPVUser/
                      ExtUser). Ver el docstring del módulo y
                      `docs/specs/done/reportes.md`.
  app/domain/         lógica de negocio pura de las escrituras (Fase 2).
    accounts.py         build_account_plan (editar metadata -> JSON Patch +
                        diff) · plan_cpm(action) (change/verify/reconcile ->
                        Plan.effect + warnings según el estado de la cuenta) ·
                        plan_account_link / account_link_body (vincular una
                        cuenta como logon [índice 1] / reconcile [índice 3]) ·
                        build_account_create_body / plan_account_create (alta
                        de cuenta — safeName/platformId/userName/address +
                        properties libres + secretManagement/
                        remoteMachinesAccess si vienen; el secreto sólo pasa
                        por build_account_create_body, nunca por el diff).
                        **Fase 3:** build_account_delete_plan (diff = la
                        cuenta completa from->None, confirm_phrase = name) ·
                        account_restore_changes (arma un `changes`
                        compatible con plan_account_create/
                        build_account_create_body a partir del
                        `metadata_json` de un AccountBackup + su secreto ya
                        descifrado — el restore reusa tal cual la
                        maquinaria de account.create) ·
                        plan_password_vault_only / plan_password_set_next
                        (diff siempre "(definida)", nunca el valor real —
                        el operador fija la contraseña a mano, no el CPM).
    safe_permissions.py catálogo canónico de flags de `permissions` de safe
                        (PERMISSION_KEYS — lo importa el reporte), agrupación
                        para la UI (PERMISSION_GROUPS), presets de onboarding
                        (PRESETS) + resolve_permissions/granted_keys.
    safes.py            build_safe_member_plan (agregar miembro -> Plan.effect
                        + diff "de alta" + warnings) · safe_member_body (form
                        -> cuerpo de AddSafeMember) · suggest_safe_defaults
                        (CPM y retención más frecuentes entre las safes
                        existentes) · build_safe_create_body /
                        plan_safe_create (alta de safe). **Fase 3:**
                        find_member (busca por nombre, case-insensitive,
                        en la lista de `client.safe_members`) ·
                        build_safe_member_update_plan / build_safe_member_
                        remove_plan (reciben `current={"member": {...}}` ya
                        resuelto por el `fetch` del endpoint — el 404 de
                        "no es miembro" se levanta ahí, no aquí, para que
                        `run_write` lo mapee bien) · safe_member_update_body
                        · direct_memberships / build_member_copy_row /
                        copy_member_changes (copiar membresías, 2026-12)
                        · list_cpm_names (CPMs distintos entre las safes
                        existentes, para `/cpm-names`) · build_safe_update_plan
                        / safe_update_body (editar description/managingCPM/
                        retención/OLAC; `safe_update_body` parte del objeto
                        completo — la API real de Update Safe no acepta un
                        patch parcial) · build_safe_delete_plan (`current` =
                        {"safe": {...}} ya validada vacía por el `fetch` del
                        endpoint; diff = la safe from->None, confirm_phrase
                        = safeName).
    users.py            plan_user_activate (reactivar usuario suspendido ->
                        Plan.effect + warnings según suspended/enableUser).
    identity_users.py   (2026-09-15) `plan_identity_user_lock(target_lock)`
                        — factory igual a `plan_platform_activation`: dos
                        endpoints (`/lock`, `/unlock`) comparten la misma
                        lógica con `target_lock` fijo. `current` =
                        `{"locked": bool, "username": str}`.
    discovery.py         (2026-09-22) planes de `discovered_account.*`
                        (onboard/ignore/restore/delete) — `Plan.effect`
                        sin diff, mismo patrón que `plan_cpm`.
                        `plan_discovered_account_onboard` nunca lee
                        `changes["secret"]`, no llega al diff/audit. Ver
                        `app/api/discovery.py` y
                        `docs/specs/done/discovery.md`.
    member_search.py    merge_member_candidates (combina usuarios/grupos del
                        Vault + usuarios de Identity, dedup, alreadyMember) +
                        sanitize_search_term / redrock_user_search_sql.
    platforms.py        find_target_platform (resuelve PlatformID string ->
                        objeto con el ID numérico de "Get target
                        platforms") · normalize_psm (anula PSMServerId/
                        PSMServerName para detectar si algo más cambió) ·
                        plan_platform_psm(platform_id) (factory de
                        build_plan, mismo patrón que plan_cpm).
    alerts.py            (2026-09-30) `component_down_problems(tenant_id,
                        tenant_name, snapshot)` / `approval_pending_problems
                        (pending, stale_after, now)` — reglas de alerta de
                        Fase 5, puras (sin I/O, sin DB), devuelven
                        `list[Problem]` (dataclass rule/tenant_id/target/
                        summary/detail). Las evalúa `app/jobs/alerts.py`.
                        Ver docs/specs/done/alert-rules.md.
                        (2026-11-19) `license_expiring_problems(tenants, now,
                        warn_days)`: licencia por vencer a 30/15 días y
                        vencida (etapa 0), ignora fechas < año 2000 (la
                        licencia del lab sale 1963); `worsened` trata el
                        cambio de etapa como empeorar.
                        (2026-12-01) `tls_cert_expiring_problems(not_after, now)`:
                        el certificado TLS de PAM Web Console (`fullchain.pem` montado
                        en el worker, `tls_cert_file`) vence en 60/30/15
                        días o ya venció; sin tenant, no apagable desde la UI.
  app/vendor_status.py  (2026-09-30) `fetch_summary()` — estado público de
                      status.cyberark.com (SorryApp, API v1, sin auth —
                      **no** es Statuspage.io, asunción inicial descartada
                      al confirmar que `/api/v2/summary.json` da 404). Trae
                      en paralelo `/api/v1/status` + `/api/v1/components?
                      filter[parent_id_null]=true` (sólo los 13 productos
                      de nivel raíz, no los 349 con subcomponentes por
                      región) + `/api/v1/notices?filter[timeline_state_eq]
                      =current|future`. Nada que ver con ningún `Tenant` de
                      PAM Web Console — sin secret store, sin `CyberArkClient`. Usado
                      por `app/api/vendor_status.py`.
  seed/tenants.json   registro de tenants (URLs + secret_ref, CERO credenciales)
  alembic/versions/   0001 (tablas) · 0002 (trigger anti UPDATE/DELETE en
                      audit_log) · 0003 (operators.must_change_password) ·
                      0004 (role_assignments) · 0005 (account_backups) ·
                      0006 (platform_backups) · 0007 (campaigns/
                      campaign_accounts) · 0008 (knowledge_base, GLOBAL sin
                      tenant_id) · 0009 (account_snapshots) · 0010
                      (tenants.compliance_stale_days, default 30) · 0011
                      (tenants.client_logo/client_logo_content_type) ·
                      0012 (itr_infra_files) · 0013 (tenants.alero_tenant_id) ·
                      0014 (drop tenants.enabled_features) · 0015
                      (operators.token_version) · 0016 (refresh_tokens +
                      operators.totp_last_step) · 0017
                      (approval_requests) · 0018 (compliance_exemptions) ·
                      0019 (alert_states)
  app/main.py         create_app() + middleware request_context (request-id:
                      genera/propaga X-Request-ID, línea de acceso pam.access).
  app/core/vault_license.py  (2026-11-19) `generate_temp_password`,
                      `parse_expiration` (dd-MM-yyyy en la máquina del
                      helper; dmy/mdy) y `parse_get_license_output` (salida
                      de `VaultOperationsTester.exe GetLicense`).
  app/core/license_refresh.py  (2026-11-19) lectura de la expiración desde el
                      Vault, sólo lab: `fetch_vault_license` (busca y resetea
                      `installeruser` en Identity, ejecuta el helper por
                      asyncssh con clave de comando forzado del secret store
                      `license_helper`), `store_license`,
                      `set_manual_expiration` y `clear_expiration`. Campos
                      `license_*` en `Tenant` (migraciones 0036, 0037:
                      `license_source` = `vault` | `manual`). Helper Windows
                      en `infra/windows/`; runbook
                      `docs/runbooks/helper-licencia-vault.md`.
  app/api/tenants.py  (2026-11-19) `GET /{id}/license`, `POST
                      /{id}/license/refresh` (sólo helper), `PUT|DELETE
                      /{id}/license/expiration` (`tenant_admin+`, auditados:
                      `license.vault.refresh`, `license.expiration.set|clear`).
  app/reports/license_capacity.py, user_login_activity.py  (2026-11-19)
                      reportes `license-capacity` y `user-login-activity`.
  app/itr/            el vencimiento (`license_expiry_view`) se muestra en una
                      sección propia de la pestaña Usuarios, en el resumen y
                      como hallazgo si faltan <= 30 días.
  frontend: `components/AppShell.tsx` (Reporte ITR e Informe de tickets como
                      entradas del espacio Reportes) y `pages/Reports.tsx`
                      (pestañas por categoría del catálogo).
  app/jobs/           (2026-09-22) Jobs programados — worker ARQ, primer
                      código de PAM Web Console que corre fuera de un
                      request/response de FastAPI. `worker.py`:
                      `WorkerSettings` (`functions`/`cron_jobs` —
                      convención propia de arq, se leen de la CLASE, no
                      de una instancia — `redis_settings` desde
                      `PAM_REDIS_URL`, `on_startup` llama a
                      `configure_logging()` igual que `app/main.py`).
                      `inventory.py`: `sync_all_tenants_accounts` (cron
                      nocturno, hora configurable por
                      `PAM_INVENTORY_SYNC_CRON_HOUR`, default 2) — recorre
                      los tenants Privilege Cloud habilitados y reusa
                      `inventory_sync.sync_accounts` (la misma función
                      del sync on-demand con TTL de la grilla de
                      Cuentas), sin reimplementar nada. No usa
                      `tenant_client` (levanta `HTTPException`, pensado
                      para un request real) — arma el cliente a mano,
                      mismo patrón que `search.py`/`system_health.py`: un
                      tenant que falla (secret store caído, auth
                      rechazada, CyberArk caído) se audita como error y
                      NO aborta el resto. **Primer job de PAM Web Console auditado
                      sin un operador humano real detrás** —
                      `operator="system"`/`role="system"` (convención
                      nueva, `AuditLog.operator`/`.role` son strings
                      libres sin FK). Corre en un contenedor `worker`
                      propio (mismo `Dockerfile`/imagen que `api`,
                      `command: arq app.jobs.worker.WorkerSettings`) — ver
                      `docker-compose.yml` más abajo. Ver
                      `docs/specs/done/jobs-programados.md`.
                      `reports.py` (2026-09-24): `run_heavy_report` —
                      job **on-demand** (no cron), encolado desde
                      `POST /tenants/{id}/reports/{name}/run-job`
                      (`app.core.arq.get_arq_pool`). Genérico: busca el
                      `Report` en `REGISTRY` y llama a `report.run()` tal
                      cual, sirve para cualquier reporte `heavy=True` sin
                      tocar el worker de nuevo. A diferencia del cron de
                      inventario, se atribuye al operador real que lo
                      pidió (pasado explícito al encolar, no
                      `Depends(current_operator)` — el job corre en el
                      worker, no en un request). `timeout=900` en
                      `WorkerSettings.functions` (el default de arq,
                      300s, no alcanza con miles de cuentas). Ver
                      `docs/specs/done/batch4-reports.md`.
                      `alerts.py` (2026-09-30): `check_alert_rules` —
                      cron cada `PAM_ALERTS_CHECK_INTERVAL_MINUTES`
                      (default 15, `WorkerSettings.cron_jobs` con
                      `minute={0,15,30,45}`, arq no tiene un "cada N
                      minutos" nativo). Evalúa dos reglas puras
                      (`app/domain/alerts.py`): `component_down` (reusa
                      `app.api.system_health._compute_snapshot`, mismo
                      cálculo que System Health, arma el cliente a mano
                      por tenant igual que `inventory.py`) y
                      `approval_pending` (`ApprovalRequest.status=
                      "pending"` hace más de `PAM_ALERTS_APPROVAL_STALE_HOURS`).
                      `_sync_rule()` cruza los problemas activos contra
                      `AlertState` (modelo nuevo, migración `0019`) para
                      abrir/recordar (cada `PAM_ALERTS_RENOTIFY_AFTER_HOURS`,
                      no en cada corrida)/resolver, notificando por
                      `app/core/notify.py` (canal v1: email SMTP,
                      stdlib, diseñado plugeable para sumar Slack/Teams
                      después) y auditando (`alert.rule.opened`/
                      `.renotified`/`.resolved`, `operator="system"`,
                      mismo criterio que `account.sync`). Sin
                      `PAM_ALERTS_SMTP_HOST` (default, el MSP no
                      tiene SMTP cargado todavía), sigue evaluando/
                      auditando, sólo no manda el mail. Ver
                      `docs/specs/done/alert-rules.md`.
                      `component_down` descarta instancias fantasma
                      (desconectadas sin conexión ni login en
                      `PAM_ALERTS_STALE_INSTANCE_DAYS`); la última vez
                      que PAM Web Console vio conectada cada instancia vive en
                      `ComponentInstanceSeen` (migración `0028`, req. 8
                      de `docs/specs/done/alert-delivery.md`).
```
