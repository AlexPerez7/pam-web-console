"""`/health` y `/version` sin sesión no deben exponer detalle (pentest 2026-10-21)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import health as health_mod
from app.db import get_session


class _FakeSession:
    async def execute(self, *_a, **_k):
        return None


def _client(monkeypatch, environment: str) -> TestClient:
    app = FastAPI()
    app.include_router(health_mod.router)

    async def fake_session():
        yield _FakeSession()

    app.dependency_overrides[get_session] = fake_session

    class _S:
        secret_key = "x" * 64

    _S.environment = environment
    monkeypatch.setattr(health_mod, "get_settings", lambda: _S)
    monkeypatch.setattr(health_mod, "secrets_available", lambda: True)
    return TestClient(app)


def test_health_solo_devuelve_status(monkeypatch):
    r = _client(monkeypatch, "prod").get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_version_no_revela_entorno_en_prod(monkeypatch):
    r = _client(monkeypatch, "prod").get("/version")
    assert r.json() == {"name": "PAM Web Console"}


def test_version_informa_entorno_fuera_de_prod(monkeypatch):
    r = _client(monkeypatch, "dev").get("/version")
    assert r.json() == {"name": "PAM Web Console", "environment": "dev"}
