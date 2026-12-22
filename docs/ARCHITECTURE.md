# Arquitectura de PAM Web Console

Árbol completo del backend y frontend, con notas de diseño por módulo.
Referenciado desde `CLAUDE.md` § Mapa de la documentación — leer antes de tocar
cualquier router, servicio o componente para entender dónde encaja y
qué ya existe.


## Índice del árbol

El árbol está dividido en archivos de `docs/arquitectura/` (límite de tamaño
por archivo). Cada parte repite, si empieza a mitad de un
directorio, la línea del directorio padre. Para ubicar un módulo:
`git grep -n "app/api/foo.py" docs/arquitectura/`.

| Archivo | Contenido | Primera … última entrada | Tamaño |
|---|---|---|---|
| [`backend-1.md`](arquitectura/backend-1.md) | Backend e infraestructura | `backend/` … `identity.py` | 22 KB |
| [`backend-2.md`](arquitectura/backend-2.md) | Backend e infraestructura | `alero.py` … `writes.py` | 27 KB |
| [`backend-3.md`](arquitectura/backend-3.md) | Backend e infraestructura | `backups.py` … `audit.py` | 22 KB |
| [`backend-4.md`](arquitectura/backend-4.md) | Backend e infraestructura | `app/analysis.py` … `app/jobs/` | 26 KB |
| [`backend-5.md`](arquitectura/backend-5.md) | Backend e infraestructura | `manage.py` … `secrets/` | 1 KB |
| [`frontend-1.md`](arquitectura/frontend-1.md) | Frontend | `frontend/` … `src/pages/AccountBackups.tsx` | 22 KB |
| [`frontend-2.md`](arquitectura/frontend-2.md) | Frontend | `src/pages/Audit.tsx` … `src/components/PlatformDetailPanel.tsx` | 23 KB |
| [`frontend-3.md`](arquitectura/frontend-3.md) | Frontend | `src/components/PlatformPsmSection.tsx` … `connector/` | 7 KB |


### Cómo fluye un request de inventario

`GET /tenants/globex/accounts`
→ `tenant_client("globex", session)`: carga `Tenant` de la DB → `get_secret("globex")` (descifra `secrets.age`) → `build_client(tenant, secret)` → `client.authenticate()` (OAuth2 contra el Identity del tenant)
→ `_run(...)` ejecuta `client.list_accounts()` (paginado) y llama a `audit.record(result="ok", detail={"count": N})`
→ `client.close()` al salir del ctx manager
→ responde `{"tenant", "count", "accounts": [...]}`.

### Cómo fluye una escritura (Fase 2)

`POST /tenants/globex/accounts/42/update {changes, dry_run, reason}`
→ `require_tenant_access(operator)` (rol RBAC efectivo — único gate, ya
resuelto aquí) → `writeop.run_write(...)`:
1. si ejecuta: `reason` ≥ 8 chars, si no 422.
2. si ejecuta: rate-limit `pam:write:<op>:<tenant>` (Redis; si cae, permite).
3. `tenant_client(...)` → `fetch(client)` (estado actual) → `build_plan(current, changes)` (JSON Patch + diff, puro).
4. circuit breaker: `plan.object_count > PAM_WRITE_OBJECT_CAP` → 409.
5. `dry_run` → audita (`dry_run=true`) y devuelve `{diff, patch, warnings}`, **sin tocar CyberArk**.
6. si no hay cambios reales → no llama a CyberArk.
7. `apply(client, plan)` → `PATCH /API/Accounts/42` → re-fetch.
8. audita `account.update` (`dry_run=false`, `before`/`after` de los campos que cambian, `reason`).

### Decisiones que importan al modificar el flujo

- **Un `CyberArkClient` por request.** No compartir clientes entre
  tenants (aislamiento). Lo único que se reusa es el bearer token de ISPSS,
  en una caché en memoria con clave = URL de Identity + client_id + hash
  del secret (nunca se comparte entre credenciales distintas), TTL ≤ 600 s
  (`PAM_CYBERARK_TOKEN_CACHE_SECONDS`, 0 = apagada) e invalidación ante un
  401. Ver `docs/specs/done/cyberark-token-cache.md`.
- **El secret store es una interfaz** (`get_secret(ref) -> dict`). Hoy es un
  JSON cifrado con `age`; en Fase 2 pasa a OpenBao **sin tocar el resto**.
  No acoplar código a la implementación de archivo.
- **`seed/tenants.json` nunca lleva credenciales**, solo URLs +
  `secret_ref`. El `secret_ref` matchea una clave del JSON descifrado.
- **`audit.record()` calcula el hash con `_payload()`** — si se cambia el
  set de campos del audit, hay que actualizar `_payload` en `record` **y**
  en `verify_chain` juntos, o la cadena queda inválida.
- **La migración 0002 pone un trigger** que bloquea UPDATE/DELETE en
  `audit_log` a nivel Postgres. No intentar editar filas de audit.
- **`asyncio.to_thread`** para llamadas bloqueantes en handlers async (ej.
  `secrets.available()` que invoca el binario `age`).
- **Escrituras: SIEMPRE por `writeop.run_write`.** No hacer un `client.patch`
  suelto desde un handler — se salta el dry-run, el rate-limit y el audit
  before/after. Una operación nueva de Fase 2 = un endpoint en `writes.py`
  (con el rol RBAC mínimo que le corresponda en `require_tenant_access`/
  `require_role`) + un `build_*_plan` puro en `app/domain/`.
- **`retry_safe=False` para POST de creación.** Un timeout puede haber creado
  el objeto; reintentar duplica. PATCH/DELETE son idempotentes (`retry_safe`
  default True). `retrieve_password` (GET real, pero POST en la API de
  CyberArk) también va con `retry_safe=False` explícito: un retry
  duplicaría el evento "Retrieve" en el audit nativo de CyberArk.
- **`account.delete`: backup ANTES que borrado, y en ese orden.** El `apply`
  hace retrieve → `save_account_backup` (commitea su propia fila) → recién
  ahí `delete_account`. Si el borrado falla después del backup, el backup
  queda igual — es el orden seguro, nunca se borra una cuenta sin backup.
