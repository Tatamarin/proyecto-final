"""Pruebas de las protecciones de Render. No se conectan a Neon ni a OpenAI."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app import api, llm
from app.config import Settings, neon_url
from app.main import create_app

ORIGIN = "https://sdlc-test.onrender.com"
DB = "postgresql://user:t%40st%25@ep-example.us-east-1.aws.neon.tech/db?sslmode=require"


def deployed(**overrides):
    raw = dict(
        render=True, render_external_url=ORIGIN, database_url=DB,
        ai_mode="live",
        ai_api_key="test-only", ai_base_url="https://api.openai.com/v1",
    )
    return Settings(_env_file=None, **{**raw, **overrides})


@pytest.fixture
def portal(monkeypatch):
    config = deployed()
    monkeypatch.setattr(api, "settings", config)
    monkeypatch.setattr(llm, "settings", config)
    with TestClient(create_app(config), base_url=ORIGIN, headers={"Origin": ORIGIN},
                    follow_redirects=False) as client:
        yield client


def test_neon_and_config():
    cfg = deployed(database_url=DB + "&channel_binding=require")
    url = make_url(cfg.database_url)
    assert url.drivername == "postgresql+psycopg" and url.password == "t@st%"
    assert url.query["sslmode"] == "verify-full" and url.query["channel_binding"] == "require"
    assert url.query["sslrootcert"]
    for secret in ("test-only", "ep-example"):
        assert secret not in repr(cfg) + cfg.model_dump_json()
    for bad in [DB.replace("sslmode=require", "sslmode=disable"), DB.replace("ep-example", "ep-example-pooler"),
                DB.replace("neon.tech", "example.org"), DB + "&host=localhost", "sqlite:///db"]:
        with pytest.raises(ValueError):
            neon_url(bad)


@pytest.mark.parametrize("override", [
    {"render_external_url": "http://example.org"}, {"ai_mode": "demo"}, {"ai_api_key": ""},
    {"database_url": "sqlite:///temp.db"}, {"ai_base_url": "https://example.org/v1"},
    {"app_env": "production", "render": False, "render_external_url": ""},
])
def test_production_fails_closed(override):
    with pytest.raises(ValidationError) as caught:
        deployed(**override)
    assert "test-only" not in str(caught.value)


@pytest.mark.parametrize("path", [
    "/", "/?proyecto=3&necesidad=4", "/demo/anexos.html", "/demo/index.html",
    "/demo/app.js", "/demo/style.css", "/api/runtime", "/livez", "/health",
])
def test_direct_access_without_login(portal, path):
    response = portal.get(path)
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    assert "no-store" in response.headers["cache-control"]
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_public_portal_has_no_login_flow(portal):
    assert portal.get("/api/runtime").json() == {
        "mode": "live", "configured_model": "gpt-4o-mini", "docs_enabled": False,
    }
    for path in ("/login", "/demo/login.html", "/docs", "/openapi.json"):
        assert portal.get(path).status_code == 404
    for path in ("/auth/login", "/auth/logout"):
        assert portal.post(path).status_code == 404


def test_public_origin_and_request_size(portal):
    assert portal.get("/", headers={"host": "example.org"}).status_code == 400
    assert portal.post("/api/projects", json={"name": "prueba"}, headers={
        "origin": "https://untrusted.test", "x-forwarded-host": "untrusted.test",
    }).status_code == 403
    assert portal.post("/api/projects", content=b"x" * 131073).status_code == 413


def register_need(portal):
    project = portal.post("/api/projects", json={"name": "FIDI"}).json()["id"]
    base = f"/api/projects/{project}"
    need = portal.post(base + "/needs", json={"description": "Una necesidad de prueba"}).json()["id"]
    return base, f"/api/needs/{need}/generate-requirements"


def test_full_public_workflow(portal, empty_database, monkeypatch):
    def simulate(agent, payload):
        return llm.Generation(api.llm.demo(agent, payload), 1, "mock")

    monkeypatch.setattr(api.llm, "generate", simulate)
    base, generate = register_need(portal)
    assert portal.post(generate).status_code == 200
    req = portal.get(base + "/requirements").json()[0]
    path = f"/api/requirements/{req['id']}"
    review = {"reviewer": "REV-01"}
    assert portal.post(path + "/decision/approve", json=review).status_code == 200
    assert portal.post(path + "/generate-tests").status_code == 200
    case = portal.get(path + "/tests").json()[0]
    assert portal.post(f"/api/tests/{case['id']}/decision/approve", json=review).status_code == 200
    assert portal.get(base + "/evidence").json()["metrics"]["approved_test_cases"] == 1
    assert not portal.cookies


def test_generation_budget(portal, empty_database, monkeypatch):
    base, generate = register_need(portal)
    calls = []
    original = httpx.Client

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(503, json={})

    monkeypatch.setattr(llm.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(api.settings, "ai_daily_limit", 1)
    assert portal.post(generate).status_code == 503
    assert portal.post(generate).status_code == 429
    assert len(calls) == 1 and calls[0]["max_completion_tokens"] == 4096
    assert portal.get(base + "/metrics").json()["ai_failed_executions"] == 1
