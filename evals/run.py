"""Collect answers for the task set from any agent that reads a prompt on stdin.

    python evals/run.py --agent "my-agent --print" --out with-skill.json

The command runs once per task with the prompt on stdin, in a new folder of its own that holds
only the input files of the task. The answer is the last JSON object in the output that has the
key the task asks for. Run it twice, with and without the Skill installed in that agent, and
compare the two files with `score.py tasks A.json --baseline B.json`.
Only the standard library is used, so any Python runs this.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANSWER_KEYS = {"structure": "smiles", "number": "value", "safety": "hazard"}  # every other kind: a CDXML path


def json_objects(text: str) -> list[dict]:
    """Every JSON object in a text, also inside code fences and inside the strings of an envelope."""
    decoder, found, position = json.JSONDecoder(), [], 0
    while (position := text.find("{", position)) >= 0:
        try:
            value, position = decoder.raw_decode(text, position)
        except (ValueError, RecursionError):
            position += 1
            continue
        pending = [value]
        while pending:
            item = pending.pop(0)
            if isinstance(item, dict):
                found.append(item)
                pending += item.values()
            elif isinstance(item, list):
                pending += item
            elif isinstance(item, str) and "{" in item:
                found += json_objects(item)
    return found


def answer_in(text: str, key: str) -> dict | None:
    return next((item for item in reversed(json_objects(text)) if key in item), None)


def agent_command(text: str) -> list[str]:
    """Split a command as the user's shell does and find its program on PATH."""
    if sys.platform == "win32":  # backslashes are part of a path here
        words = [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word
                 for word in shlex.split(text, posix=False)]
    else:
        words = shlex.split(text)
    if not words:
        raise ValueError("the agent command is empty")
    return [shutil.which(words[0]) or words[0], *words[1:]]


def call(command: list[str], prompt: str, folder: Path, timeout: float) -> tuple[str, str | None]:
    """The output of one agent call, and why it failed (None when it did not)."""
    try:
        process = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                   start_new_session=os.name != "nt")
    except OSError as exc:
        return "", f"could not start: {exc}"
    try:
        output, errors = process.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_tree(process)
        return "", f"no answer within {timeout:g} s"
    if process.returncode:
        last = next((line.strip() for line in reversed(errors.splitlines()) if line.strip()), "nothing on stderr")
        return output, f"exit code {process.returncode}: {last[:300]}"
    return output, None


def stop_tree(process: subprocess.Popen) -> None:
    """Stop an agent together with the programs it started, which would keep its output open."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.communicate()


def collect(tasks: list[dict], command: list[str], timeout: float, workdir: Path) -> dict:
    answers, failures = {}, {}
    for task in tasks:
        name, folder = task["id"], workdir / task["id"]
        folder.mkdir(parents=True)
        for source in task.get("inputs", []):
            shutil.copyfile(HERE / source, folder / Path(source).name)
        output, failure = call(command, task["prompt"], folder, timeout)
        answers[name] = answer_in(output, ANSWER_KEYS.get(task["kind"], "cdxml"))
        if answers[name] is None and failure:
            failures[name] = failure
        if answers[name] is None:
            print(f"{name}: {failure or 'the output holds no JSON answer'}", file=sys.stderr)
    return {"workdir": str(workdir), "answers": answers, "failures": failures}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agent", required=True, help="command that reads one prompt on stdin; use absolute paths")
    parser.add_argument("--out", required=True, type=Path, help="new answers file")
    parser.add_argument("--workdir", type=Path,
                        help="new folder outside this repository for the task folders (default: a temporary folder)")
    parser.add_argument("--timeout", type=float, default=600, help="seconds for one task (default 600)")
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error(f"{args.out} exists; name a new file")
    workdir = args.workdir.resolve() if args.workdir else Path(tempfile.mkdtemp(prefix="chemdraw-evals-")).resolve()
    if workdir.is_relative_to(HERE.parent):
        parser.error(f"{workdir} is inside the repository, where the agent finds the Skill and the reference answers")
    if workdir.exists() and any(workdir.iterdir()):
        parser.error(f"{workdir} is not empty; each run needs a new folder")
    tasks = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
    run = collect(tasks, agent_command(args.agent), args.timeout, workdir)
    args.out.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    answered = sum(value is not None for value in run["answers"].values())
    print(f"{answered} of {len(tasks)} tasks answered, {len(run['failures'])} agent calls failed -> {args.out}")
    print(f"Task folders: {workdir}")
    return 0 if answered else 1


if __name__ == "__main__":
    sys.exit(main())
