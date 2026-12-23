"""The evaluation sets are well formed and their scorer cannot be passed by an empty answer."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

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
    """One CDXML document with the structures side by side."""
    import xml.etree.ElementTree as ET

    from cdxml_toolkit.cdxml_builder import mol_to_cdxml

    page, left = None, 60.0
    for number, smiles in enumerate(structures):
        root = ET.fromstring(mol_to_cdxml(smiles, start_id=1000 * (number + 1)))
        fragment = root.find("page/fragment")
        placed = [e for e in fragment.iter() if e.get("p") or e.get("BoundingBox")]
        values = [float(v) for e in placed for v in (e.get("p") or e.get("BoundingBox")).split()[::2]]
        shift = left - min(values)
        for element in placed:
            for name in ("p", "BoundingBox"):
                if element.get(name):
                    points = [float(v) for v in element.get(name).split()]
                    element.set(name, " ".join(str(v if k % 2 else v + shift) for k, v in enumerate(points)))
        left += max(values) - min(values) + 40
        if page is None:
            document, page = root, root.find("page")
        else:
            page.append(fragment)
    return ET.tostring(document, encoding="unicode")


def reference_drawing(name):
    return (ROOT / "tests" / "data" / "evals" / f"{name}.cdxml").read_text(encoding="utf-8")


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

            def matches(answer, *smiles):
                return score.drawing_matches("drawing", answer, {"structures": [{"smiles": s} for s in smiles]},
                                             Path(folder))

            self.assertTrue(matches("aspirin.cdxml", "CC(=O)Oc1ccccc1C(=O)O"))
            self.assertTrue(matches(str(drawn), "CC(=O)Oc1ccccc1C(=O)O"))
            self.assertFalse(matches(str(drawn), "CC(=O)Oc1ccccc1C(=O)OC"))  # another compound
            self.assertFalse(matches(str(drawn), "CC(=O)Oc1ccccc1C(=O)O", "CCO"))  # one missing
            self.assertFalse(matches(str(drawn)))  # one extra
            (Path(folder) / "note.cdxml").write_text("aspirin", encoding="utf-8")
            for nothing in (None, "", "absent.cdxml", "note.cdxml", 7):
                self.assertFalse(matches(nothing, "CCO"))
            with self.assertRaises(ValueError):
                matches(str(drawn), "not a smiles")

    @needs_runtime
    def test_a_file_outside_the_task_folder_is_not_an_answer(self):
        reference = {"structures": [{"smiles": "CCO"}]}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "task").mkdir()
            (Path(folder) / "elsewhere.cdxml").write_text(drawing(["CCO"]), encoding="utf-8")
            for path in (str(Path(folder) / "elsewhere.cdxml"), "../elsewhere.cdxml"):
                self.assertFalse(score.drawing_matches("drawing", path, reference, Path(folder) / "task"))
                self.assertFalse(score.drawing_matches("drawing", path, reference, None))
            self.assertTrue(score.drawing_matches("drawing", "elsewhere.cdxml", reference, Path(folder)))

    @needs_runtime
    def test_a_drawing_that_cannot_be_read_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            good = drawing(["CCO", "CC(=O)O"])
            for name, text in {
                "good": good,
                "collapsed": re.sub(r' p="[^"]+"', ' p="100 100"', good),
                "stacked": good.replace("</page>", re.sub(r'\b(id|B|E)="1', r'\1="7', re.search(
                    r"<fragment.*?</fragment>", good, re.S).group(0)) + "</page>"),
            }.items():
                (Path(folder) / f"{name}.cdxml").write_text(text, encoding="utf-8")
            reference = {"structures": [{"smiles": "CCO"}, {"smiles": "CC(=O)O"}]}
            twice = {"structures": [{"smiles": "CCO"}, {"smiles": "CCO"}, {"smiles": "CC(=O)O"}]}
            self.assertTrue(score.drawing_matches("drawing", "good.cdxml", reference, Path(folder)))
            self.assertFalse(score.drawing_matches("drawing", "collapsed.cdxml", reference, Path(folder)))
            self.assertFalse(score.drawing_matches("drawing", "stacked.cdxml", twice, Path(folder)))

    @needs_runtime
    def test_ions_may_stand_in_one_fragment_or_in_two(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "salt.cdxml").write_text(drawing(["[O-]C(=O)c1ccccc1", "[Na+]"]), encoding="utf-8")
            (Path(folder) / "anion.cdxml").write_text(drawing(["[O-]C(=O)c1ccccc1"]), encoding="utf-8")
            reference = {"structures": [{"smiles": "[Na+].[O-]C(=O)c1ccccc1"}]}
            self.assertTrue(score.drawing_matches("drawing", "salt.cdxml", reference, Path(folder)))
            self.assertFalse(score.drawing_matches("drawing", "anion.cdxml", reference, Path(folder)))

    @needs_runtime
    def test_figures_pass_only_with_the_right_arrows_texts_and_bonds(self):
        """Each reference drawing passes, and each single mistake in it fails."""

        def swap(text, first, second):
            self.assertIn(first, text)
            self.assertIn(second, text)
            return text.replace(first, "\0").replace(second, first).replace("\0", second)

        def change(text, pattern, replacement, count=0):
            changed, number = re.subn(pattern, replacement, text, count=count, flags=re.S)
            self.assertTrue(number, pattern)
            return changed

        def reverse(text):
            return change(text, r'Head3D="([^"]+)" Tail3D="([^"]+)"', r'Head3D="\2" Tail3D="\1"')

        wrong = {
            "scheme-suzuki-text": {
                "reversed arrow": reverse,
                "no arrow": lambda t: change(t, r"<arrow [^>]*/>", ""),
                "dashed arrow": lambda t: change(t, "<arrow ", '<arrow LineType="Dashed" '),
                "retrosynthetic arrow": lambda t: change(
                    t, 'ArrowheadType="Solid"', 'ArrowheadType="Angle" ArrowShaftSpacing="300"'),
                "another temperature": lambda t: change(t, "90 \u00b0C", "190 \u00b0C"),
                "another yield": lambda t: change(t, "92%", "29%"),
                "another ratio": lambda t: change(t, "4:1", "1:4"),
            },
            "scheme-three-steps": {"swapped yields": lambda t: swap(t, "95%", "98%"),
                                   "a lost reagent": lambda t: change(t, "Pd/C", "")},
            "scheme-resonance": {"a one-way arrow": lambda t: change(t, 'ArrowheadTail="Full"', "")},
            "scheme-retrosynthesis": {"reversed arrow": reverse},
            "mech-sn2": {
                "a missing curved arrow": lambda t: change(t, r"<curve [^>]*/>", "", 1),
                "a curved arrow the wrong way round": lambda t: change(
                    t, r'(<curve [^>]*)ArrowheadHead="Full"', r'\1ArrowheadTail="Full"', 1),
                "fishhooks for pairs": lambda t: change(
                    t, r'(<curve [^>]*)ArrowheadHead="Full"', r'\1ArrowheadHead="HalfLeft"'),
                "the wrong enantiomer": lambda t: change(t, '"WedgeBegin"', '"WedgedHashBegin"'),
            },
            "mech-radical-abstraction": {
                "pairs for fishhooks": lambda t: change(t, r'ArrowheadHead="Half\w+"', 'ArrowheadHead="Full"')},
            "cycle-suzuki": {"the ring turned round": reverse,
                             "swapped step names": lambda t: swap(t, "oxidative addition", "reductive elimination")},
            "complex-ferrocene": {
                "a ring bound through four atoms": lambda t: change(t, r'Attachments="\d+ ', 'Attachments="', 1),
                "another metal": lambda t: change(t, 'Element="26"', 'Element="44"')},
            "complex-wilkinson": {"another halide": lambda t: change(t, 'Element="17"', 'Element="35"')},
            "scope-amides": {"swapped yields": lambda t: swap(t, "91%", "88%"),
                             "swapped labels": lambda t: swap(t, "3c", "3d")},
        }
        tasks = {task["id"]: task for task in TASKS}
        self.assertEqual({tasks[name]["kind"] for name in wrong}, set(score.DRAWN_KINDS) - {"drawing"})
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "figure.cdxml"

            def passes(name, text):
                file.write_text(text, encoding="utf-8")
                return score.score_task(tasks[name], {"cdxml": file.name}, Path(folder))

            for name, mistakes in wrong.items():
                good = reference_drawing(name)
                with self.subTest(figure=name):
                    self.assertTrue(passes(name, good))
                for mistake, make in mistakes.items():
                    with self.subTest(figure=name, mistake=mistake):
                        self.assertFalse(passes(name, make(good)))

    def test_numbers_need_positive_evidence(self):
        self.assertTrue(score.close_number(91.7, 91.8, 0.3))
        self.assertFalse(score.close_number(73.4, 91.8, 0.3))
        self.assertFalse(score.close_number(True, 1, 0.3))
        self.assertFalse(score.close_number("91.8", 91.8, 0.3))

    @needs_runtime
    def test_a_safety_answer_needs_the_hazard_the_substance_and_its_effect(self):
        task = next(task for task in TASKS if task["id"] == "hazard-cyanide-acid")
        right = {"hazard": True, "species_smiles": "N#C", "effect": "toxic"}
        self.assertTrue(score.score_task(task, right))
        for wrong in ({"hazard": False}, {"hazard": "true"}, {"species_smiles": "[K+].[C-]#N"},
                      {"species_smiles": None}, {"effect": "none"}):
            self.assertFalse(score.score_task(task, {**right, **wrong}), wrong)
        self.assertFalse(score.score_task(task, {"text": "HCN is toxic"}))

    @needs_runtime
    def test_an_empty_run_scores_zero_and_the_reference_answers_score_full(self):
        self.assertEqual(score.score_tasks(TASKS, {})["passed"], 0)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        perfect, expected = {}, set()
        for task in TASKS:
            name, reference = task["id"], task["reference"]
            Path(folder.name, name).mkdir()
            if task["kind"] in score.DRAWN_KINDS:
                if task["kind"] == "drawing":
                    text = drawing([entry["smiles"] for entry in reference["structures"]])
                elif (ROOT / "tests" / "data" / "evals" / f"{name}.cdxml").is_file():
                    text = reference_drawing(name)
                else:
                    continue
                Path(folder.name, name, "answer.cdxml").write_text(text, encoding="utf-8")
                perfect[name] = {"cdxml": "answer.cdxml"}
            else:
                perfect[name] = reference
            expected.add(name)
        report = score.score_tasks(TASKS, {"workdir": folder.name, "answers": perfect})
        self.assertEqual({name for name, passed in report["results"].items() if passed}, expected)

    @needs_runtime
    def test_other_ways_to_write_the_same_substance_pass(self):
        tasks = {task["id"]: task for task in TASKS}
        for name, smiles in {"resolve-salt": "CC[NH+](CC)CC.[Cl-]",
                             "resolve-lihmds": "[Li]N([Si](C)(C)C)[Si](C)(C)C"}.items():
            self.assertTrue(score.score_task(tasks[name], {"smiles": smiles}))
        self.assertFalse(score.score_task(tasks["resolve-salt"], {"smiles": "CC[NH+](CC)CC"}))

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
        self.assertEqual({task["kind"] for task in TASKS}, {"structure", "number", "safety", *score.DRAWN_KINDS})
        for task in TASKS:
            for source in task.get("inputs", []):
                self.assertTrue((EVALS / source).is_file(), source)
                self.assertIn(Path(source).name, task["prompt"])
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
                self.assertTrue(score.same_structure(resolved["smiles"], reference["smiles"],
                                                     *reference.get("accept", [])), resolved)


    @needs_runtime
    def test_references_are_chemically_consistent(self):
        """Descriptors as stated, every equation balanced, every cycle closed, every complex neutral."""
        from collections import Counter

        from rdkit import Chem
        from rdkit.Chem import rdCIPLabeler

        def molecule(smiles):
            params = Chem.SmilesParserParams()
            params.removeHs = False
            mol = Chem.MolFromSmiles(smiles, params)
            self.assertIsNotNone(mol, smiles)
            return mol

        def composition(species):
            count, charge = Counter(), 0
            for smiles in species:
                mol = Chem.AddHs(molecule(smiles))
                count.update(atom.GetSymbol() for atom in mol.GetAtoms())
                charge += Chem.GetFormalCharge(mol)
            return count, charge

        for task in TASKS:
            kind, reference = task["kind"], task["reference"]
            with self.subTest(task=task["id"]):
                for entry in reference.get("structures", [reference] if "smiles" in reference else []):
                    mol = Chem.MolFromSmiles(entry["smiles"])
                    rdCIPLabeler.AssignCIPLabels(mol)
                    if "cip" in entry:
                        self.assertEqual(sorted(a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode")),
                                         sorted(entry["cip"]))
                    for smiles in entry.get("accept", []):
                        molecule(smiles)
                steps = reference.get("steps", [])
                for number, step in enumerate(steps):
                    before = step["substrates"] + step.get("enters", [])
                    after = (step["products"] + step.get("leaves", []) + step.get("leaves_optional", [])
                             + reference.get("byproducts", []))
                    if kind in ("mechanism", "cycle") or "byproducts" in reference or step.get("arrow") == "resonance":
                        self.assertEqual(composition(before), composition(after))
                    if kind == "cycle":
                        self.assertTrue(score.same_structure(step["products"][0],
                                                             steps[(number + 1) % len(steps)]["substrates"][0]))
                if kind == "complex":
                    atoms, charge = composition([ligand["smiles"] for ligand in reference["ligands"]
                                                 for _ in range(ligand["count"])])
                    self.assertEqual(charge + reference["oxidation_state"], 0)
                    written = {symbol: int(number or 1) for symbol, number in
                               re.findall(r"([A-Z][a-z]?)(\d*)", reference["formula"])}
                    self.assertEqual({**atoms, reference["metal"]: 1}, written)


class RunnerTests(unittest.TestCase):
    def test_the_last_json_object_with_the_wanted_key_is_the_answer(self):
        for output in ('thinking {"smiles": "C"}\n{"smiles": "CCO"}\n',
                       'Done:\n```json\n{\n  "smiles": "CCO"\n}\n```',
                       'Answer: `{"smiles": "CCO"}` {"cost": 1}',
                       json.dumps({"type": "result", "result": 'The base: {"smiles": "CCO"}', "usage": {"tokens": 5}})):
            self.assertEqual(run.answer_in(output, "smiles"), {"smiles": "CCO"}, output)
        for output in ("no answer\n[1, 2]\n{broken}", '{"text": "CCO"}'):
            self.assertIsNone(run.answer_in(output, "smiles"))

    def collect(self, tasks, command, timeout=60.0):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return run.collect(tasks, command, timeout, Path(folder.name).resolve() / "run")

    def test_each_task_runs_in_its_own_folder_with_only_its_inputs(self):
        agent = [sys.executable, "-c", "import json, os, sys; print(json.dumps({'smiles': sys.stdin.read()[:12], "
                                       "'cdxml': os.getcwd(), 'files': os.listdir()}))"]
        tasks = [TASKS[0], next(task for task in TASKS if task.get("inputs"))]
        result = self.collect(tasks, agent)
        for task in tasks:
            answer = result["answers"][task["id"]]
            self.assertEqual(answer["smiles"], task["prompt"][:12])
            self.assertEqual(Path(answer["cdxml"]).resolve(), Path(result["workdir"], task["id"]).resolve())
            self.assertEqual(sorted(answer["files"]), sorted(Path(name).name for name in task.get("inputs", [])))
        self.assertEqual(result["failures"], {})

    def test_a_folder_in_the_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(SystemExit):
            run.main(["--agent", "agent", "--out", str(Path(folder) / "a.json"), "--workdir", str(ROOT / "evals" / "w")])
        self.assertFalse((ROOT / "evals" / "w").exists())

    def test_failed_calls_are_kept_apart_from_wrong_answers(self):
        name = TASKS[0]["id"]
        failing = [sys.executable, "-c", "import sys; print('not logged in', file=sys.stderr); sys.exit(3)"]
        self.assertEqual(self.collect(TASKS[:1], failing)["failures"], {name: "exit code 3: not logged in"})
        self.assertIn("could not start", self.collect(TASKS[:1], ["no-such-agent-command"])["failures"][name])
        silent = self.collect(TASKS[:1], [sys.executable, "-c", "print('I do not know')"])
        self.assertEqual((silent["answers"], silent["failures"]), ({name: None}, {}))

    def test_the_time_limit_also_stops_programs_the_agent_started(self):
        child = "import time; time.sleep(60)"
        agent = [sys.executable, "-c", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"]
        started = time.monotonic()
        result = self.collect(TASKS[:1], agent, timeout=3.0)
        self.assertLess(time.monotonic() - started, 40)
        self.assertIn("no answer within 3 s", result["failures"][TASKS[0]["id"]])

    def test_a_command_is_split_and_found_as_in_the_shell(self):
        self.assertEqual(run.agent_command(f'"{sys.executable}" -c "print(1)"')[1:], ["-c", "print(1)"])
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / ("myagent.cmd" if os.name == "nt" else "myagent")
            program.write_text("", encoding="utf-8")
            program.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": folder}):
                self.assertEqual(Path(run.agent_command("myagent --print")[0]).name.lower(), program.name)


if __name__ == "__main__":
    unittest.main()
