"""Local ChatGPT plan connection and streamed text inference."""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit

import httpx

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
HOST_ID = uuid.uuid5(uuid.NAMESPACE_URL, f"paperlab:{uuid.getnode()}:{Path(__file__).resolve().parent}").urn


@dataclass
class Attempt:
    redirect: str
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(64))
    expires: float = field(default_factory=lambda: time.monotonic() + 600)

    def authorization_url(self, client_id: str | None) -> str:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest())
        params = {
            "client_id": client_id or "dynamic_agent_client", "ext_agent_host_id": HOST_ID,
            "redirect_uri": self.redirect, "response_type": "code", "resource": RESOURCE,
            "scope": f"openid profile email offline_access resource.invoke {PLAN_SCOPE}",
            "state": self.state, "nonce": self.nonce, "code_challenge_method": "S256",
            "code_challenge": challenge.decode().rstrip("="),
        }
        if client_id is None:
            params["agent_name_hint"] = "PaperLab"
        return ISSUER + "/api/accounts/authorize?" + urlencode(params)


def exchange(**fields) -> dict:
    result = httpx.post(ISSUER + "/api/accounts/oauth/token",
                        data={**fields, "resource": RESOURCE}, timeout=15)
    result.raise_for_status()
    return result.json()


def verify_identity(token: str, client_id: str, nonce: str) -> dict:
    import jwt

    keys = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=10)
    key = keys.get_signing_key_from_jwt(token)
    claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=client_id,
                        issuer=ISSUER, options={"require": ["exp", "iat", "sub", "nonce"]})
    if not secrets.compare_digest(claims["nonce"], nonce):
        raise ValueError("Invalid nonce")
    return claims


@dataclass
class Connection:
    client_id: str
    subject: str
    email: str
    access: str = field(default="", repr=False)
    refresh: str = field(default="", repr=False)
    expires: float = 0
    lock: Lock = field(default_factory=Lock, repr=False)

    def update(self, tokens: dict, *, renewal: bool = False) -> None:
        scopes = tokens.get("scope", PLAN_SCOPE if renewal else "").split()
        if PLAN_SCOPE not in scopes or not tokens.get("access_token"):
            raise ValueError("ChatGPT plan usage was not granted")
        expires = time.monotonic() + int(tokens["expires_in"])
        self.access = tokens["access_token"]
        self.refresh = tokens.get("refresh_token", self.refresh if renewal else "")
        self.expires = expires

    def bearer(self) -> str:
        with self.lock:
            if self.expires <= time.monotonic() + 30:
                if not self.refresh:
                    raise ValueError("Reconnect ChatGPT to continue")
                self.update(exchange(grant_type="refresh_token", client_id=self.client_id,
                                     refresh_token=self.refresh), renewal=True)
            return self.access

    def models(self) -> list[dict]:
        result = httpx.get(RESOURCE + "/models",
                           headers={"Authorization": f"Bearer {self.bearer()}"}, timeout=15)
        result.raise_for_status()
        return [{"id": m["slug"], "label": m.get("display_name") or m["slug"]}
                for m in result.json()["models"] if m.get("visibility") == "list"]

    def revoke(self) -> bool:
        with self.lock:
            if not self.refresh:
                return False
            try:
                discovery = httpx.get(ISSUER + "/.well-known/openid-configuration", timeout=8)
                discovery.raise_for_status()
                endpoint = discovery.json()["revocation_endpoint"]
                if urlsplit(endpoint).netloc != "auth.openai.com" or urlsplit(endpoint).scheme != "https":
                    return False
                response = httpx.post(endpoint, data={
                    "token": self.refresh, "token_type_hint": "refresh_token",
                    "client_id": self.client_id,
                }, timeout=8)
                return response.status_code == 200
            finally:
                self.refresh = self.access = ""
                self.expires = 0

    def classify(self, messages, model: str):
        from openai import OpenAI

        with OpenAI(api_key=self.bearer(), base_url=RESOURCE, timeout=90, max_retries=0) as client:
            with client.responses.create(
                model=model, store=False, stream=True,
                input=[{"role": "developer" if m.type == "system" else "user", "content": m.content}
                       for m in messages],
            ) as stream:
                for event in stream:
                    if event.type == "response.completed":
                        if not event.response.output_text:
                            raise RuntimeError("ChatGPT returned no classification text")
                        return SimpleNamespace(content=event.response.output_text)
                    if event.type in {"response.failed", "response.incomplete", "error"}:
                        raise RuntimeError("ChatGPT did not complete tagging. Check plan usage and try again.")
        raise RuntimeError("ChatGPT connection closed before tagging completed.")
