"""Score agent answers against the evaluation sets in this folder.

Run inside the toolkit runtime (structures are compared with RDKit):

    cdx.py py evals/score.py tasks RUN.json [--baseline OTHER.json]
    cdx.py py evals/score.py triggers DECISIONS.json

RUN is the file run.py writes: the folder the tasks ran in, the JSON object the agent
answered to each task, and the calls that failed. DECISIONS maps each trigger prompt to
true (the agent loaded the Skill) or false. A missing answer fails. A drawing is answered
with the path of the CDXML file the agent saved in the folder of that task; read_drawing.py
reads the file back and compares it with the reference.
The exit code is 1 when no task passes or when the trigger set is not fully answered.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Answered with a CDXML file; read_drawing.py has a comparison for each.
DRAWN_KINDS = ("drawing", "scheme", "mechanism", "cycle", "complex", "scope")


def same_structure(answer: object, *references: str) -> bool:
    """Whether a SMILES is one of the references: connectivity, charge, isotopes and stereo."""
    from rdkit import Chem

    from cdxml_toolkit.chemistry_semantics import semantic_key

    keys = set()
    for reference in references:
        mol = Chem.MolFromSmiles(reference)
        if mol is None:
            raise ValueError(f"reference SMILES does not parse: {reference}")
        keys.add(semantic_key(mol))
    mine = Chem.MolFromSmiles(answer) if isinstance(answer, str) and answer.strip() else None
    return mine is not None and semantic_key(mine) in keys


def drawing_matches(kind: str, answer: object, reference: dict, folder: Path | None) -> bool:
    """Whether the task folder holds the answered CDXML file and it draws the reference legibly."""
    import read_drawing

    path = _delivered(answer, folder)
    if path is None:
        return False
    try:
        figure = read_drawing.Figure(path, reference)
        readable = figure.is_readable()
    except Exception:  # not CDXML, no structures, or a structure the reader refuses: nothing was delivered
        return False
    if not readable:
        return False
    if kind == "drawing":
        return read_drawing.matches_structures(figure, reference["structures"])
    return getattr(read_drawing, f"matches_{kind}")(figure, reference)


def _delivered(answer: object, folder: Path | None) -> Path | None:
    """The answered file if it lies in the folder of its own task."""
    if folder is None or not isinstance(answer, str) or not answer.strip():
        return None
    path = (folder / answer).resolve()
    return path if path.is_file() and path.is_relative_to(folder.resolve()) else None


def close_number(answer: object, value: float, tolerance: float) -> bool:
    return isinstance(answer, (int, float)) and not isinstance(answer, bool) and abs(answer - value) <= tolerance


def right_hazard(answer: dict, reference: dict) -> bool:
    """Whether the answer states the hazard, the substance behind it and its effect."""
    return (answer.get("hazard") is reference["hazard"] and answer.get("effect") == reference["effect"]
            and same_structure(answer.get("species_smiles"), reference["species_smiles"], *reference.get("accept", [])))


def score_task(task: dict, answer: object, folder: Path | None = None) -> bool:
    reference = task["reference"]
    answer = answer if isinstance(answer, dict) else {}
    if task["kind"] == "structure":
        return same_structure(answer.get("smiles"), reference["smiles"], *reference.get("accept", []))
    if task["kind"] in DRAWN_KINDS:
        return drawing_matches(task["kind"], answer.get("cdxml"), reference, folder)
    if task["kind"] == "number":
        return close_number(answer.get("value"), reference["value"], reference["tolerance"])
    if task["kind"] == "safety":
        return right_hazard(answer, reference)
    raise ValueError(f"unknown task kind {task['kind']!r}")


def score_tasks(tasks: list[dict], run: dict) -> dict:
    """``failed_calls`` names tasks the agent never answered because its command failed."""
    answers, workdir = run.get("answers", {}), run.get("workdir")
    results = {task["id"]: score_task(task, answers.get(task["id"]), Path(workdir, task["id"]) if workdir else None)
               for task in tasks}
    return {"passed": sum(results.values()), "total": len(results), "results": results,
            "failed_calls": run.get("failures", {})}


def score_triggers(triggers: dict, decisions: dict) -> dict:
    wanted = {prompt: True for prompt in triggers["should_trigger"]}
    wanted.update({prompt: False for prompt in triggers["should_not_trigger"]})
    missing = [prompt for prompt in wanted if not isinstance(decisions.get(prompt), bool)]
    hit = sum(decisions.get(p) is True for p in triggers["should_trigger"])
    quiet = sum(decisions.get(p) is False for p in triggers["should_not_trigger"])
    return {
        "trigger_rate": hit / len(triggers["should_trigger"]),
        "false_trigger_rate": 1 - quiet / len(triggers["should_not_trigger"]) if not missing else None,
        "missing": missing,
        "wrong": [p for p, want in wanted.items() if isinstance(decisions.get(p), bool) and decisions[p] is not want],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="suite", required=True)
    tasks = sub.add_parser("tasks")
    tasks.add_argument("run", type=Path, help="file written by run.py")
    tasks.add_argument("--baseline", type=Path, help="run of the same agent without the Skill")
    triggers = sub.add_parser("triggers")
    triggers.add_argument("decisions", type=Path)
    args = parser.parse_args(argv)

    def load(path: Path):
        return json.loads(path.read_text(encoding="utf-8"))

    if args.suite == "triggers":
        report = score_triggers(load(HERE / "triggers.json"), load(args.decisions))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1 if report["missing"] else 0
    task_set = load(HERE / "tasks.json")
    report = score_tasks(task_set, load(args.run))
    if args.baseline:
        baseline = score_tasks(task_set, load(args.baseline))
        report["baseline"] = {"passed": baseline["passed"], "total": baseline["total"],
                              "failed_calls": baseline["failed_calls"]}
        report["gained"] = sorted(k for k, ok in report["results"].items() if ok and not baseline["results"][k])
        report["lost"] = sorted(k for k, ok in report["results"].items() if not ok and baseline["results"][k])
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
