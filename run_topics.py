"""Node 3 runner: classify questions (difficulty + topics + suggestion).

Multimodal LLM job. Input per question: question.tex + solution.tex and referenced diagrams plus
the numbered 296-subtopic reference list. Output: topic indices in
priority order, difficulty, optional suggestion -- written as src='auto'
rows (human picks are never touched).

Usage:
    python run_topics.py [paper_id] [question_number] [--limit N] [--refill]

Defaults: every question with no human topics and no auto topics yet.
--refill also redoes auto-tagged ones. Nothing here blocks extraction.
"""

from __future__ import annotations

import os
import json
import re
import sys
import time
from pathlib import Path

import config  # noqa: F401 -- must be first: pins env from config.yaml + .env
import database
import directory_manager
from teaching_order import select_primary, CLASSIFIER_VERSION
from llm import get_llm, invoke_with_retry

PROMPTS_DIR = Path(__file__).parent / "prompts"
LEGACY_TOPIC_CODES = ("PH03.02",)

# Politeness gap between consecutive LLM calls (seconds; env override).
# Sequential bulk runs (20+ questions/paper) stay far from per-minute
# rate limits, so invoke_with_retry's backoff stays a safety net that
# almost never fires instead of a routine event. Negligible next to
# the 3-15s each call already takes.
PACE_SEC = float(os.environ.get("TOPICS_PACE_SEC", "1.0"))

TOPICS_RE = re.compile(r"^TOPICS:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
DIFF_RE = re.compile(r"^DIFFICULTY:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
SUGG_RE = re.compile(r"^SUGGESTION:\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def build_topic_catalog() -> list[tuple[str, str]]:
    """Return codes and prompt entries from one snapshot of the syllabus."""
    database.init_topics()
    conn = database.get_connection()
    try:
        rows = conn.execute(
            "SELECT code, parent, level, name, descr FROM topics ORDER BY rowid"
        ).fetchall()
    finally:
        conn.close()
    by_code = {r["code"]: r for r in rows}
    boundaries = json.loads((PROMPTS_DIR / "topic_boundaries.json").read_text(encoding="utf-8"))
    out = []
    for r in rows:
        if r["level"] != "subtopic" or r["code"] in LEGACY_TOPIC_CODES:
            continue
        parts, cur = [], r["code"]
        while cur is not None and cur in by_code:
            parts.append(by_code[cur]["name"])
            cur = by_code[cur]["parent"]
        path = " › ".join(reversed(parts))
        if r["descr"]:
            path += " | Scope: " + r["descr"]
        if r["code"] in boundaries:
            path += " | Classification boundary: " + boundaries[r["code"]]
        out.append((r["code"], path))
    return out


def build_topic_list() -> list[tuple[int, str]]:
    return [(number, path) for number, (_, path) in enumerate(build_topic_catalog(), 1)]


def topic_codes_by_number() -> dict[int, str]:
    """1-based number -> topic code (same order as build_topic_list)."""
    database.init_topics()
    conn = database.get_connection()
    try:
        codes = [r["code"] for r in conn.execute(
            "SELECT code FROM topics WHERE level = 'subtopic' ORDER BY rowid"
        ).fetchall() if r["code"] not in LEGACY_TOPIC_CODES]
    finally:
        conn.close()
    return {i + 1: c for i, c in enumerate(codes)}


def parse_topics_output(text: str, n_topics: int) -> dict:
    """Parse the strict 3-line reply; each field validated independently.

    Returns {numbers: [...], difficulty: Easy|Medium|Hard|None,
    suggestion: str|None, errors: [...]}. Invalid fields degrade to
    empty/None with an error note -- nothing raises.
    """
    errors: list[str] = []
    numbers: list[int] = []
    # Structured replies include evidence for each required concept. Legacy
    # replies remain readable for saved outputs and older integrations.
    if (text or "").strip().startswith("{"):
        try:
            payload = json.loads(text)
            required = payload["required_topics"]
            if not isinstance(required, list):
                raise ValueError("required_topics must be a list")
            evidence = []
            for item in required:
                if (not isinstance(item, dict) or type(item.get("number")) is not int
                        or not isinstance(item.get("evidence"), str)
                        or not item["evidence"].strip()):
                    raise ValueError("each required topic needs an integer number and evidence")
                evidence.append(f"{item['number']}: {item['evidence']}")
            legacy = ("TOPICS: " + (", ".join(str(t["number"]) for t in required) or "NONE")
                      + "\nDIFFICULTY: " + str(payload.get("difficulty") or "NONE")
                      + "\nSUGGESTION: " + str(payload.get("suggestion") or "NONE"))
            result = parse_topics_output(legacy, n_topics)
            result["evidence"] = evidence
            for field in ("review_reason", "difficulty_reason"):
                value = payload.get(field)
                if value is not None and (not isinstance(value, str) or not value.strip()):
                    raise ValueError(f"{field} must be nonempty text or null")
                if value is not None:
                    result[field] = value.strip()
            return result
        except (ValueError, KeyError, TypeError) as exc:
            return {"numbers": [], "difficulty": None, "suggestion": None,
                    "errors": [f"Invalid classifier JSON: {exc}"]}
    m = TOPICS_RE.search(text or "")
    if m:
        raw = m.group(1).strip()
        if raw.upper() != "NONE":
            for tok in re.split(r"[,\s]+", raw):
                if not tok:
                    continue
                try:
                    v = int(tok)
                except ValueError:
                    errors.append(f"bad topic number {tok!r}")
                    continue
                if not 1 <= v <= n_topics:
                    errors.append(f"topic number {v} out of 1..{n_topics}")
                    continue
                if v not in numbers:
                    numbers.append(v)
    else:
        errors.append("missing TOPICS line")
    difficulty = None
    m = DIFF_RE.search(text or "")
    if m:
        d = m.group(1).strip().capitalize()
        if d in database.DIFFICULTY_VALUES:
            difficulty = d
        elif d.upper() != "NONE":
            errors.append(f"bad difficulty {m.group(1).strip()!r}")
    else:
        errors.append("missing DIFFICULTY line")
    suggestion = None
    m = SUGG_RE.search(text or "")
    if m:
        s = m.group(1).strip()
        if s.upper() != "NONE" and s:
            suggestion = s
    else:
        errors.append("missing SUGGESTION line")
    if not numbers and suggestion is None:
        errors.append("no topics and no suggestion: nothing to store")
    return {"numbers": numbers, "difficulty": difficulty,
            "suggestion": suggestion, "errors": errors}


def classification_figures(qdir, question_tex, solution_tex):
    """Supply referenced diagrams, confined to this question's figure folder."""
    import base64
    import io
    from PIL import Image
    blocks = []
    seen = set()
    folder = (qdir / 'figures').resolve()
    for side, text in [('Question', question_tex), ('Solution', solution_tex)]:
        for filename in re.findall(r'\\includegraphics(?:\[[^\]]*\])?\{figures/([^}]+)\}', text):
            if filename in seen:
                continue
            path = (folder / filename).resolve()
            if path.parent != folder or not re.fullmatch(r'[qs]fig\d+\.png', filename):
                raise ValueError('Invalid classification figure reference')
            if not path.is_file():
                raise ValueError(f'Classification figure missing: {filename}')
            with Image.open(path) as source:
                image = source.convert('RGB')
                image.thumbnail((1600, 1600))
                buffer = io.BytesIO()
                image.save(buffer, format='PNG')
            blocks.extend([{'type': 'text', 'text': f'{side} diagram: {filename}'},
                           {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')}}])
            seen.add(filename)
    return blocks


def classify_question(paper_id: int, question_number: str,
                      catalog: list[tuple[str, str]] | None = None, *, infer=None) -> dict:
    """Run the classifier for one question; write auto rows; return report."""
    from langchain_core.messages import HumanMessage, SystemMessage

    qdir = directory_manager.get_question_dir(paper_id, question_number)
    qtex = (qdir / "question.tex").read_text(encoding="utf-8") \
        if (qdir / "question.tex").is_file() else ""
    stex = (qdir / "solution.tex").read_text(encoding="utf-8") \
        if (qdir / "solution.tex").is_file() else ""
    if not qtex.strip():
        return {"ok": False, "error": "question.tex missing/empty"}
    if not stex.strip():
        assignment = select_primary([])
        assignment["reason"] = "Solution missing/empty; required concepts need review"
        database.save_topic_classification(
            database.get_question_id(paper_id, question_number), assignment, {}, CLASSIFIER_VERSION)
        return {"ok": True, "numbers": [], "codes": [], "difficulty": None,
                "suggestion": assignment["reason"], "errors": [],
                "assignment": assignment, "elapsed_sec": 0.0}
    if catalog is None:
        catalog = build_topic_catalog()
    topic_lines = [f"Topic {number} — {path}"
                   for number, (_, path) in enumerate(catalog, 1)]
    system = (PROMPTS_DIR / "topic_prompt.md").read_text(encoding="utf-8")
    messages = [
        SystemMessage(content=system),
        HumanMessage(content="REFERENCE SUBTOPICS (stable numbering):\n"
                     + "\n".join(topic_lines)),
        HumanMessage(content=f"QUESTION {question_number}:\n{qtex}\n\n"
                     f"SOLUTION:\n{stex}"),
    ]
    figures = classification_figures(qdir, qtex, stex)
    if figures:
        messages.append(HumanMessage(content=figures))
    t0 = time.time()
    response = invoke_with_retry(get_llm(), messages) if infer is None else infer(messages)
    elapsed = time.time() - t0
    text = getattr(response, "content", "") or ""
    parsed = parse_topics_output(text, len(topic_lines))
    if "evidence" not in parsed:
        parsed["errors"].append("Classifier must return structured topic evidence")
    if parsed["difficulty"] and not parsed.get("difficulty_reason"):
        parsed["errors"].append("Difficulty requires a reasoning explanation")
        parsed["difficulty"] = None
    usage = getattr(response, "usage_metadata", None) or {}
    in_det = usage.get("input_token_details", None) or {}
    out_det = usage.get("output_token_details", None) or {}
    if infer is None:
        database.log_token_usage(
            paper_id, "topics",
            input_tokens=usage.get("input_tokens", 0),
            cache_read=in_det.get("cache_read", 0),
            output_tokens=usage.get("output_tokens", 0),
            reasoning_tokens=out_det.get("reasoning", 0),
        )
    qid = database.get_question_id(paper_id, question_number)
    codes = [catalog[number - 1][0] for number in parsed["numbers"]]
    assignment = select_primary(codes)
    # A malformed/partial reply cannot safely determine the latest concept.
    if parsed["errors"]:
        assignment.update(status="needs_review", primary=None,
                          reason="; ".join(parsed["errors"]))
    elif parsed.get("review_reason"):
        assignment.update(status="needs_review", primary=None,
                          reason=parsed["review_reason"])
    database.save_topic_classification(qid, assignment, parsed, CLASSIFIER_VERSION)
    # Suggestion is write-only-when-spoken: auto never clears human text.
    # only_fill: a human difficulty grade is never overwritten.
    database.set_question_difficulty(
        paper_id, question_number, parsed["difficulty"],
        topic_suggestion=parsed["suggestion"], only_fill=True,
    )
    return {"ok": True, "numbers": parsed["numbers"], "codes": codes,
            "assignment": assignment,
            "difficulty": parsed["difficulty"],
            "suggestion": parsed["suggestion"],
            "errors": parsed["errors"], "elapsed_sec": round(elapsed, 1)}


def targets(paper_id: int | None = None, refill: bool = False) -> list[tuple]:
    """[(paper_id, question_number)] needing classification.

    Skips questions with any human topics. Without --refill also skips
    questions that already have auto topics.
    """
    conn = database.get_connection()
    try:
        if paper_id is None:
            qs = conn.execute(
                "SELECT paper_id, question_number FROM questions "
                "ORDER BY paper_id, id").fetchall()
        else:
            qs = conn.execute(
                "SELECT paper_id, question_number FROM questions "
                "WHERE paper_id = ? ORDER BY id", (paper_id,)).fetchall()
        out = []
        for r in qs:
            qid = conn.execute(
                "SELECT id FROM questions WHERE paper_id = ? AND question_number = ?",
                (r["paper_id"], r["question_number"])).fetchone()["id"]
            links = conn.execute(
                "SELECT src FROM question_topics WHERE question_id = ?",
                (qid,)).fetchall()
            srcs = {x["src"] for x in links}
            if "human" in srcs:
                continue
            if links and not refill:
                continue
            out.append((r["paper_id"], r["question_number"]))
        return out
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    paper_id = None
    only_qn = None
    limit = None
    refill = "--refill" in args
    args = [a for a in args if a != "--refill"]
    nums = [a for a in args if a != "--limit" and not a.startswith("--")]
    if "--limit" in args:
        try:
            limit = int(args[args.index("--limit") + 1])
        except (IndexError, ValueError):
            print("usage: run_topics.py [paper_id] [question] [--limit N] [--refill]")
            return 1
    if len(nums) >= 1:
        try:
            paper_id = int(nums[0])
        except ValueError:
            print(f"paper_id must be an integer, got {nums[0]!r}")
            return 1
    if len(nums) >= 2:
        only_qn = nums[1]
    if paper_id is not None and database.get_paper(paper_id) is None:
        print(f"paper_id {paper_id} does not exist")
        return 1
    todo = targets(paper_id, refill)
    if only_qn is not None:
        todo = [(p, q) for p, q in todo if q == only_qn]
        if not todo:
            print(f"nothing to do for {only_qn} (human-tagged or unknown?)")
            return 1
    if limit is not None:
        todo = todo[:limit]
    print(f"Node 3: {len(todo)} question(s) to classify")
    if not todo:
        return 0
    catalog = build_topic_catalog()
    ok = errs = 0
    t0 = time.time()
    last_call = 0.0
    for p, q in todo:
        gap = PACE_SEC - (time.time() - last_call)
        if gap > 0:
            time.sleep(gap)
        try:
            rep = classify_question(p, q, catalog)
        except Exception as exc:  # one bad question never stops the batch
            print(f"  [{p}/{q}] FAILED: {type(exc).__name__}: {exc}")
            errs += 1
            last_call = time.time()
            continue
        if rep.get("ok"):
            ok += 1
            print(f"  [{p}/{q}] topics={rep['codes']} "
                  f"diff={rep['difficulty']} "
                  f"sugg={'yes' if rep['suggestion'] else 'no'} "
                  f"{rep['elapsed_sec']}s"
                  + (f" parse-notes={rep['errors']}" if rep["errors"] else ""))
        else:
            errs += 1
            print(f"  [{p}/{q}] SKIPPED: {rep.get('error')}")
        last_call = time.time()
    print(f"done: {ok} classified, {errs} failed/skipped, "
          f"{time.time() - t0:.0f}s total")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
