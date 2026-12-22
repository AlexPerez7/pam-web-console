#!/usr/bin/env bash
# Verifica que Redis esté protegido como exige R2 de docs/security.md.
# Lo usan infra/deploy.sh (después de `up`) y infra/activate-standby.sh
# (después de levantar db + redis). Corre desde /opt/pam-web-console con Redis arriba.
#
# Comprueba:
#   1. la configuración efectiva de compose define las ACL por proceso
#      (usuario `default` apagado, R2/R15)
#   2. sin credenciales, Redis responde NOAUTH (R17)
#   3. el usuario de la API responde PONG (R18) pero no puede correr comandos
#      peligrosos (FLUSHALL, CONFIG): NOPERM (R15)
#   4. el usuario de `secrets-admin` no puede tocar la cola ARQ (`arq:*`)
#   5. redis sólo está en la red `backend` y `web` sólo en `edge`
#
# Sale con 0 si todo está bien; con 1 y el motivo si algo falla.

set -euo pipefail

fail() {
  echo "[check-redis] ERROR: $*" >&2
  exit 1
}

docker compose config 2>/dev/null | grep -q -- '--user' ||
  fail "la configuración de compose no define las ACL de redis (--user)"

noauth="$(docker compose exec -T redis redis-cli ping 2>&1 || true)"
grep -q 'NOAUTH' <<<"${noauth}" ||
  fail "redis aceptó un comando sin credenciales (respuesta: ${noauth:-vacía})"

# `$1` = usuario, `$2` = variable del contenedor con su contraseña, resto = comando
rcli() {
  local user="$1" var="$2"
  shift 2
  docker compose exec -T redis sh -c 'u="$1"; pw="$(printenv "$2")"; shift 2; redis-cli --user "$u" --no-auth-warning -a "$pw" "$@"' sh "${user}" "${var}" "$@" 2>&1 || true
}

authed="$(rcli pam_api REDIS_API_PASSWORD ping)"
grep -q 'PONG' <<<"${authed}" ||
  fail "redis no responde PONG al usuario pam_api (respuesta: ${authed:-vacía})"

danger="$(rcli pam_api REDIS_API_PASSWORD flushall)"
grep -q 'NOPERM' <<<"${danger}" ||
  fail "pam_api pudo correr FLUSHALL: la ACL no limita los comandos peligrosos (respuesta: ${danger:-vacía})"

cfg="$(rcli pam_api REDIS_API_PASSWORD config get save)"
grep -q 'NOPERM' <<<"${cfg}" ||
  fail "pam_api pudo correr CONFIG GET: la ACL no limita los comandos peligrosos (respuesta: ${cfg:-vacía})"

queue="$(rcli pam_tools REDIS_TOOLS_PASSWORD get arq:queue)"
grep -q 'NOPERM' <<<"${queue}" ||
  fail "pam_tools pudo leer la cola ARQ: la ACL no limita las claves (respuesta: ${queue:-vacía})"

networks_of() {
  local cid
  cid="$(docker compose ps -q "$1")"
  [ -n "${cid}" ] || return 1
  docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "${cid}"
}

redis_nets="$(networks_of redis)" || fail "el contenedor redis no está corriendo"
grep -q 'backend' <<<"${redis_nets}" || fail "redis no está en la red backend (redes: ${redis_nets})"
grep -q 'edge' <<<"${redis_nets}" && fail "redis está en la red edge (redes: ${redis_nets})"

if web_nets="$(networks_of web)"; then
  grep -q 'backend' <<<"${web_nets}" && fail "web está en la red backend (redes: ${web_nets})"
fi

echo "[check-redis] OK: ACL por proceso activas, NOAUTH sin credenciales, comandos peligrosos y cola ARQ restringidos, redes correctas"
