# --- build stage: compila scpr_decode (decoder de grabaciones PSM/SCPR,
# ver backend/tools/scpr_decode/) --------------------------------------
FROM debian:bookworm-slim@sha256:99c0b25c46d0214d5a2091092e7908907dcaecd6a962cde0ac700acee222b6f3 AS scpr_build
RUN apt-get update && apt-get install -y --no-install-recommends \
        g++ cmake make \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY tools/scpr_decode/ .
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build -j"$(nproc)"

# --- imagen final -------------------------------------------------------
FROM python:3.15-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# ffmpeg: recodifica a MP4 la salida de scpr_decode (docs/specs/
# recording-player.md) — paquete del sistema, no se compila.
# zlib1g: se lista a propósito para subirlo al parche de Debian (deb13u1)
# cuando la imagen base aún trae la versión vulnerable (CVE-2026-76844,
# CVE-2026-85091). Si la base ya lo trae, no hace nada.
# libzstd1: igual, por CVE-2026-124851 (corregido en 1.5.7+dfsg-1+deb13u1).
# libc6/libc-bin: igual, por CVE-2026-136270 (corregido en 2.41-12+deb13u6;
# el python:3.12-slim de 2026-12-11 aún trae deb13u5).
# openssl/libssl3t64/openssl-provider-legacy: igual, por CVE-2026-107494 y
# CVE-2026-124709 (corregidos en 3.5.10-1~deb13u1).
# login.defs/passwd: igual, por CVE-2026-150246 (corregido en
# 1:4.17.5-0+deb13u1).
RUN apt-get update && apt-get install -y --no-install-recommends curl age ffmpeg zlib1g libzstd1 libc6 libc-bin \
        openssl libssl3t64 openssl-provider-legacy login.defs passwd \
    && rm -rf /var/lib/apt/lists/*

COPY --from=scpr_build /build/build/scpr_decode /usr/local/bin/scpr_decode

COPY requirements.txt .
# pip mismo trae CVEs propios (manejo de índices/sdists en install) -- no
# corre en runtime, pero sí durante el build, así que se actualiza antes de
# instalar el resto (ver docs/security.md).
RUN pip install --upgrade pip && pip install -r requirements.txt
# pip y setuptools no se usan en runtime, y sus copias vendorizadas (msgpack,
# urllib3, setuptools) traen CVEs que marca trivy en el CI (R10).
RUN pip uninstall -y pip setuptools wheel

COPY . .
# uid 1000 = mismo que el primer usuario del host (administrator), para poder
# leer el secret store montado read-only (secrets/age.key a 600).
RUN chmod +x entrypoint.sh \
    && useradd -m -u 1000 pam && chown -R pam:pam /app
USER pam

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=25s \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["./entrypoint.sh"]
