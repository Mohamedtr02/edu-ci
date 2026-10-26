"""Erreurs des fournisseurs d'IA et erreurs imprévues : toujours un message clair, jamais « Une erreur est survenue »."""
import httpx
import pytest
from fastapi.testclient import TestClient

import app.services.ai_providers as providers
from app.services.ai_config import AIConfig


def config() -> AIConfig:
    from app.db.session import SessionLocal
    from app.services.ai_config import get_ai_config

    with SessionLocal() as db:
        cfg = get_ai_config(db)
    cfg.keys = {**(cfg.keys or {}), "gemini": "cle-de-test"}
    return cfg


@pytest.fixture
def replies(monkeypatch):
    queue: list[httpx.Response] = []
    calls = []
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)

    def fake_post(url, **kw):
        calls.append(url)
        return queue.pop(0)

    monkeypatch.setattr(providers.httpx, "post", fake_post)
    return queue, calls


HIGH_DEMAND = [{"error": {"code": 503, "message": "This model is currently experiencing high demand. Please try again later.", "status": "UNAVAILABLE"}}]


def ok(text):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}})


def ask(cfg):
    return providers.chat(cfg, provider="gemini", model="gemini-flash-latest", system="s", messages=[{"role": "user", "content": "q"}])


def test_overloaded_provider_is_retried_once_then_explained(replies):
    queue, calls = replies
    cfg = config()
    queue += [httpx.Response(503, json=HIGH_DEMAND), ok("Bonjour")]
    assert ask(cfg) == "Bonjour" and len(calls) == 2  # la nouvelle tentative a suffi
    queue += [httpx.Response(503, json=HIGH_DEMAND), httpx.Response(503, json=HIGH_DEMAND)]
    with pytest.raises(providers.ProviderError, match="surchargé en ce moment"):
        ask(cfg)
    queue += [httpx.Response(401, json={"error": {"message": "API key not valid"}})]
    with pytest.raises(providers.ProviderError, match="Clé API Google Gemini refusée"):
        ask(cfg)  # erreur définitive : pas de nouvelle tentative
    assert len(calls) == 5


def test_reply_without_text_is_explained(replies):
    queue, _ = replies
    queue.append(httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"role": "assistant"}}], "usage": {"prompt_tokens": 6}}))
    with pytest.raises(providers.ProviderError, match="limite de longueur atteinte"):
        ask(config())
    queue.append(httpx.Response(200, json={"data": "inattendu"}))
    with pytest.raises(providers.ProviderError, match="illisible"):
        providers.embed(config(), ["x"], provider="gemini", model="gemini-embedding-001")


def test_unexpected_server_error_returns_a_readable_message(make_user, monkeypatch):
    import app.api.v1.dashboard as dashboard
    from app.main import app

    student = make_user("student")
    monkeypatch.setattr(dashboard, "student_progress", lambda *a, **k: 1 / 0)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/api/v1/progress", headers=student.headers)
    assert r.status_code == 500 and r.json()["detail"].startswith("Erreur interne du serveur (référence ")
