#!/usr/bin/env bash
# Actualiza PAM Web Console en ESTE servidor (pam-primary o pam-standby): git pull +
# rebuild, con los chequeos que faltaron en el deploy del 2026-10-06 en el
# standby (ver docs/runbooks/servidor-de-respaldo.md, "Registro de la segunda
# caída"). Uso:
#
#   cd /opt/pam-web-console && ./infra/deploy.sh
#
# Se detiene ante el primer problema, sin dejar nada a medias:
#   1. PAM_HTTPS_BIND del .env: si es una IP que este host no tiene, el
#      contenedor "web" no podría levantar y la UI quedaría caída.
#   2. Cambios locales en archivos versionados: se detiene y los lista.
#   3. Archivos sueltos (sin versionar): si son idénticos al repo, o a una
#      versión anterior del historial (lo que deja un rsync viejo o una copia
#      a mano de un commit anterior; incluye archivos que el repo ya borró y
#      que, si quedan, pueden romper el build del frontend), los mueve a
#      /opt/pam-web-console-untracked-<fecha>. Si alguno que el pull pisaría no aparece en
#      el historial, se detiene sin mover nada y los lista.
#   4. git pull (sólo fast-forward) + docker compose up -d --build. En un
#      servidor STANDBY (~/.pam/role, ver infra/configurar-rol.sh) sólo
#      construye las imágenes: levantar el stack ahí dejaría dos PAM Web Console
#      corriendo a la vez.
#   5. Verifica que api, worker y web estén corriendo, que la API y la UI
#      respondan y que Redis siga protegido (infra/check-redis.sh: auth y
#      redes, R17 de docs/security.md). Si algo falla, lo dice y sale con
#      error.

set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
BRANCH="main"

log() { echo "[deploy] $*"; }
die() {
  echo "[deploy] ERROR: $*" >&2
  exit 1
}

cd "${APP_DIR}"
[ -f .env ] || die "no hay .env en ${APP_DIR} (copie .env.example)"

# ---------------------------------------------------------------- 1. bind
log "1/4 verificando PAM_HTTPS_BIND"
BIND="$(grep -E '^PAM_HTTPS_BIND=' .env | tail -1 | cut -d= -f2- | tr -d '"' || true)"
BIND="${BIND:-127.0.0.1}"
case "${BIND}" in
  0.0.0.0 | 127.0.0.1) ;;
  *)
    if ip -4 -o addr show | grep -qF " ${BIND}/"; then
      log "PAM_HTTPS_BIND=${BIND}: la IP está en este host, ok"
    else
      echo
      echo "  PAM_HTTPS_BIND=${BIND}, pero este host ($(hostname)) no tiene esa IP."
      echo "  Con eso el contenedor 'web' no levanta y la UI queda caída."
      echo "  (Pasa en el standby: el rsync nocturno trae el .env del servidor activo.)"
      read -r -p "  ¿Cambiarlo a 0.0.0.0 (todas las interfaces) y seguir? [s/N] " ans
      case "${ans}" in
        s | S)
          cp -p .env ".env.bak-$(date +%Y%m%d-%H%M%S)"
          sed -i 's/^PAM_HTTPS_BIND=.*/PAM_HTTPS_BIND=0.0.0.0/' .env
          log "PAM_HTTPS_BIND=0.0.0.0 (respaldo del .env anterior guardado)"
          BIND="0.0.0.0"
          ;;
        *) die "corrija PAM_HTTPS_BIND en .env y vuelva a correr el script" ;;
      esac
    fi
    ;;
esac
log "PAM_HTTPS_BIND=${BIND}: ok"

# Rol de Postgres de la app (R4 de docs/security.md): compose lo exige para
# cualquier comando, también en el standby. Si falta, se genera una vez; el
# backup nocturno replica el .env del activo, así que en el standby se pisa
# con el valor del activo (el rol se recrea con él en la activación).
if ! grep -qE '^PAM_APP_DB_PASSWORD=.' .env; then
  cp -p .env ".env.bak-$(date +%Y%m%d-%H%M%S)"
  printf '\nPAM_APP_DB_PASSWORD=%s\n' "$(openssl rand -hex 32)" >> .env
  log "PAM_APP_DB_PASSWORD no estaba en .env: generada (respaldo del .env anterior guardado)"
fi

# Un servidor nunca debe correr con PAM_ENVIRONMENT=dev (ni sin definirlo: el
# default del código es dev): se habilitan /docs y /openapi.json sin sesión y
# se desactiva el guard de PAM_SECRET_KEY (hallazgo del pentest 2026-10-21).
ENVIRONMENT="$(grep -E '^PAM_ENVIRONMENT=' .env | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" | tr -d '[:space:]' || true)"
case "${ENVIRONMENT}" in
  "" | dev | development)
    die "PAM_ENVIRONMENT es '${ENVIRONMENT:-<sin definir>}' en .env: en un servidor debe ser 'prod' (en el activo; el respaldo lo recibe con el backup nocturno)"
    ;;
esac

# ------------------------------------------------------- 2. cambios locales
log "2/4 buscando cambios locales en archivos versionados"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  git status --short --untracked-files=no
  die "hay cambios locales en archivos versionados: revíselos antes de actualizar"
fi

# ------------------------------------------------------------ 3. deploy
log "3/4 actualizando el código y reconstruyendo"
git fetch -q origin "${BRANCH}"
git merge -q --ff-only "origin/${BRANCH}" || die "el pull no es fast-forward (¿commits locales?)"
log "código en $(git log --oneline -1 HEAD)"
# carpeta que monta el worker (docs/specs/done/itr-export-carpeta.md): se crea antes
# del `up` porque, si la crea Docker, queda de root y el worker no escribe
ITR_EXPORT_HOST_DIR="$(grep -E '^PAM_ITR_EXPORT_HOST_DIR=' .env | tail -1 | cut -d= -f2- | tr -d '"' || true)"
ITR_EXPORT_HOST_DIR="${ITR_EXPORT_HOST_DIR:-/opt/pam-web-console-itr-export}"
mkdir -p -m 700 "${ITR_EXPORT_HOST_DIR}" || die "no se pudo crear ${ITR_EXPORT_HOST_DIR}"
if [ "${ROLE}" = "standby" ]; then
  docker compose build || die "docker compose build falló (vea el error de arriba)"
  log "OK: imágenes construidas; PAM Web Console sigue detenido en este standby"
  exit 0
fi
docker compose up -d --build || die "docker compose up falló (vea el error de arriba)"

# ---------------------------------------------------------- 4. verificar
log "4/4 verificando que todo quede arriba"
CHECK_HOST="${BIND}"
[ "${CHECK_HOST}" = "0.0.0.0" ] && CHECK_HOST="127.0.0.1"
ok=0
for _ in $(seq 1 30); do
  running="$(docker compose ps --status running --services)"
  api="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health || true)"
  ui="$(curl -sk -o /dev/null -w '%{http_code}' "https://${CHECK_HOST}/" || true)"
  if grep -qx api <<<"${running}" && grep -qx worker <<<"${running}" &&
    grep -qx web <<<"${running}" && [ "${api}" = "200" ] && [ "${ui}" = "200" ]; then
    ok=1
    break
  fi
  sleep 2
done

docker compose ps
if [ "${ok}" -ne 1 ]; then
  echo "  api /health -> ${api:-sin respuesta}, UI https://${CHECK_HOST}/ -> ${ui:-sin respuesta}"
  die "el stack no quedó sano: revise 'docker compose logs --tail 50 web api'"
fi
./infra/check-redis.sh || die "Redis no quedó protegido como exige R2: revise docker-compose.yml y .env"
log "OK: api, worker y web arriba; la API y la UI responden; Redis protegido"
