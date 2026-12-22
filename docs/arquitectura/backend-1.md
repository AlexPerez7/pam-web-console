# Arquitectura de PAM Web Console — Backend e infraestructura (1/5)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
backend/  FastAPI async + SQLAlchemy 2 async + Alembic + httpx
  app/main.py        crea la app, incluye routers
  app/config.py      pydantic-settings, prefijo PAM_ (db_url, redis_url,
                     secret_key, cyberark_max_concurrency, secrets_file,
                     secrets_age_key)
  app/db.py          engine + AsyncSession (get_session = dep de FastAPI)
  app/models/        Tenant, Operator, RoleAssignment, AuditLog, AccountBackup,
                     PlatformBackup, Campaign/CampaignAccount, KbArticle,
                     AccountSnapshot, ItrInfraFile, RefreshToken,
                     ApprovalRequest, AlertState, ComponentInstanceSeen
                     (+ Base, Mixin). Tenant
                     gana `alero_tenant_id` (2026-09-21, migración `0013`)
                     — id público del tenant de Remote Access (va en claro
                     en el JWT, no es secreto), nulo = el cliente no tiene
                     Alero configurado, gatea el espacio de nav.
  app/alero/         (2026-09-21) `AleroClient` — CyberArk Remote Access
                     (Alero), acceso remoto de terceros/proveedores.
                     **API separada** de Privilege Cloud/Identity
                     (`api.alero.io`), con su propio modelo de auth
                     (Private Key JWT / RFC 7523 contra un Service Account
                     por tenant) — no reusa nada de `app.cyberark`, ni su
                     jerarquía de errores (`AleroError`/`AleroAuthError`/
                     `AleroNotFound`, propia). Puerto directo de
                     `Alero-ApiClient.ps1` (`Telemetry-Reporter`,
                     que ya había resuelto el modelo de auth contra un
                     tenant real) — en Python no hace falta parsear el PEM
                     a mano, `cryptography` (dependencia de PyJWT para
                     RS256) lo importa directo. `list_vendors`/
                     `get_vendor_detail`/`list_users`/`get_user_detail`/
                     `list_groups`/`list_sites`/`list_site_applications`/
                     `list_activities`, todos paginados (`limit` capeado
                     en 100 por la API salvo `activities`, 500).
                     `get_vendor_last_login` (2026-09-22, fast-follow) —
                     login real de UN vendor, troceando `activities` en
                     ventanas de 30 días con corte temprano (ver "Estado
                     actual"). Ver `docs/specs/done/alero-vendors.md`.
  app/cyberark/      cliente async (portado de cyberark_api.py de ITR)
    auth.py            ISPSSAuth (OAuth2, header Bearer, expone
                       identity_tenant_url) / SelfHostedAuth (logon, token
                       crudo). login/refresh/logout(client).
    client.py          CyberArkClient: _request con retry (429/5xx) +
                       re-auth (401) + semáforo de concurrencia; get_all
                       (paginación offset/limit); list_accounts/safes/
                       platforms/users/psm_servers/server_info;
                       redrock_query(script) (POST {identity}/Redrock/query,
                       sólo SELECT); get_identity_users_full() (paginado
                       LIMIT/OFFSET, tabla `Users` completa — más campos
                       que `GET /identity-users`, para el reporte ITR).
                       get_license_report/list_connectors/
                       list_sia_connectors/get_all_sia_connector_details
                       (Licencias/Connector Management/SIA — dominios
                       propios, mismo bearer token, alimentan sólo el
                       reporte ITR). build_client(tenant, secret).
    errors.py          CyberArkError y subtipos (NotFound/Forbidden/Conflict/
                       RateLimited/UpstreamError).
  app/core/
    audit.py          record() / verify_chain() — hash encadenado sha256.
                       record() toma el request_id del ContextVar si no se
                       le pasa uno. `verify_chain()` devuelve
                       `ChainVerification` (2026-09-29, Tanda 3 de
                       docs/specs/done/audit-page.md — antes una tupla
                       `(ok, broken_id)`): suma `checked`/`first_id`/
                       `last_id` (R11), sin cambiar cómo se calcula el
                       hash. `manage.py verify-audit` y los tests se
                       actualizaron al nuevo tipo.
    audit_catalog.py   (2026-09-29) `classify(action) -> kind` (consulta/
                       cambio/sensible/acceso) + `category(action) -> str`
                       (las 10 categorías del filtro de `/audit`) +
                       `label(action) -> str` (Tanda 2, R6 — traducción al
                       español; sin entrada explícita muestra el código
                       tal cual, nunca "undefined"; `report.{name}`
                       dinámico cae en un genérico "Corrió el reporte
                       '{name}'"). Todo puro, sin I/O. `KNOWN_ACTIONS` es
                       el registro de toda `action` que existe hoy en el
                       código — `test_audit_catalog.py` escanea el código
                       fuente y falla si aparece una `action` nueva sin
                       sumarla aquí (y sin traducirla en `_LABELS`, salvo
                       las `report.*` dinámicas), para que no quede mal
                       clasificada/sin traducir en silencio (una acción no
                       listada usa el default seguro: `classify` ->
                       `"cambio"`, `category` -> `"Administración"`). Ver
                       docs/specs/done/audit-page.md.
    context.py        request_id_var (ContextVar) + current_request_id().
    logging.py        configure_logging(): un handler en el root, formato
                       JSON o consola (PAM_LOG_FORMAT auto|json|console),
                       RequestIdFilter, alinea uvicorn. Se llama en el
                       lifespan.
    secrets.py        get_secret(ref) — descifra secrets/secrets.age con
                       el binario `age` (subprocess). available() para /health.
    cache.py          get_json/set_json sobre Redis (redis.asyncio), tolerante
                       a Redis caído. Sólo métricas agregadas, TTL corto —
                       excepto la caché opt-in de `app.api.itr`
                       (2026-09-18), que SÍ guarda metadata cruda de
                       cuentas (nunca secretos) para testear cambios al
                       reporte ITR sin repegarle a CyberArk.
    arq.py            (2026-09-24) `get_arq_pool()` — pool ARQ lazy-singleton
                       para encolar jobs on-demand desde la API (Batch 4 de
                       Reportes), mismo patrón que `cache.py`. Distinto del
                       pool que usa el propio worker (arq lo arma solo desde
                       `WorkerSettings.redis_settings`).
    csv_export.py     to_csv(rows, columns) + helpers (dotted / epoch_iso /
                       flag). Lo usa app/api/exports.py.
    writeop.py        run_write(): motor común de las escrituras de Fase 2 y
                       Fase 3 — reason obligatoria (el gating por rol ya lo
                       resolvió la dependencia del endpoint antes de llegar
                       aquí; run_write no vuelve a chequearlo),
                       rate-limit (Redis), circuit breaker, dry-run+diff,
                       ejecución, audit con before/after. Cada op le pasa
                       fetch/build_plan/apply. Dataclass Plan
                       (`confirm_phrase`: Fase 3 — si no es `None`, ejecutar
                       exige que el `confirm` del body lo iguale
                       exactamente; se valida antes de tocar CyberArk;
                       `None` en las 7 ops de Fase 2, sin cambios).
                       Con `confirm_phrase` y un operador que no es
                       `platform_admin`, en vez de ejecutar crea una
                       `ApprovalRequest` (ver `approvals.py` abajo); con el
                       header `X-PAM-Approval-Id` ejecuta como aprobación
                       si el plan recalculado coincide.
    approvals.py      (2026-09-28) aprobación de un segundo operador:
                       `requires_approval`, `create_request`,
                       `load_for_execution` (otro operador, `approver+`,
                       mismo método/path/feature/target/`changes`),
                       `plan_digest`. Ver `docs/specs/done/dual-approval.md`.
    backups.py        Fase 3, `account.delete`: encrypt_secret/decrypt_secret
                       (binario `age`, keypair PROPIO — PAM_BACKUPS_AGE_KEY/
                       _RECIPIENT — separado del secret store de tenants) +
                       save_account_backup (cifra y COMMITEA su propia fila
                       ANTES de que el endpoint borre en CyberArk; si el
                       borrado falla después, el backup igual queda) +
                       list_backups/get_backup (scopeados por tenant_id).
    notify.py          (2026-09-30) `send(subject, body)` — canal de
                       notificaciones de las reglas de alerta (Fase 5).
                       Hoy sólo email (SMTP, `smtplib` stdlib, sin
                       dependencia nueva) — nunca lanza (un fallo de
                       envío se loguea y sigue, mismo criterio que
                       `cache.py` ante Redis caído). Sin
                       `PAM_ALERTS_SMTP_HOST`, no hace nada salvo
                       loguear. Diseñado plugeable para sumar Slack/
                       Teams después sin tocar `app/jobs/alerts.py`. Ver
                       docs/specs/done/alert-rules.md.
    seed.py           upsert idempotente desde seed/tenants.json.
    tenants.py        tenant_client(id, session) = ctx manager: registro +
                       secret store + cliente autenticado, cierra al salir.
                       alero_client(id, session) (2026-09-21) — mismo
                       patrón, para `AleroClient`: 400 si el tenant no
                       tiene `alero_tenant_id`, 503 si falta la sub-clave
                       `"alero"` en el secret store del tenant.
    security.py       Argon2 (hash/verify_password), TOTP (pyotp) + QR del
                       otpauth:// (segno, data URI SVG), JWT HS256 access +
                       refresh (typ:access/refresh, make/read_*token). Sin FastAPI.
    rbac.py           RBAC scopeado: effective_role(op,tenant), 
                       accessible_tenant_ids, audit_tenant_ids, ROLE_RANK.
                       platform_admin global = acceso total; el resto sale de
                       role_assignments (deny-by-default).
    deps.py           current_operator (JWT access) · require_role(min) — rol
                       de PLATAFORMA · require_tenant_access(min) — rol EFECTIVO
                       sobre el tenant del path · require_audit_reader.
    inventory_sync.py  (2026-09-16) `sync_accounts(tenant)` — copia local en
                       Postgres (`AccountSnapshot`, migración `0009`) de la
                       metadata de cuentas de un tenant (nunca secretos,
                       sólo lo ya visible en el listado), para poder
                       filtrar por columna server-side en la grilla de
                       Cuentas (la API Gen2 de CyberArk sólo filtra
                       server-side por safeName/modificationTime). Pagina
                       TODO el tenant (mismo criterio de corte que
                       `client.get_all`), upsert + borra huérfanas. TTL
                       corto (no un cron — eso es Fase 5 "Jobs
                       programados"). Ver
                       `docs/specs/done/inventory-sync-postgres.md`.
  app/api/
    health.py         /health (db + secret_store), /version        (abierto)
    auth.py           POST /auth/login (password + TOTP, anti-reutilización
                       vía `Operator.totp_last_step`), POST /auth/refresh
                       (cookie HttpOnly + header `X-PAM-Refresh`; refresh de
                       un solo uso, rota por familia, reutilización fuera
                       de 30 s revoca la familia; vence a los 60 min sin
                       uso y a las 12 h desde el login), GET /auth/me,
                       POST /auth/logout?scope=all|current, POST
                       /auth/change-password. Access token 15 min, sólo en
                       memoria del navegador. Ver
                       `docs/specs/done/session-hardening.md`.
    operators.py      CRUD de operadores + GET/PUT /operators/{id}/assignments
                       (asignaciones RBAC por tenant) — solo platform_admin,
                       todo auditado. Alta/reset dejan must_change_password=True.
    tenants.py        DELETE /tenants/{id} (2026-12-01; sólo `super_admin`, exige
                      tenant deshabilitado + `?confirm=<id>`; borra asignaciones,
                      alertas, exenciones y, por CASCADE, snapshots/respaldos/
                      campañas; conserva audit, aprobaciones y reportes ITR;
                      no toca el secret store). Además:
                      GET /tenants + GET /tenants/{id} (incluyen `my_role` =
                      rol efectivo del que consulta) + GET/PUT /tenants/{id}/
                      compliance-settings **(2026-09-17)** — umbral de días
                      para `disabled_stale` del Dashboard (ver
                      `app/analysis.py`), default 30. GET en `tenant_admin+`
                      (no gatea ninguna escritura contra CyberArk, es sólo
                      un criterio de reporte) y PUT en `platform_admin`,
                      auditado `tenant.compliance_settings.update` +
                      GET/POST/DELETE `/tenants/{id}/logo`
                      **(2026-09-18)** — logo del cliente para el header
                      del reporte ITR (`client_logo`/
                      `client_logo_content_type`, bytes en la DB,
                      migración `0011`; PNG/JPEG, 2 MB). GET `viewer+`
                      (sólo branding), POST/DELETE `platform_admin`
                      (config del tenant, no una operación sobre CyberArk),
                      auditado `tenant.logo.update`/`.delete`.
                                                        (require_tenant_access)
    inventory.py      GET /tenants/{id}/{accounts,safes,platforms,users,groups,
                      server,sessions,components} + /accounts/{id}(/activities)
                      + /safes/{id}/members + /groups/{id}/members (target=id)
                      + /safe-names (nombres para el filtro de Cuentas)
                      + /safes/defaults (CPM y retención más frecuentes
                      entre las safes existentes, `suggest_safe_defaults`,
                      precarga safe.create) + /cpm-names (CPMs distintos
                      entre las safes existentes, `list_cpm_names` — no hay
                      API de CyberArk que los liste, se infiere; alimenta
                      `CpmField.tsx` en `safe.create`/`safe.update`) —
                      las tres comparten `safes_rows_cached()` (caché Redis
                      de la lista completa de Safes, `PAM_SAFES_CACHE_TTL`,
                      120s; `safe.create`/`safe.update` la invalidan al
                      escribir). `platforms`
                      pasa por `platforms_rows_cached()` (mismo patrón,
                      `PAM_PLATFORMS_CACHE_TTL`, 300s) — alimenta también
                      el paso "Tipo de sistema" del wizard de
                      `account.create`, que antes pegaba en vivo a
                      `/API/Platforms` (payload pesado) en cada apertura.
                      `_cached_rows()` es el helper genérico que usan ambas.
                      `platforms_rows_cached()` además le agrega
                      `psmServerId` a cada fila (desde
                      `client.list_target_platforms()`, tolerante a que
                      falle) para pintarlo directo en el tab Plataformas sin
                      un fetch por plataforma; `platform.psm.update` invalida
                      esta caché al ejecutar.
                      + /member-search?q= (usuarios/grupos del Vault +
                      usuarios de Identity, para "agregar miembro a safe";
                      auditado member.search, tolerante a fuente caída)
                      + /users/{id} (un usuario puntual, auditado user.get)
                      + /platforms/{id}/psm (PSM asignado a una plataforma
                      puntual — el `GET /platforms` genérico no lo trae, usa
                      `client.list_target_platforms()`/"Get target
                      platforms") + /psm-servers (PSM configurados en el
                      tenant, reusa `client.list_psm_servers()` — mismo
                      patrón que /cpm-names, alimenta `PsmServerField.tsx`).
                      accounts y safes: paginación server-side
                      (?search&sort&offset&limit, devuelven count total).
                      accounts además ?safe_name (filter=safeName eq) y
                      ?modified_after (filter=modificationTime gt) — lo único
                      que la API Gen2 filtra server-side. _run() maneja
                      tuple(rows,total) + `extra` para el detail del audit.
                      **(2026-09-16)** `accounts` gana `?platform_id`/
                      `?user_name`/`?address` opcionales: sin ellos sigue en
                      vivo contra CyberArk (sin cambio de comportamiento);
                      con alguno, sirve desde `AccountSnapshot` (ver
                      `app/core/inventory_sync.py` más abajo) — la API Gen2
                      no filtra server-side por esas columnas, y la grilla
                      de Cuentas corre en modo servidor por volumen (miles
                      de cuentas), a diferencia de Plataformas/Usuarios/
                      Grupos (modo cliente, filtran gratis). Ver
                      `docs/specs/done/inventory-sync-postgres.md`.
                      **(2026-09-28)** `accounts` gana `?status=failure|
                      manual|cpm_disabled` (también desde `AccountSnapshot`,
                      filtrado en Python sobre `raw` con
                      `app.domain.accounts.account_status_flags`) + `GET
                      /accounts/summary` (conteos por estado para los chips
                      de la grilla, auditado `account.summary`).
                      + /accounts/{id}/password-versions **(2026-09-16)**
                      — historial de versiones de contraseña
                      (`client.list_password_versions`, metadata sin el
                      valor — fecha/modificado por), alimenta la pestaña
                      "Versiones" de `AccountDetailPanel.tsx`.
                      `require_tenant_access(tenant_admin)` (mismo criterio
                      que listar backups de cuentas borradas). Revelar el valor de una
                      versión puntual (`account.reveal.history`) vive en
                      `writes.py`, no aquí. Ver
                      `docs/specs/done/account-password-versions.md`.
                                              (require_tenant_access viewer)
    discovery.py      (2026-09-22, reescrito el mismo día contra la doc
                      oficial) Cuentas pendientes descubiertas por
                      CyberArk Discovery (Gen2, Privilege Cloud/ISPSS —
                      `docs.cyberark.com/manage/latest/en/content/
                      discovery/discovery-apis/discovery-account-
                      discovery.htm`), aún sin onboardear al Vault.
                      `GET /discovered-accounts` + `GET .../{id}/
                      activities` son lecturas (`_run`, `viewer+`).
                      Onboard/ignore/restore/delete son escrituras reales
                      contra CyberArk → `writeop.run_write`, `operator+`
                      (onboardear es riesgo equivalente a `account.create`;
                      ignorar/restaurar/borrar son reversibles, ninguna
                      necesita confirmación reforzada). El endpoint real de
                      onboarding es `POST .../discovered-accounts/{id}/
                      onboard` — dedicado, NO reusa `account.create` (el
                      primer corte de esta feature sí lo hacía, con un
                      body que ni siquiera coincidía). La API vive en el
                      dominio base del tenant SIN `/PasswordVault`
                      (`CyberArkClient._discovery_url()` en
                      `app/cyberark/client.py`), no en un Gen1 adivinado.
                      Ver `docs/specs/done/discovery.md` (incluye la
                      historia completa de los 3 bugs del primer corte:
                      parseo de la respuesta con nombres de campo
                      equivocados que dejaba la grilla siempre vacía,
                      onboard a una ruta inexistente, y un prefix de
                      router duplicado que rompía el arranque de la app —
                      ninguno se detectó antes porque el primer corte no
                      tenía tests).
    identity.py       (2026-09-15) Usuarios/roles de **Identity/SSO**
                      (distinto de `/users`/`/groups` arriba, que son del
                      Vault) — `GET /identity-users` (lista vía Redrock,
                      `SELECT ID, Username, DisplayName, Email, Status FROM
                      User`) + `GET /identity-users/{id}` (detalle,
                      `client.identity_get_user_info` +
                      `identity_is_user_locked` en paralelo) + `GET
                      /identity-roles` (lista vía Redrock, `SELECT ID, Name,
                      Description FROM Role`) + `GET /identity-roles/
                      {role_id}/members` (2026-09-28, `client.
                      identity_role_members` — `Roles/GetRoleMembers?name=
                      <id>`, sin confirmar contra un tenant real) +
                      `.../candidates?q=` (buscador para agregar). Agregar
                      miembros (`identity_role.member.add`, `operator+`,
                      `Roles/UpdateRole`) vive en `writes.py`. Todo
                      `require_tenant_access(viewer)`; bloquear/desbloquear
                      un usuario vive en `writes.py`. Ver
                      `docs/specs/done/identity-users.md`.
```
