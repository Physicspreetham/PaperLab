"""Local PDF comparison pilot for the selected archive baseline."""
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import database
from backend.deps import require_admin
from backend.routers.tagging import connections, local_owner
from run_chatgpt_pilot import sha

router = APIRouter(dependencies=[Depends(require_admin)])
ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "tmp" / "pilot-paper-12"
runs = {}
lock = threading.Lock()


class PilotBody(BaseModel):
    model: str = Field(min_length=1, max_length=128)


def process(work, token):
    try:
        subprocess.run(
            [sys.executable, str(ROOT / "run_chatgpt_pilot.py"), str(work)],
            input=token + "\n", text=True, cwd=ROOT, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=2700, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        (work / "report.json").write_text(
            json.dumps({"status": "failed", "error": "Pilot worker stopped or timed out."}),
            encoding="utf-8",
        )


@router.post("/12", status_code=202)
def start(body: PilotBody, owner: str = Depends(local_owner)):
    connection = connections.get(owner)
    if connection is None:
        raise HTTPException(409, "Connect your ChatGPT plan before starting the pilot.")
    try:
        if body.model not in {item["id"] for item in connection.models()}:
            raise HTTPException(400, "Choose a model from your ChatGPT account.")
        token = connection.bearer()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "ChatGPT plan is unavailable. Reconnect and retry.") from None

    baseline_path = PILOT / "baseline.json"
    paper = database.get_paper(12)
    if not baseline_path.is_file() or paper is None:
        raise HTTPException(404, "Paper 12 baseline is unavailable.")
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    spec = {"model": body.model, "baseline": baseline}
    with lock:
        previous = runs.get(owner)
        if previous and not (previous / "report.json").is_file():
            raise HTTPException(409, "Paper 12 pilot is already running.")
        work = PILOT / uuid4().hex
        sources = work / "sources"
        sources.mkdir(parents=True)
        for part in ("question", "solution"):
            key = f"{part}_pdf_path"
            source = Path(paper[key]) if paper[key] else None
            if not source or not source.is_file() or sha(source) != baseline["source_hashes"][key]:
                raise HTTPException(409, f"The {part} PDF differs from the saved baseline.")
            destination = sources / f"{part}.pdf"
            shutil.copyfile(source, destination)
            if sha(destination) != baseline["source_hashes"][key]:
                raise HTTPException(409, f"The {part} PDF changed while preparing the pilot.")
            spec[part] = str(destination)
        (work / "input.json").write_text(json.dumps(spec), encoding="utf-8")
        runs[owner] = work
        threading.Thread(target=process, args=(work, token), daemon=True).start()
    return {"status": "running"}


@router.get("/12")
def status(owner: str = Depends(local_owner)):
    work = runs.get(owner)
    if work is None:
        return {"status": "idle"}
    report = work / "report.json"
    if not report.is_file():
        return {"status": "running"}
    try:
        return {**json.loads(report.read_text(encoding="utf-8")), "run_folder": str(work)}
    except json.JSONDecodeError:
        return {"status": "running"}
