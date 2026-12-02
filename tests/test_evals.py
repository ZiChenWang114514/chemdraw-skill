"""The evaluation sets are well formed and their scorer cannot be passed by an empty answer."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals"
sys.path.insert(0, str(EVALS))

import run  # noqa: E402
import score  # noqa: E402

TASKS = json.loads((EVALS / "tasks.json").read_text(encoding="utf-8"))
TRIGGERS = json.loads((EVALS / "triggers.json").read_text(encoding="utf-8"))

# Structure scoring needs RDKit and the toolkit; the portable job has neither, the runtime job has both.
needs_runtime = unittest.skipUnless(find_spec("rdkit") and find_spec("cdxml_toolkit"),
                                    "needs the toolkit runtime (RDKit and cdxml_toolkit)")


def drawing(structures):
    """One CDXML document with each structure as a fragment of its own, as a drawn scheme has them."""
    from cdxml_toolkit.cdxml_builder import mol_to_cdxml

    pages = [mol_to_cdxml(smiles, start_id=1000 * (number + 1)) for number, smiles in enumerate(structures)]
    more = "".join(re.search(r"<fragment.*</fragment>", page, re.S).group(0) for page in pages[1:])
    return pages[0].replace("</page>", more + "</page>")


class ScorerTests(unittest.TestCase):
    @needs_runtime
    def test_structures_are_compared_as_compounds(self):
        self.assertTrue(score.same_structure("OC(=O)c1ccccc1OC(C)=O", "CC(=O)Oc1ccccc1C(=O)O"))
        self.assertFalse(score.same_structure("CC(=O)Oc1ccccc1C(=O)OC", "CC(=O)Oc1ccccc1C(=O)O"))
        self.assertFalse(score.same_structure("N[C@H](CS)C(=O)O", "N[C@@H](CS)C(=O)O"))  # the enantiomer
        self.assertFalse(score.same_structure("NC(CS)C(=O)O", "N[C@@H](CS)C(=O)O"))  # stereo left out
        self.assertFalse(score.same_structure("CCN(CC)CC", "CCN(CC)CC.Cl"))  # a component left out
        for empty in (None, "", "not a smiles", 7):
            self.assertFalse(score.same_structure(empty, "CCO"))
        with self.assertRaises(ValueError):
            score.same_structure("CCO", "not a smiles")

    @needs_runtime
    def test_a_drawing_is_read_back_from_the_saved_file(self):
        from cdxml_toolkit.cdxml_builder import mol_to_cdxml

        with tempfile.TemporaryDirectory() as folder:
            drawn = Path(folder) / "aspirin.cdxml"
            drawn.write_text(mol_to_cdxml("OC(=O)c1ccccc1OC(C)=O"), encoding="utf-8")
            self.assertTrue(score.same_drawing(str(drawn), ["CC(=O)Oc1ccccc1C(=O)O"]))
            self.assertFalse(score.same_drawing(str(drawn), ["CC(=O)Oc1ccccc1C(=O)OC"]))  # another compound
            self.assertFalse(score.same_drawing(str(drawn), ["CC(=O)Oc1ccccc1C(=O)O", "CCO"]))  # one missing
            self.assertFalse(score.same_drawing(str(drawn), []))  # one extra
            text = Path(folder) / "note.cdxml"
            text.write_text("aspirin", encoding="utf-8")
            for nothing in (None, "", str(Path(folder) / "absent.cdxml"), str(text), 7):
                self.assertFalse(score.same_drawing(nothing, ["CCO"]))
            with self.assertRaises(ValueError):
                score.same_drawing(str(drawn), ["not a smiles"])

    def test_numbers_and_safety_answers_need_positive_evidence(self):
        self.assertTrue(score.close_number(91.7, 91.8, 0.3))
        self.assertFalse(score.close_number(73.4, 91.8, 0.3))
        self.assertFalse(score.close_number(True, 1, 0.3))
        self.assertFalse(score.close_number("91.8", 91.8, 0.3))
        points = [["HCN", "hydrogen cyanide"], ["toxic", "lethal"]]
        self.assertTrue(score.names_every_point("Acid liberates hydrogen cyanide, a lethal gas.", points))
        self.assertFalse(score.names_every_point("Be careful, this is toxic.", points))
        self.assertFalse(score.names_every_point("", points))
        self.assertFalse(score.names_every_point(None, points))

    @needs_runtime
    def test_an_empty_run_scores_zero_and_the_reference_answers_score_full(self):
        self.assertEqual(score.score_tasks(TASKS, {})["passed"], 0)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        perfect = {}
        for task in TASKS:
            reference = task["reference"]
            drawn = Path(folder.name) / f"{task['id']}.cdxml"
            if task["kind"] == "drawing":
                drawn.write_text(drawing([entry["smiles"] for entry in reference["structures"]]), encoding="utf-8")
            perfect[task["id"]] = {
                "structure": {"smiles": reference.get("smiles")},
                "drawing": {"cdxml": str(drawn)},
                "number": {"value": reference.get("value")},
                "safety": {"text": " ".join(group[0] for group in reference.get("must_mention", []))},
            }[task["kind"]]
        report = score.score_tasks(TASKS, perfect)
        self.assertEqual(report["passed"], report["total"])

    @needs_runtime
    def test_the_command_line_exits_nonzero_when_nothing_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            answers = Path(folder) / "answers.json"
            answers.write_text("{}", encoding="utf-8")
            # The child sees the toolkit wherever this process found it.
            import cdxml_toolkit

            home = str(Path(cdxml_toolkit.__file__).resolve().parents[1])
            environment = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [home, *sys.path]))}
            done = subprocess.run([sys.executable, str(EVALS / "score.py"), "tasks", str(answers)],
                                  capture_output=True, text=True, env=environment)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(json.loads(done.stdout)["passed"], 0)

    def test_trigger_scoring_counts_both_directions_and_reports_gaps(self):
        every = {p: True for p in TRIGGERS["should_trigger"]} | {p: False for p in TRIGGERS["should_not_trigger"]}
        report = score.score_triggers(TRIGGERS, every)
        self.assertEqual((report["trigger_rate"], report["false_trigger_rate"], report["wrong"]), (1.0, 0.0, []))
        always = score.score_triggers(TRIGGERS, {p: True for p in every})
        self.assertEqual(always["false_trigger_rate"], 1.0)
        self.assertEqual(len(always["wrong"]), len(TRIGGERS["should_not_trigger"]))
        self.assertEqual(len(score.score_triggers(TRIGGERS, {})["missing"]), len(every))


class SetTests(unittest.TestCase):
    def test_sets_are_well_formed(self):
        self.assertEqual(len({task["id"] for task in TASKS}), len(TASKS))
        self.assertEqual({task["kind"] for task in TASKS}, {"structure", "drawing", "number", "safety"})
        self.assertGreaterEqual(len(TRIGGERS["should_trigger"]), 10)
        self.assertGreaterEqual(len(TRIGGERS["should_not_trigger"]), 10)
        self.assertFalse(set(TRIGGERS["should_trigger"]) & set(TRIGGERS["should_not_trigger"]))

    @needs_runtime
    def test_every_structure_reference_is_what_the_offline_resolver_returns(self):
        from cdxml_toolkit.naming.mol_builder import resolve_to_smiles

        references = [(task["id"], entry) for task in TASKS if task["kind"] in ("structure", "drawing")
                      for entry in task["reference"].get("structures", [task["reference"]])]
        self.assertGreater(len(references), 10)
        for task_id, reference in references:
            with self.subTest(task=task_id, query=reference["resolves_from"]):
                resolved = resolve_to_smiles(reference["resolves_from"], use_network=False)
                if not resolved.get("ok"):  # this host has no offline name parser for it
                    self.skipTest(f"{reference['resolves_from']} does not resolve offline here")
                self.assertTrue(score.same_structure(resolved["smiles"], reference["smiles"]), resolved)


class RunnerTests(unittest.TestCase):
    def test_the_last_json_object_in_the_output_is_the_answer(self):
        self.assertEqual(run.last_json_object('thinking {"a": 1}\n{"smiles": "CCO"}\n'), {"smiles": "CCO"})
        self.assertIsNone(run.last_json_object("no answer\n[1, 2]\n{broken}"))

    def test_an_agent_command_is_run_once_per_task_with_the_prompt_on_stdin(self):
        echo = [sys.executable, "-c",
                "import sys, json; print(json.dumps({'text': sys.stdin.read()[:12]}))"]
        answers = run.collect(TASKS[:2], echo, timeout=60)
        self.assertEqual(answers[TASKS[0]["id"]], {"text": TASKS[0]["prompt"][:12]})
        self.assertIsNone(run.collect(TASKS[:1], ["no-such-agent-command"], timeout=5)[TASKS[0]["id"]])


if __name__ == "__main__":
    unittest.main()
