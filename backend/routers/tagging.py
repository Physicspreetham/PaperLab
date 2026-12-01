"""Local, archivist-only ChatGPT plan integration for the tagging inbox."""
import logging
import secrets
import time
from threading import Lock
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

import chatgpt_plan as plan
import database
from backend.deps import COOKIE_NAME, is_authed, require_admin
from backend.routers.search import bump_search_version

router = APIRouter(dependencies=[Depends(require_admin)])
CALLBACK = "/api/tagging/chatgpt/callback"
attempts: dict[str, plan.Attempt] = {}
connections: dict[str, plan.Connection] = {}
lock = Lock()


class CallbackLogFilter(logging.Filter):
    def filter(self, record):
        return CALLBACK not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(CallbackLogFilter())


def local_owner(request: Request) -> str:
    if (request.url.hostname != "127.0.0.1" or request.client is None
            or request.client.host not in {"127.0.0.1", "::1"}):
        raise HTTPException(403, "Open PaperLab on this computer using 127.0.0.1.")
    return request.cookies[COOKIE_NAME]


@router.post("/chatgpt/connect")
def connect(request: Request, owner: str = Depends(local_owner)):
    attempt = plan.Attempt(f"http://127.0.0.1:{request.url.port or 80}{CALLBACK}")
    with lock:
        for key in list(attempts):
            if attempts[key].expires <= time.monotonic():
                attempts.pop(key)
        attempts[owner] = attempt
        connection = connections.get(owner)
    return {"url": attempt.authorization_url(connection.client_id if connection else None)}


@router.get("/chatgpt/callback", response_class=PlainTextResponse)
def callback(request: Request, owner: str = Depends(local_owner)):
    query = request.query_params
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    with lock:
        attempt = attempts.get(owner)
        if (attempt is None or attempt.expires <= time.monotonic()
                or not secrets.compare_digest(attempt.state.encode(), query.get("state", "").encode())):
            return PlainTextResponse("Invalid or expired sign-in. Return to PaperLab and try again.", 400, headers)
        attempt.expires = 0  # Consume state before any outbound call.
        previous = connections.get(owner)
    if query.get("error"):
        return PlainTextResponse("ChatGPT authorization was declined. Return to PaperLab.", 400, headers)
    client_id = query.get("client_id") or (previous.client_id if previous else "")
    if (not query.get("code") or not client_id.startswith("oaiapp_")
            or (previous and client_id != previous.client_id)):
        return PlainTextResponse("Incomplete ChatGPT authorization. Return to PaperLab.", 400, headers)
    try:
        tokens = plan.exchange(grant_type="authorization_code", client_id=client_id,
                               code=query["code"], code_verifier=attempt.verifier,
                               redirect_uri=attempt.redirect)
        claims = plan.verify_identity(tokens["id_token"], client_id, attempt.nonce)
        if previous and claims["sub"] != previous.subject:
            raise ValueError("Account changed")
        connection = plan.Connection(client_id, claims["sub"], claims.get("email", ""))
        connection.update(tokens)
    except Exception:
        return PlainTextResponse("ChatGPT connection failed. Check that you granted plan usage and try again.", 400, headers)
    with lock:
        if not is_authed(owner) or attempts.get(owner) is not attempt:
            return PlainTextResponse("A newer PaperLab sign-in superseded this request.", 409, headers)
        attempts.pop(owner)
        connections[owner] = connection
    return PlainTextResponse("ChatGPT connected. Close this tab and return to PaperLab.", headers=headers)


@router.get("/chatgpt/models")
def models(owner: str = Depends(local_owner)):
    connection = connections.get(owner)
    if not connection:
        return {"connected": False, "models": []}
    try:
        choices = connection.models()
    except Exception:
        raise HTTPException(502, "Could not load ChatGPT models. Check your plan or reconnect.") from None
    return {"connected": True, "email": connection.email, "models": choices}


@router.delete("/chatgpt/connection")
def disconnect(owner: str = Depends(local_owner)):
    connection = forget_connection(owner)
    confirmed = True
    if connection:
        try:
            confirmed = connection.revoke()
        except Exception:
            confirmed = False
    return {"connected": False, "revocationConfirmed": confirmed}


def forget_connection(owner: str | None):
    with lock:
        attempts.pop(owner, None)
        return connections.pop(owner, None)


class TagBody(BaseModel):
    provider: Literal["musespark", "chatgpt"] = "musespark"
    model: str = Field(default="", max_length=128)


@router.post("/{paper_id}/{question_number}")
def tag(paper_id: int, question_number: str, body: TagBody,
        owner: str = Depends(local_owner)):
    from run_topics import classify_question

    try:
        question_id = database.get_question_id(paper_id, question_number)
    except ValueError:
        raise HTTPException(404, "Question not found") from None
    if database.get_question_links(question_id):
        raise HTTPException(409, "This question already has tags.")
    infer = None
    if body.provider == "chatgpt":
        connection = connections.get(owner)
        if not connection:
            raise HTTPException(409, "Sign in with ChatGPT before tagging.")
        try:
            available = {model["id"] for model in connection.models()}
        except Exception:
            raise HTTPException(502, "ChatGPT models are unavailable. Reconnect and retry.") from None
        if body.model not in available:
            raise HTTPException(400, "Choose an available ChatGPT model.")
        def infer(messages):
            return connection.classify(messages, body.model)
    try:
        result = classify_question(paper_id, question_number, infer=infer)
    except Exception:
        raise HTTPException(502, "Tagging did not complete. Check the selected provider and retry.") from None
    if not result["ok"]:
        raise HTTPException(422, result["error"])
    bump_search_version()
    return result["assignment"]
