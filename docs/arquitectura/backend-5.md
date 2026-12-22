# Arquitectura de PAM Web Console — Backend e infraestructura (5/5)

> Parte de [Arquitectura de PAM Web Console](../ARCHITECTURE.md) (dividido para que cada archivo
> quede bajo el tamaño máximo de `AGENTS.md` § Tamaño de los .md).

```
  manage.py           CLI (seed-tenants / verify-audit / check-secrets /
                      check-alerts-now)
  pyproject.toml      [tool.mypy] + [tool.pytest.ini_options]. ruff sigue en
                      ruff.toml.
  tests/              unit/ (SQLite in-memory, conftest.py con fixture session)
                      + contract/ (tenant real, skip sin PAM_CONTRACT_*).
docker-compose.yml    db (postgres:16) + redis + api (127.0.0.1:8000) +
                      **worker** (2026-09-22, mismo `Dockerfile` que
                      `api`, sin puertos — sólo consume jobs de Redis, ver
                      `app/jobs/` arriba) + web (nginx, 127.0.0.1:8080,
                      sirve la SPA y proxea /api/ -> api:8000). Monta
                      ./secrets:/run/secrets:ro (`api` y `worker` — el
                      worker también autentica contra CyberArk por
                      tenant).
secrets/              secret store real (age.key + secrets.age) — NO en git,
                      solo en el server. secrets/README.md: alta y rotación.
                      Además `backups-age.key`: keypair `age` PROPIO de los
                      backups de cuentas borradas (Fase 3, `account.delete`),
                      separado de `age.key` — comprometer uno no compromete
                      el otro.
```
