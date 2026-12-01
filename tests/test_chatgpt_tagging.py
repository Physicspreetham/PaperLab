from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

import chatgpt_plan
from backend.deps import COOKIE_NAME, create_session, destroy_session
from backend.routers import tagging


def test_connection_is_bound_to_session_and_requires_plan_scope(monkeypatch):
    app = FastAPI()
    app.include_router(tagging.router, prefix="/api/tagging")
    owner, stranger = create_session(), create_session()
    try:
        with TestClient(app, base_url="http://127.0.0.1:8001",
                        client=("127.0.0.1", 50000)) as client:
            assert client.post("/api/tagging/chatgpt/connect").status_code == 401
            client.cookies.set(COOKIE_NAME, owner)
            url = client.post("/api/tagging/chatgpt/connect").json()["url"]
            query = parse_qs(urlsplit(url).query)
            assert query["code_challenge_method"] == ["S256"]
            assert chatgpt_plan.PLAN_SCOPE in query["scope"][0]
            callback = query["redirect_uri"][0]
            params = {"state": query["state"][0], "code": "test", "client_id": "oaiapp_test"}
            monkeypatch.setattr(chatgpt_plan, "exchange", lambda **_: {
                "id_token": "test", "access_token": "private", "expires_in": 3600,
                "scope": "openid",
            })
            monkeypatch.setattr(chatgpt_plan, "verify_identity",
                                lambda *_: {"sub": "account", "email": "test@example.test"})

            client.cookies.set(COOKIE_NAME, stranger)
            assert client.get(callback, params=params).status_code == 400
            client.cookies.set(COOKIE_NAME, owner)
            assert client.get(callback, params=params).status_code == 400
            assert not client.get("/api/tagging/chatgpt/models").json()["connected"]

            url = client.post("/api/tagging/chatgpt/connect").json()["url"]
            params["state"] = parse_qs(urlsplit(url).query)["state"][0]
            monkeypatch.setattr(chatgpt_plan, "exchange", lambda **_: {
                "id_token": "test", "access_token": "private", "expires_in": 3600,
                "scope": chatgpt_plan.PLAN_SCOPE,
            })
            monkeypatch.setattr(chatgpt_plan.Connection, "models",
                                lambda self: [{"id": "test-model", "label": "Test Model"}])
            assert client.get(callback, params=params).status_code == 200
            assert client.get(callback, params=params).status_code == 400
            assert client.get("/api/tagging/chatgpt/models").json() == {
                "connected": True, "email": "test@example.test",
                "models": [{"id": "test-model", "label": "Test Model"}],
            }
    finally:
        for session in (owner, stranger):
            tagging.forget_connection(session)
            destroy_session(session)
