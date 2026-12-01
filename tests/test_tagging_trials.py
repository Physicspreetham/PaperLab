"""Exercise the production classifier on solved cases in an isolated archive.

Set PAPERLAB_LIVE_TAGGING_TRIAL=1 to score the configured model against the
same expectations instead of injecting its response.
"""
import json
import os
from types import SimpleNamespace

import pytest

import database
import directory_manager
import run_topics


@pytest.mark.parametrize("question,solution,codes,primary,difficulty,reason", [
    (
        "A ball is launched at speed u at 30 degrees and returns to launch level. Find its range.",
        "Apply the level-ground range formula R=u^2 sin(60 degrees)/g.",
        ["PH03.06"], "PH03.06", "Easy", None,
    ),
    (
        "A ball is launched horizontally at speed u from a tower of height h. Find the time and horizontal distance to landing.",
        "Set h=gt^2/2 from the different launch and landing heights. Then x=ut.",
        ["PH03.07"], "PH03.07", "Easy", None,
    ),
    (
        "Two projectiles are launched simultaneously from separated points in the same uniform gravitational field. Their flight durations T1 and T2 are given. Find the condition for collision while both are airborne.",
        "Subtract the two position vectors so gravity cancels. Set their relative displacement to zero, requiring initial relative velocity to be antiparallel to initial separation. The resulting time must lie between zero and min(T1,T2); the flight durations are supplied and need no calculation.",
        ["PH03.08"], "PH03.08", "Medium", None,
    ),
    (
        "Use the orientation shown in the missing figure to determine the image formed by the two mirrors.",
        "Use the angles from the figure to draw the rays.",
        [], None, None, "The essential mirror orientation is unavailable",
    ),
], ids=["level-ground", "tower", "relative-projectiles", "missing-figure"])
def test_tagging_trial(tmp_db, tmp_outputs, monkeypatch, question, solution,
                       codes, primary, difficulty, reason):
    database.init_topics()
    conn = database.get_connection()
    try:
        with conn:
            paper_id = conn.execute("INSERT INTO papers(paper_name) VALUES ('trial')").lastrowid
            question_id = conn.execute(
                "INSERT INTO questions(paper_id,question_number) VALUES (?,'1')", (paper_id,)
            ).lastrowid
    finally:
        conn.close()
    path = directory_manager.get_question_dir(paper_id, "1")
    path.mkdir(parents=True, exist_ok=True)
    (path / "question.tex").write_text(question, encoding="utf-8")
    (path / "solution.tex").write_text(solution, encoding="utf-8")
    numbers = {code: number for number, code in run_topics.topic_codes_by_number().items()}
    if os.getenv("PAPERLAB_LIVE_TAGGING_TRIAL") == "1":
        # Bound individual calls and disable retries for evaluation.
        client = run_topics.get_llm()
        client = client.__class__(**{
            "model": client.model_name, "base_url": client.openai_api_base,
            "api_key": client.openai_api_key, "timeout": 60, "max_retries": 0,
            "use_responses_api": client.use_responses_api,
            "reasoning_effort": client.reasoning_effort, "temperature": 0,
        })
        monkeypatch.setattr(run_topics, "get_llm", lambda: client)
        monkeypatch.setattr(run_topics, "invoke_with_retry", lambda llm, messages: llm.invoke(messages))
    else:
        payload = {
            "required_topics": [{"number": numbers[code], "evidence": solution} for code in codes],
            "difficulty": difficulty,
            "difficulty_reason": "Uses the stated solution steps" if difficulty else None,
            "review_reason": reason,
            "suggestion": None,
        }
        monkeypatch.setattr(run_topics, "get_llm", object)
        monkeypatch.setattr(run_topics, "invoke_with_retry",
                            lambda *_: SimpleNamespace(content=json.dumps(payload)))
    result = run_topics.classify_question(paper_id, "1")
    assert result["assignment"]["primary"] == primary, result
    assert result["difficulty"] == difficulty, result
    assert set(result["codes"]) == set(codes), result
    links = database.get_question_links(question_id)
    assert (links[0][0] if links else None) == primary
