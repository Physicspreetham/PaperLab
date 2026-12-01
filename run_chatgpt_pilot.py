"""Isolated PDF pilot worker. The parent passes the OAuth token over stdin."""
import hashlib
import json
import os
import sys
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(baseline, output, numbers):
    expected = baseline["questions"]
    files = baseline["baseline_files"]
    rows = []
    for number in dict.fromkeys([*expected, *numbers]):
        base = output / number
        row = {"number": number, "in_baseline": number in expected, "in_pilot": number in numbers}
        for name in ("question.tex", "solution.tex"):
            path = base / name
            row[name] = ("missing" if not path.is_file() else
                         "exact" if files.get(f"{number}/{name}") == sha(path) else "different")
        prefix = f"{number}/figures/"
        original_figures = sorted(digest for name, digest in files.items() if name.startswith(prefix))
        pilot_figures = sorted(sha(p) for p in (base / "figures").iterdir() if p.is_file()) if (base / "figures").is_dir() else []
        row["figures"] = {"baseline_count": len(original_figures), "pilot_count": len(pilot_figures),
                          "same_content": original_figures == pilot_figures}
        rows.append(row)
    return {"same_question_order": expected == numbers, "questions": rows}


def main():
    work = Path(sys.argv[1]).resolve()
    token = sys.stdin.readline().strip()
    if not token:
        raise ValueError("Missing ChatGPT authorization")
    spec = json.loads((work / "input.json").read_text(encoding="utf-8"))
    os.environ.update(PHYSICS_ARCHIVE_DB=str(work / "pilot.sqlite"),
                      PHYSICS_OUTPUT_BASE=str(work / "Outputs"), DATA_ROOT=str(work / "data"))
    import database
    import directory_manager
    import graph
    import run_pipeline
    from pilot_model import PilotModel

    adapter = PilotModel(token, spec["model"])
    graph.get_llm = lambda: adapter
    baseline = spec["baseline"]
    report = {"paper_id": baseline["paper_id"], "model": spec["model"]}
    try:
        paper_id = database.register_paper(spec["question"], spec["solution"])
        result = run_pipeline.run_pipeline(paper_id, classify_topics=False)
        report.update(status=result["status"], elapsed_seconds=result["elapsed_sec"],
                      baseline_elapsed_seconds=baseline["saved_runtime_seconds"],
                      tokens=result["summary"]["total"])
        with database.get_connection() as conn:
            numbers = [r[0] for r in conn.execute(
                "SELECT question_number FROM questions WHERE paper_id=? ORDER BY id", (paper_id,))]
        report.update(compare(baseline, directory_manager.paper_dir(paper_id), numbers))
        if result["status"] != "done":
            report["error"] = database.get_paper(paper_id)["error"]
    except Exception as exc:
        report.update(status="failed", error=f"Pilot stopped during extraction ({type(exc).__name__}).")
    finally:
        adapter.client.close()
        report["model_turns"] = adapter.turn_metrics
        (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
