from __future__ import annotations

import functools
import gzip
import importlib.util
from html import unescape
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import xml.etree.ElementTree as ET
from pathlib import Path
import unittest

try:
    from rdkit import Chem, RDLogger
    RDLogger.DisableLog("rdApp.*")
except ImportError:  # the portable suite runs without RDKit
    Chem = None


ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
PAGES = {"zh": SITE / "index.html", "en": SITE / "en" / "index.html"}
LAB_PAGES = {"zh": SITE / "lab" / "index.html", "en": SITE / "en" / "lab" / "index.html"}
WORDS = {"zh": SITE / "words.zh.js", "en": SITE / "words.en.js"}
DAILY_WORDS = {"zh": SITE / "daily.zh.js", "en": SITE / "daily.en.js"}
DAILY_SOURCES = ROOT / "tests" / "daily_sources.json"
HOME_BUDGET = 41_800   # gzip bytes: app.js, chem.js, editor.js and one words file; CI packs about 170 worse than a Mac
DAILY_BUDGET = 13_500  # gzip bytes of each daily.<language>.js, which the home page fetches only when the daily is opened
VALENCE = {"C": 4, "N": 3, "O": 2, "S": 2, "F": 1, "Cl": 1, "Br": 1}
NODE = shutil.which("node")


def molecules() -> dict:
    source = (SITE / "chem.js").read_text(encoding="utf-8")
    table = re.search(r"const MOLS = (\{.*?\n  \});", source, re.S).group(1)
    # The table is written as JSON with a trailing comma after the last entry.
    return json.loads(re.sub(r",(\s*\})\s*$", r"\1", table))


def hill_formula(molecule: dict) -> str:
    used = [0] * len(molecule["atoms"])
    for a, b, order in molecule["bonds"]:
        used[a] += order
        used[b] += order
    counts: dict[str, int] = {}
    for (symbol, _x, _y), bonds in zip(molecule["atoms"], used):
        counts[symbol] = counts.get(symbol, 0) + 1
        counts["H"] = counts.get("H", 0) + max(0, VALENCE[symbol] - bonds)
    rest = sorted(s for s in counts if s not in ("C", "H") and counts[s])
    order = ["C", "H", *rest] if counts.get("C") else sorted(s for s in counts if counts[s])
    return "".join(s + (str(counts[s]) if counts[s] > 1 else "") for s in order if counts[s])


class HeroEditorTests(unittest.TestCase):
    def test_molecule_table_matches_its_declared_formulas(self) -> None:
        table = molecules()
        self.assertGreaterEqual(len(table), 3)
        for name, molecule in table.items():
            with self.subTest(molecule=name):
                self.assertEqual(hill_formula(molecule), molecule["formula"])

    def test_molecule_geometry_fits_the_canvas_and_references_real_atoms(self) -> None:
        for name, molecule in molecules().items():
            with self.subTest(molecule=name):
                for symbol, x, y in molecule["atoms"]:
                    self.assertIn(symbol, VALENCE)
                    self.assertTrue(0 <= x <= 323 and 0 <= y <= 262, (symbol, x, y))
                for a, b, order in molecule["bonds"]:
                    self.assertTrue(0 <= a < len(molecule["atoms"]) and 0 <= b < len(molecule["atoms"]))
                    self.assertIn(order, (1, 2, 3))

    def test_both_pages_load_the_editor_with_matching_text_tables(self) -> None:
        table = molecules()
        keys = {}
        for language, path in PAGES.items():
            with self.subTest(page=language):
                html = path.read_text(encoding="utf-8")
                self.assertRegex(html, r'<script src="(\.\./)?editor\.js" defer></script>')
                table_words = words(language)
                keys[language] = table_words
                self.assertRegex(html, rf'<script src="(\.\./)?words\.{language}\.js" defer></script>')
                self.assertRegex(html, r'<script src="(\.\./)?chem\.js" defer></script>')
                self.assertEqual(set(table_words["names"]), set(table) | set(run_editor("console.log(JSON.stringify(Object.keys(E.STARTERS)))")))
                tabs = re.findall(r'data-mol="(\w+)"', html)
                self.assertEqual(tabs, list(table))
                for marker in ("ask", "resolve", "build", "readback"):
                    self.assertIn(f'data-log="{marker}"', html)
                for tool in ("move", "bond", "atom", "ring", "erase"):
                    self.assertIn(f'data-tool="{tool}"', html)
                    self.assertIn(tool, table_words["hint"])
                self.assertIn('id="doc-canvas"', html)
        self.assertEqual(keys["zh"].keys(), keys["en"].keys())
        self.assertEqual(keys["zh"]["hint"].keys(), keys["en"]["hint"].keys())

    def test_page_text_does_not_hide_the_real_commands(self) -> None:
        # The "How it works" command panels show output that was produced by the bundled runtime.
        for language, path in PAGES.items():
            with self.subTest(page=language):
                html = path.read_text(encoding="utf-8")
                self.assertEqual(html.count('<details class="cmd">'), 4)
                self.assertIn("cdx.py call resolve_name", html)
                self.assertIn("cdx.py chemscript-info aspirin.cdxml", html)


def run_editor(script: str):
    """Run a snippet against editor.js in Node (the file exports its pure functions) and return its JSON."""
    prelude = f"const E = require({json.dumps(str(SITE / 'chem.js'))});\n"
    done = subprocess.run([NODE, "-e", prelude + script], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(done.stdout)


def canonical(smiles: str) -> str:
    return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


def words(language: str) -> dict:
    """The interface words of one language: words.<language>.js is one JSON object behind an assignment."""
    source = WORDS[language].read_text(encoding="utf-8")
    return json.loads(source[source.index("{"):source.rindex("}") + 1])


def daily_words(language: str) -> dict:
    """daily.<language>.js holds one JSON object ({ names, tasks }) assigned to `daily` and merged into ChemWords."""
    source = DAILY_WORDS[language].read_text(encoding="utf-8")
    start = source.index("const daily = ") + len("const daily = ")
    return json.loads(source[start:source.index("\n};", start) + 2])


def daily_sources() -> dict:
    """Where every starter and daily molecule came from: PubChem CID and SMILES, the OPSIN reading of its name, the page behind its fact."""
    return json.loads(DAILY_SOURCES.read_text(encoding="utf-8"))


def key_shape(value):
    """The nested keys of a table, so the two languages can be compared without comparing their text."""
    if isinstance(value, dict):
        return {k: key_shape(v) for k, v in value.items()}
    return len(value) if isinstance(value, list) else None


@unittest.skipUnless(NODE, "Node.js runs the editor's exporters")
class EditorExportTests(unittest.TestCase):
    def test_smiles_export_describes_every_molecule_in_the_table(self) -> None:
        out = run_editor("console.log(JSON.stringify(Object.fromEntries(Object.keys(E.MOLS).map((n) => [n, E.toSmiles(E.load(n))]))));")
        self.assertEqual(set(out), set(molecules()))
        if Chem is None:
            self.skipTest("RDKit compares the SMILES")
        for name, smiles in out.items():
            with self.subTest(molecule=name):
                self.assertIsNotNone(Chem.MolFromSmiles(smiles), smiles)
                self.assertEqual(canonical(smiles), canonical(molecules()[name]["smiles"]))

    def test_smiles_export_handles_fragments_rings_and_over_valent_atoms(self) -> None:
        out = run_editor("""
const ring = { atoms: [0, 1, 2, 3, 4, 5].map((k) => ({ s: "C", x: k, y: 0 })), bonds: [0, 1, 2, 3, 4, 5].map((k) => ({ a: k, b: (k + 1) % 6, o: k % 2 ? 1 : 2 })) };
const salt = { atoms: [{ s: "C", x: 0, y: 0 }, { s: "Cl", x: 50, y: 0 }, { s: "O", x: 100, y: 0 }], bonds: [{ a: 0, b: 1, o: 1 }] };
const bad = { atoms: [{ s: "O", x: 0, y: 0 }, { s: "C", x: 1, y: 0 }, { s: "C", x: 2, y: 0 }, { s: "C", x: 3, y: 0 }], bonds: [{ a: 0, b: 1, o: 1 }, { a: 0, b: 2, o: 1 }, { a: 0, b: 3, o: 1 }] };
console.log(JSON.stringify([E.toSmiles(ring), E.toSmiles(salt), E.toSmiles(bad), E.toSmiles({ atoms: [], bonds: [] })]));
""")
        ring, salt, bad, empty = out
        self.assertIsNone(bad)
        self.assertEqual(empty, "")
        self.assertEqual(salt.count("."), 1)
        if Chem is not None:
            self.assertEqual(canonical(ring), "c1ccccc1")
            self.assertEqual(canonical(salt), canonical("CCl.O"))

    def test_cdxml_export_is_an_acs_1996_document_of_the_drawing(self) -> None:
        out = run_editor("console.log(JSON.stringify(Object.fromEntries(Object.keys(E.MOLS).map((n) => [n, E.toCdxml(E.load(n))]))));")
        numbers = {"C": "6", "N": "7", "O": "8", "S": "16", "F": "9", "Cl": "17", "Br": "35"}
        for name, text in out.items():
            molecule = molecules()[name]
            with self.subTest(molecule=name):
                self.assertTrue(text.startswith('<?xml version="1.0" encoding="UTF-8" ?>'))
                self.assertIn("<!DOCTYPE CDXML", text)
                root = ET.fromstring(text[text.index("<CDXML"):])
                self.assertEqual(root.get("BondLength"), "14.40")
                self.assertEqual(root.get("LabelFont"), "3")
                nodes, bonds = root.findall(".//n"), root.findall(".//b")
                self.assertEqual(len(nodes), len(molecule["atoms"]))
                self.assertEqual(len(bonds), len(molecule["bonds"]))
                for node, (symbol, _x, _y) in zip(nodes, molecule["atoms"]):
                    if symbol == "C":
                        self.assertIsNone(node.get("Element"))
                    else:
                        self.assertEqual(node.get("Element"), numbers[symbol])
                        self.assertTrue(node.find("t/s").text.startswith(symbol))
                lengths = []
                points = {node.get("id"): tuple(map(float, node.get("p").split())) for node in nodes}
                for bond, (_a, _b, order) in zip(bonds, molecule["bonds"]):
                    self.assertEqual(bond.get("Order"), None if order == 1 else str(order))
                    (x1, y1), (x2, y2) = points[bond.get("B")], points[bond.get("E")]
                    lengths.append(((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5)
                self.assertAlmostEqual(sum(lengths) / len(lengths), 14.4, delta=0.05)
                if Chem is not None:
                    read = Chem.MolsFromCDXML(text)
                    self.assertEqual(len(read), 1)
                    self.assertEqual(Chem.MolToSmiles(read[0]), canonical(molecule["smiles"]))

    def test_clean_up_restores_bond_lengths_and_keeps_the_drawing_on_the_canvas(self) -> None:
        out = run_editor("""
const result = {};
for (const name of Object.keys(E.MOLS)) {
  const g = E.load(name);
  const L = E.bondLength(g);
  let seed = 7;
  const rand = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647 - 0.5; };
  g.atoms.forEach((a) => { a.x += rand() * 30; a.y += rand() * 30; });
  const clean = E.cleanUp(g, L);
  const lengths = g.bonds.map((b) => Math.hypot(clean[b.a].x - clean[b.b].x, clean[b.a].y - clean[b.b].y) / L);
  result[name] = { worst: Math.max(...lengths.map((r) => Math.abs(r - 1))), xs: clean.map((p) => p.x), ys: clean.map((p) => p.y) };
}
console.log(JSON.stringify(result));
""")
        for name, r in out.items():
            with self.subTest(molecule=name):
                self.assertLess(r["worst"], 0.08)
                self.assertTrue(all(0 <= x <= 323 for x in r["xs"]) and all(0 <= y <= 262 for y in r["ys"]))


# What each challenge should end with: PubChem's SMILES for the named compound, cross-checked with
# `cdx.py call resolve_name`. Never edit one by hand; look the compound up again.
CHALLENGE_ANSWERS = {
    "salicylic": "O=C(O)c1ccccc1O",
    "aminophenol": "Nc1ccc(O)cc1",
    "acetanilide": "CC(=O)Nc1ccccc1",
    "phenylAcetate": "CC(=O)Oc1ccccc1",
    "theophylline": "Cn1c(=O)c2[nH]cnc2n(C)c1=O",
    "theobromine": "Cn1cnc2c1c(=O)[nH]c(=O)n2C",
    "paraxanthine": "Cn1c(=O)[nH]c2ncn(C)c2c1=O",
    "xanthine": "O=c1[nH]c(=O)c2[nH]cnc2[nH]1",
    "ibufenac": "CC(C)Cc1ccc(CC(=O)O)cc1",
    "protocatechuic": "O=Cc1ccc(O)c(O)c1",
    "fluoroacetanilide": "CC(=O)Nc1ccc(F)cc1",
    "vanillylAlcohol": "COc1cc(CO)ccc1O",
    "ibuprofenAmide": "CC(C)Cc1ccc(C(C)C(N)=O)cc1",
    "isovanillin": "COc1ccc(C=O)cc1O",
    "wintergreen": "COC(=O)c1ccccc1O",
    "ibuprofenMethyl": "COC(=O)C(C)c1ccc(CC(C)C)cc1",
    "vanillic": "COc1cc(C(=O)O)ccc1O",
    "ethylVanillin": "CCOc1cc(C=O)ccc1O",
    "veratraldehyde": "COc1ccc(C=O)cc1OC",
    "phenacetin": "CCOc1ccc(NC(C)=O)cc1",
}

# The constitutional isomers of each hunt set. A breadth-first build checks these counts independently.
ISOMER_COUNTS = {"C2H6O": 2, "C3H8O": 3, "C5H12": 3, "C6H14": 5, "C4H10O": 7, "C4H8": 5}


@unittest.skipUnless(NODE, "Node.js runs the editor's challenge checks")
class ChallengeTests(unittest.TestCase):
    def test_every_challenge_is_solved_by_its_moves_and_only_by_them(self) -> None:
        out = run_editor("""
const r = {};
for (const c of E.CHALLENGES) {
  const start = E.load(c.mol), solved = E.applyMoves(E.load(c.mol), c.solve);
  r[c.id] = { smiles: E.toSmiles(solved), solved: E.graphKey(solved) === E.challengeKey(c), start: E.graphKey(start) === E.challengeKey(c) };
}
console.log(JSON.stringify(r));
""")
        self.assertEqual(set(out), set(CHALLENGE_ANSWERS))
        for cid, r in out.items():
            with self.subTest(challenge=cid):
                self.assertTrue(r["solved"])
                self.assertFalse(r["start"])
                if Chem is not None:
                    self.assertEqual(canonical(r["smiles"]), canonical(CHALLENGE_ANSWERS[cid]))

    def test_every_solved_level_exports_cdxml_that_reads_back_as_its_compound(self) -> None:
        if Chem is None:
            self.skipTest("RDKit reads the exported CDXML")
        out = run_editor("""
const r = {};
for (const c of E.CHALLENGES) r[c.id] = E.toCdxml(E.targetOf(c));
console.log(JSON.stringify(r));
""")
        for cid, text in out.items():
            with self.subTest(challenge=cid):
                read = Chem.MolsFromCDXML(text)
                self.assertEqual(len(read), 1)
                self.assertEqual(Chem.MolToSmiles(read[0]), canonical(CHALLENGE_ANSWERS[cid]))

    def test_graph_key_ignores_layout_and_kekule_form_but_not_isomers(self) -> None:
        out = run_editor("""
const a = E.load("aspirin");
const moved = E.load("aspirin"); moved.atoms.forEach((p) => { p.x = p.x * 0.7 + 30; p.y = 200 - p.y; });
// The same benzene ring with its double bonds in the other Kekule positions.
const flipped = E.load("aspirin"); [4, 5, 6, 7, 8, 12].forEach((k) => { flipped.bonds[k].o = flipped.bonds[k].o === 2 ? 1 : 2; });
const iso = E.applyMoves(E.load("aspirin"), [["erase", 0], ["erase", 0], ["erase", 0]]);
const iso2 = E.applyMoves(E.load("aspirin"), [["erase", 0], ["erase", 0], ["erase", 0], ["grow", 9]]);
const iso3 = E.applyMoves(E.load("aspirin"), [["erase", 0], ["erase", 0], ["erase", 0], ["grow", 0]]);
console.log(JSON.stringify([E.graphKey(a) === E.graphKey(moved), E.graphKey(a) === E.graphKey(flipped), E.graphKey(iso2) === E.graphKey(iso3), E.graphKey(iso) === E.graphKey(a)]));
""")
        self.assertEqual(out, [True, True, False, False])

    def test_both_pages_describe_every_challenge(self) -> None:
        ids = set(CHALLENGE_ANSWERS)
        for language, path in PAGES.items():
            with self.subTest(page=language):
                table = words(language)["challenge"]
                tasks = daily_words(language)["tasks"]
                self.assertLessEqual(ids, set(tasks))
                for cid in ids:
                    entry = tasks[cid]
                    self.assertTrue(entry["name"] and entry["task"] and entry["hint"] and entry["fact"])
                for key in ("title", "hint", "skip", "next", "close", "done", "matches", "aim"):
                    self.assertIn(key, table)


@unittest.skipUnless(NODE, "Node.js runs the editor's daily checks")
class DailyMoleculeTests(unittest.TestCase):
    """The daily molecules that are not levels, and the starting skeletons they are built from."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.sources = daily_sources()
        cls.out = run_editor("""
const r = {};
const L = (list) => list.map((c) => c.id);
r.levels = E.CHALLENGES.length;
r.dailies = L(E.DAILIES);
r.levelIds = L(E.CHALLENGES);
r.starters = Object.keys(E.STARTERS);
r.mols = Object.keys(E.MOLS);
r.items = {};
for (const c of E.DAILIES) {
  const start = E.load(c.mol), solved = E.applyMoves(E.load(c.mol), c.solve);
  const info = E.analyse(solved);
  // The same moves as a visitor makes them: a grow is the bond tool on an atom and may be refused for lack of room.
  let g = E.load(c.mol), refused = -1;
  c.solve.forEach(([move, i, v], k) => {
    if (refused >= 0) return;
    if (move === "grow") { const plan = E.applyTool(g, "bond", { atom: i }); if (!plan || !plan.g) refused = k; else g = plan.g; }
    else if (move === "erase") g = E.applyTool(g, "erase", { atom: i }).g;
    else if (move === "element") g.atoms[i].s = v;
    else if (move === "order") g.bonds[i].o = v;
  });
  r.items[c.id] = {
    mol: c.mol, moves: c.solve.length, smiles: E.toSmiles(solved), cdxml: E.toCdxml(E.targetOf(c)),
    key: E.graphKey(solved), startKey: E.graphKey(start), over: info.over.some(Boolean), refused,
    replayed: refused < 0 && E.graphKey(g) === E.graphKey(solved), keys: Object.keys(c),
    inCanvas: solved.atoms.every((a) => a.x >= 8 && a.x <= E.W - 8 && a.y >= 8 && a.y <= E.H - 8),
  };
}
r.levelKeys = E.CHALLENGES.map((c) => E.challengeKey(c));
console.log(JSON.stringify(r));
""")

    def test_there_are_one_hundred_dailies_and_twenty_levels(self) -> None:
        self.assertEqual(self.out["levels"], 20)
        self.assertEqual(len(self.out["dailies"]), 100)
        self.assertEqual(set(self.out["dailies"]), set(self.sources["dailies"]))
        self.assertFalse(set(self.out["dailies"]) & set(self.out["levelIds"]))

    def test_every_daily_reaches_its_published_structure(self) -> None:
        for cid, item in self.out["items"].items():
            with self.subTest(daily=cid):
                self.assertFalse(item["over"])
                if Chem is not None:
                    self.assertEqual(canonical(item["smiles"]), canonical(self.sources["dailies"][cid]["smiles"]))

    def test_every_daily_exports_cdxml_that_reads_back_as_its_compound(self) -> None:
        if Chem is None:
            self.skipTest("RDKit reads the exported CDXML")
        for cid, item in self.out["items"].items():
            with self.subTest(daily=cid):
                read = Chem.MolsFromCDXML(item["cdxml"])
                self.assertEqual(len(read), 1)
                # Stereo is ignored on the site; CDXML coordinates may still imply a double-bond geometry.
                self.assertEqual(Chem.MolToSmiles(read[0], isomericSmiles=False), canonical(self.sources["dailies"][cid]["smiles"]))

    def test_the_sources_agree_with_opsin_and_name_a_page_for_every_fact(self) -> None:
        if Chem is None:
            self.skipTest("RDKit compares the structures")
        for group in ("starters", "dailies"):
            for cid, record in self.sources[group].items():
                with self.subTest(**{group: cid}):
                    self.assertIsInstance(record["cid"], int)
                    self.assertTrue(canonical(record["smiles"]))
                    opsin = record["opsin"]
                    if opsin is None:
                        self.assertTrue(record["opsinNote"])
                    else:
                        flat = lambda smiles: Chem.MolToSmiles(Chem.MolFromSmiles(smiles), isomericSmiles=False)
                        self.assertEqual(flat(opsin["smiles"]), flat(record["smiles"]))
                        self.assertIn(opsin["kind"], ("name", "iupac"))
                    if group == "dailies":
                        self.assertRegex(record["factUrl"], r"^https://(en\.wikipedia\.org/wiki/|pubchem\.ncbi\.nlm\.nih\.gov/compound/)\S+$")

    def test_all_one_hundred_and_twenty_molecules_differ_and_no_target_is_its_start(self) -> None:
        ids = self.out["levelIds"] + self.out["dailies"]
        self.assertEqual(len(set(ids)), 120)
        keys = self.out["levelKeys"] + [self.out["items"][d]["key"] for d in self.out["dailies"]]
        self.assertEqual(len(set(keys)), 120)
        for cid, item in self.out["items"].items():
            with self.subTest(daily=cid):
                self.assertNotEqual(item["key"], item["startKey"])

    def test_each_daily_takes_one_to_six_moves_from_a_start_the_page_can_show(self) -> None:
        starts = set()
        for cid, item in self.out["items"].items():
            with self.subTest(daily=cid):
                self.assertTrue(1 <= item["moves"] <= 6, item["moves"])
                self.assertIn(item["mol"], self.out["mols"] + self.out["starters"])
                self.assertEqual(item["keys"], ["id", "mol", "solve"])
                self.assertTrue(item["inCanvas"])
                starts.add(item["mol"])
        self.assertGreaterEqual(len(starts), 12)

    def test_every_solution_can_be_played_with_the_tools_without_running_out_of_room(self) -> None:
        for cid, item in self.out["items"].items():
            with self.subTest(daily=cid):
                self.assertEqual(item["refused"], -1)
                self.assertTrue(item["replayed"])

    def test_difficulty_is_mixed_through_the_list(self) -> None:
        # Hard ones (five or six moves) must not come in runs, in list order or in the order the days visit them.
        size = 120
        picks = self.out["levelIds"] + self.out["dailies"]
        moves = {c: 3 for c in self.out["levelIds"]}
        moves.update({d: self.out["items"][d]["moves"] for d in self.out["dailies"]})
        by_day = [moves[picks[(7 * (d + 1)) % size]] for d in range(size)]
        for name, order in (("list", [moves[i] for i in self.out["dailies"]]), ("days", by_day)):
            run = longest = 0
            for m in order:
                run = run + 1 if m >= 5 else 0
                longest = max(longest, run)
            self.assertLessEqual(longest, 3, name)

    def test_the_stride_is_coprime_with_the_cycle_and_the_cycle_has_no_repeat(self) -> None:
        out = run_editor("""
const ids = Array.from({ length: 120 }, (_, k) => E.dailyPick(new Date(Date.UTC(2026, 10, 1 + k)).toISOString().slice(0, 10)).id);
const first = E.dailyPick("2026-10-31").id, second = E.dailyPick("2026-11-01").id;
console.log(JSON.stringify({ ids, first, second, after: E.dailyPick("2027-02-28").id === E.dailyPick("2026-10-31").id, wrap: E.dailyPick("2027-02-28").id }));
""")
        import math
        self.assertEqual(math.gcd(7, 120), 1)
        self.assertEqual(len(set(out["ids"])), 120)
        self.assertEqual(out["first"], "xanthine")
        self.assertEqual(out["second"], "wintergreen")
        self.assertTrue(out["after"])

    def test_a_solved_daily_only_molecule_is_not_a_level(self) -> None:
        out = run_editor("""
globalThis.Chem = E;
globalThis.document = { querySelector: () => null };
require(%s);
const { solveDaily } = globalThis.ChemEditor;
const only = E.DAILIES[0], level = E.CHALLENGES[7];
const store = E.emptyStore();
const got = solveDaily(store, only, "2026-11-05", only.solve.length, false);
const kept = JSON.stringify(store);
const back = E.parseStore(kept);
const afterLevel = E.emptyStore();
solveDaily(afterLevel, level, "2026-11-06", level.solve.length, false);
console.log(JSON.stringify({
  got, levels: store.levels, solved: store.daily.solved, streak: store.daily.streak, back: JSON.stringify(back) === kept,
  badges: E.earned(store), isLevel: [E.isLevel(only.id), E.isLevel(level.id)], levelSaved: Object.keys(afterLevel.levels),
}));
""" % json.dumps(str(SITE / "editor.js")))
        self.assertEqual(out["got"], 3)
        self.assertEqual(out["levels"], {})
        self.assertEqual(out["solved"], {"2026-11-05": {"stars": 3, "moves": out["solved"]["2026-11-05"]["moves"]}})
        self.assertEqual(out["streak"], 1)
        self.assertTrue(out["back"])
        self.assertEqual(out["badges"], [])
        self.assertEqual(out["isLevel"], [False, True])
        self.assertEqual(out["levelSaved"], ["xanthine"])

    def test_the_starting_skeletons_are_laid_out_like_the_molecule_table(self) -> None:
        source = (SITE / "chem.js").read_text(encoding="utf-8")
        table = json.loads(re.sub(r",(\s*\})\s*$", r"\1", re.search(r"const STARTERS = (\{.*?\n  \});", source, re.S).group(1)))
        self.assertLessEqual(len(table), 20)
        self.assertEqual(set(table), set(self.sources["starters"]))
        self.assertFalse(set(table) & set(molecules()))
        for name, molecule in table.items():
            with self.subTest(starter=name):
                self.assertEqual(set(molecule), {"smiles", "formula", "atoms", "bonds"})
                self.assertEqual(hill_formula(molecule), molecule["formula"])
                xs = [x for _s, x, _y in molecule["atoms"]]
                ys = [y for _s, _x, y in molecule["atoms"]]
                self.assertTrue(min(xs) >= 60 and max(xs) <= 263 and min(ys) >= 60 and max(ys) <= 202, "room to grow")
                for symbol, x, y in molecule["atoms"]:
                    self.assertIn(symbol, VALENCE)
                    self.assertTrue(0 <= x <= 323 and 0 <= y <= 262)
                if Chem is not None:
                    self.assertEqual(canonical(molecule["smiles"]), canonical(self.sources["starters"][name]["smiles"]))
                    rd = Chem.MolFromSmiles(molecule["smiles"])
                    self.assertEqual(rd.GetNumAtoms(), len(molecule["atoms"]))
                    self.assertEqual(rd.GetNumBonds(), len(molecule["bonds"]))

    def test_load_reads_both_tables(self) -> None:
        out = run_editor("console.log(JSON.stringify([E.load('aspirin').atoms.length, E.load('benzene').atoms.length, E.load('purine').atoms.length]));")
        self.assertEqual(out, [13, 6, 9])

    def test_both_daily_word_files_describe_every_daily_and_starter(self) -> None:
        shapes = {}
        for language in DAILY_WORDS:
            with self.subTest(language=language):
                table = daily_words(language)
                shapes[language] = key_shape(table)
                self.assertEqual(set(table), {"tasks", "lab"})
                self.assertEqual(set(table["tasks"]), set(self.out["dailies"]) | set(CHALLENGE_ANSWERS))
                self.assertLessEqual(set(self.out["starters"]), set(words(language)["names"]))
                for entry in table["tasks"].values():
                    self.assertEqual(set(entry), {"name", "task", "hint", "fact"})
                    self.assertTrue(all(entry.values()))
        self.assertEqual(shapes["zh"], shapes["en"])

    def test_the_lab_loads_the_game_words_and_the_home_page_waits_for_the_daily(self) -> None:
        for language in ("zh", "en"):
            with self.subTest(language=language):
                self.assertRegex(LAB_PAGES[language].read_text(encoding="utf-8"), rf'<script src="(\.\./)*words\.{language}\.js" defer></script>\n<script src="(\.\./)*daily\.{language}\.js" defer></script>')
                self.assertNotIn(f"daily.{language}.js", PAGES[language].read_text(encoding="utf-8"))
                self.assertNotIn("lab", words(language))
                self.assertEqual(words(language)["challenge"]["tasks"], {})


@unittest.skipUnless(NODE, "Node.js runs the game logic")
class GameLogicTests(unittest.TestCase):
    def test_an_over_valent_drawing_never_matches_a_target(self) -> None:
        out = run_editor("""
const good = E.load("aspirin"), bad = E.load("aspirin");
bad.bonds[12].o = 2;  // the ring bond between the two substituted carbons: both now have five bonds
console.log(JSON.stringify([E.graphKey(good) === E.graphKey(bad), E.analyse(bad).over.some(Boolean)]));
""")
        self.assertEqual(out, [False, True])

    def test_graph_key_sees_a_difference_at_the_far_end_of_a_long_chain(self) -> None:
        out = run_editor("""
const chain = (n, end) => ({ atoms: Array.from({ length: n }, (_, k) => ({ s: k === n - 1 ? end : "C", x: k * 10, y: 0 })), bonds: Array.from({ length: n - 1 }, (_, k) => ({ a: k, b: k + 1, o: 1 })) });
// Fourteen-atom chains with the oxygen one place apart: only a walk the length of the chain separates them.
const a = chain(14, "O"), b = chain(14, "C"); b.atoms[12].s = "O";
const c = chain(14, "C"); c.atoms[11].s = "O";
console.log(JSON.stringify([E.graphKey(a) === E.graphKey(b), E.graphKey(b) === E.graphKey(c)]));
""")
        self.assertEqual(out, [False, False])

    def test_stars_reward_the_shortest_route_without_a_hint(self) -> None:
        out = run_editor("console.log(JSON.stringify([E.stars(3, 3, false), E.stars(2, 3, false), E.stars(4, 3, false), E.stars(3, 3, true), E.stars(9, 3, true)]));")
        self.assertEqual(out, [3, 3, 2, 1, 1])

    def test_daily_compound_changes_every_day_and_visits_all_of_them(self) -> None:
        out = run_editor("""
const days = Array.from({ length: E.CHALLENGES.length }, (_, k) => new Date(Date.UTC(2026, 10, 1 + k)).toISOString().slice(0, 10));
const ids = days.map((d) => E.dailyPick(d).id);
console.log(JSON.stringify({ ids, n: E.CHALLENGES.length, first: E.dailyNumber("2026-10-31"), later: E.dailyNumber("2027-01-01"), before: E.dailyPick("2020-01-01").id.length > 0 }));
""")
        self.assertEqual(len(set(out["ids"])), out["n"])
        self.assertTrue(all(a != b for a, b in zip(out["ids"], out["ids"][1:])))
        self.assertEqual(out["first"], 1)
        self.assertEqual(out["later"], 63)
        self.assertTrue(out["before"])

    def test_streak_counts_consecutive_local_days_across_month_and_year_ends(self) -> None:
        out = run_editor("""
const step = (d, day) => E.nextStreak(d, day);
const a = step({ last: "", streak: 0, best: 0 }, "2026-12-31");
const b = step(a, "2027-01-01");
const same = step(b, "2027-01-01");
const gap = step(b, "2027-01-03");
const leap = step({ last: "2028-02-28", streak: 4, best: 4 }, "2028-02-29");
console.log(JSON.stringify([a.streak, b.streak, same.streak, gap.streak, gap.best, leap.streak]));
""")
        self.assertEqual(out, [1, 2, 2, 1, 2, 5])

    def test_local_date_uses_the_visitors_calendar_day(self) -> None:
        self.assertEqual(run_editor('console.log(JSON.stringify(E.localDate(new Date(2027, 0, 5, 23, 59))));'), "2027-01-05")

    def test_shared_drawings_round_trip_and_hostile_links_are_refused(self) -> None:
        out = run_editor("""
const g = E.load("caffeine"), code = E.encodeDrawing(g), back = E.decodeDrawing(code);
const wrap = (x) => Buffer.from(JSON.stringify(x)).toString("base64url");
const ok = [[["C", 10, 10], ["O", 40, 40]], [[0, 1, 1]]];
const hostile = [
  "", "%%%", "null", wrap(null), wrap({}), wrap([[], []]), wrap([[["<img src=x onerror=alert(1)>", 10, 10]], []]),
  wrap([[["__proto__", 10, 10]], []]), wrap([[["constructor", 10, 10]], []]), wrap([[["C", "1", 10]], []]),
  wrap([[["C", 1e9, 10]], []]), wrap([[["C", NaN, 10]], []]), wrap([[["C", 10, 10]], [[0, 0, 1]]]),
  wrap([[["C", 10, 10]], [[0, 5, 1]]]), wrap([[["C", 10, 10], ["C", 40, 10]], [[0, 1, 4]]]),
  wrap([[["C", 10, 10], ["C", 40, 10]], [[0, 1, 1], [1, 0, 2]]]), wrap([[["C", 10, 10], ["C", 40, 10]], [[0.5, 1, 1]]]),
  wrap([Array.from({ length: 200 }, () => ["C", 10, 10]), []]), "A".repeat(100000),
];
console.log(JSON.stringify({ same: E.graphKey(back) === E.graphKey(g), ok: E.decodeDrawing(wrap(ok)) !== null, refused: hostile.map((h) => E.decodeDrawing(h)) }));
""")
        self.assertTrue(out["same"])
        self.assertTrue(out["ok"])
        self.assertEqual(out["refused"], [None] * len(out["refused"]))

    def test_saved_progress_survives_damage_and_ignores_what_it_does_not_know(self) -> None:
        out = run_editor("""
const empty = E.emptyStore();
const damaged = ["", "not json", "null", "[]", "{\\"v\\":99,\\"levels\\":{\\"salicylic\\":{\\"stars\\":3}}}"].map((t) => JSON.stringify(E.parseStore(t)) === JSON.stringify(empty));
const odd = E.parseStore(JSON.stringify({ v: 1, levels: { salicylic: { stars: 3, moves: 3 }, nothing: { stars: 3 }, xanthine: { stars: 9 } }, daily: { last: 5, streak: "x", best: -1 }, badges: ["first", "<b>"], hunt: { best: 900 }, isomers: { C5H12: ["%%%"], other: [] } }));
const s = E.emptyStore();
const r1 = E.record(s, "salicylic", { moves: 5, hinted: false });
const r2 = E.record(s, "salicylic", { moves: 3, hinted: false });
const r3 = E.record(s, "salicylic", { moves: 3, hinted: true });
console.log(JSON.stringify({ damaged, odd, r: [r1, r2, r3], kept: s.levels.salicylic }));
""")
        self.assertEqual(out["damaged"], [True] * 5)
        self.assertEqual(out["odd"]["levels"], {"salicylic": {"stars": 3, "moves": 3}})
        self.assertEqual(out["odd"]["badges"], ["first"])
        self.assertEqual(out["odd"]["daily"], {"last": "", "streak": 0, "best": 0, "solved": {}})
        self.assertEqual(out["odd"]["hunt"]["best"], 0)
        self.assertEqual(out["odd"]["isomers"], {})
        self.assertEqual(out["r"], [2, 3, 1])
        self.assertEqual(out["kept"], {"stars": 3, "moves": 3})

    def test_badges_follow_from_saved_progress(self) -> None:
        out = run_editor("""
const s = E.emptyStore();
const seen = [E.earned(s)];
E.record(s, "theophylline", { moves: 1, hinted: false });
seen.push(E.earned(s));
for (const id of ["theobromine", "paraxanthine", "xanthine"]) E.record(s, id, { moves: 9, hinted: true });
seen.push(E.earned(s));
for (const c of E.CHALLENGES) E.record(s, c.id, { moves: 9, hinted: true });
s.daily.best = 7; s.hunt.best = 8; s.exported = true; s.isomers.C2H6O = [E.encodeDrawing({ atoms: [{ s: "C", x: 10, y: 10 }], bonds: [] }), "b"];
seen.push(E.earned(s));
console.log(JSON.stringify({ seen, ids: E.BADGES }));
""")
        self.assertEqual(out["seen"][0], [])
        self.assertEqual(set(out["seen"][1]), {"first", "perfect"})
        self.assertIn("xanthines", out["seen"][2])
        self.assertEqual(set(out["seen"][3]), set(out["ids"]))
        self.assertLessEqual(len(out["ids"]), 8)
        for language in PAGES:
            self.assertEqual(set(daily_words(language)["lab"]["badges"]), set(out["ids"]))

    def test_every_hunt_round_has_one_findable_error(self) -> None:
        out = run_editor("""
const rounds = [], kinds = {};
for (let seed = 0; seed < 300; seed++) {
  for (const r of E.makeHunt(seed)) {
    kinds[r.kind] = (kinds[r.kind] || 0) + 1;
    rounds.push({ id: r.id, kind: r.kind, differs: E.graphKey(r.truth) !== E.graphKey(r.shown),
      hit: r.hot.atoms.length + r.hot.bonds.length,
      atomsOk: r.hot.atoms.every((i) => i >= 0 && i < r.shown.atoms.length && Number.isInteger(i)),
      bondsOk: r.hot.bonds.every((k) => k >= 0 && k < r.shown.bonds.length && Number.isInteger(k)),
      inCanvas: r.shown.atoms.every((a) => a.x >= 0 && a.x <= 323 && a.y >= 0 && a.y <= 262) });
  }
}
const size = new Set([0, 1, 2, 3].map((s) => E.makeHunt(s).length));
const repeat = JSON.stringify(E.makeHunt(42)) === JSON.stringify(E.makeHunt(42));
const distinct = new Set(E.makeHunt(7).map((r) => r.id)).size;
console.log(JSON.stringify({ rounds, kinds, size: [...size], repeat, distinct }));
""")
        self.assertEqual(out["size"], [8])
        self.assertTrue(out["repeat"])
        self.assertEqual(out["distinct"], 8)
        self.assertEqual(set(out["kinds"]), {"element", "ringN", "order", "extra", "missing", "valence"})
        for language in PAGES:
            self.assertEqual(set(daily_words(language)["lab"]["huntKinds"]), set(out["kinds"]))
        for round_ in out["rounds"]:
            self.assertTrue(round_["differs"], round_)
            self.assertGreater(round_["hit"], 0, round_)
            self.assertTrue(round_["atomsOk"] and round_["bondsOk"] and round_["inCanvas"], round_)

    def test_isomer_hunt_accepts_only_a_whole_valid_molecule_of_the_formula(self) -> None:
        out = run_editor("""
const line = (symbols) => ({ atoms: symbols.map((s, k) => ({ s, x: 40 + k * 40, y: 100 })), bonds: symbols.slice(1).map((_, k) => ({ a: k, b: k + 1, o: 1 })) });
const ethanol = line(["C", "C", "O"]), ether = line(["C", "O", "C"]);
const apart = line(["C", "C", "O"]); apart.bonds.pop();
const wrong = line(["C", "C", "C"]);
const over = line(["C", "C", "O"]); over.bonds.push({ a: 0, b: 2, o: 1 }, { a: 1, b: 2, o: 2 });
console.log(JSON.stringify({ sets: E.ISOMERS.map((s) => [s.formula, s.count]), a: E.isomerKey(ethanol, "C2H6O") === E.graphKey(ethanol), b: E.isomerKey(ether, "C2H6O") !== E.isomerKey(ethanol, "C2H6O"), apart: E.isomerKey(apart, "C2H6O"), wrong: E.isomerKey(wrong, "C2H6O"), over: E.isomerKey(over, "C2H6O") }));
""")
        self.assertEqual(dict(out["sets"]), ISOMER_COUNTS)
        self.assertTrue(out["a"] and out["b"])
        self.assertIsNone(out["apart"])
        self.assertIsNone(out["wrong"])
        self.assertIsNone(out["over"])

    @unittest.skipIf(Chem is None, "RDKit enumerates the isomers")
    def test_isomer_counts_are_complete_and_the_graph_key_separates_them(self) -> None:
        for formula, count in ISOMER_COUNTS.items():
            with self.subTest(formula=formula):
                found = enumerate_isomers(formula)
                self.assertEqual(len(found), count, sorted(found))
                graphs = [mol_graph(Chem.MolFromSmiles(smiles)) for smiles in sorted(found)]
                out = run_editor(f"console.log(JSON.stringify({json.dumps(graphs)}.map((g) => E.isomerKey(g, {json.dumps(formula)}))));")
                self.assertNotIn(None, out)
                self.assertEqual(len(set(out)), count)


def mol_graph(mol) -> dict:
    atoms = [{"s": a.GetSymbol(), "x": 20 + 30 * a.GetIdx(), "y": 40} for a in mol.GetAtoms()]
    Chem.Kekulize(mol, clearAromaticFlags=True)
    bonds = [{"a": b.GetBeginAtomIdx(), "b": b.GetEndAtomIdx(), "o": int(b.GetBondTypeAsDouble())} for b in mol.GetBonds()]
    return {"atoms": atoms, "bonds": bonds}


def enumerate_isomers(formula: str) -> set:
    """Every connected structure of a C/O formula, built one bond at a time and deduplicated by RDKit."""
    from rdkit.Chem.rdMolDescriptors import CalcMolFormula

    carbons = int(re.search(r"C(\d*)", formula).group(1) or 1)
    oxygens = int((re.search(r"O(\d*)", formula) or [0, 0])[1] or 1) if "O" in formula else 0
    symbols = ["C"] * carbons + ["O"] * oxygens
    limit = {"C": 4, "O": 2}
    order = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}
    seen, frontier, found = set(), {tuple()}, set()
    pairs = [(i, j) for i in range(len(symbols)) for j in range(i + 1, len(symbols))]
    while frontier:
        following = set()
        for bonds in frontier:
            table = dict(((i, j), o) for i, j, o in bonds)
            used = [sum(o for (i, j), o in table.items() if k in (i, j)) for k in range(len(symbols))]
            mol = Chem.RWMol()
            for symbol in symbols:
                mol.AddAtom(Chem.Atom(symbol))
            for (i, j), o in table.items():
                mol.AddBond(i, j, order[o])
            Chem.SanitizeMol(mol)
            smiles = Chem.MolToSmiles(mol)
            if smiles in seen:
                continue
            seen.add(smiles)
            if "." not in smiles and CalcMolFormula(mol) == formula:
                found.add(smiles)
            for i, j in pairs:
                o = table.get((i, j), 0)
                if o >= 3 or used[i] >= limit[symbols[i]] or used[j] >= limit[symbols[j]]:
                    continue
                grown = dict(table)
                grown[(i, j)] = o + 1
                following.add(tuple(sorted((a, b, c) for (a, b), c in grown.items())))
        frontier = following
    return found


class InteractionMarkupTests(unittest.TestCase):
    def pages(self) -> dict:
        return {language: path.read_text(encoding="utf-8") for language, path in PAGES.items()}

    def test_every_capability_has_an_example_request_and_a_filter_group(self) -> None:
        kinds = {}
        for language, html in self.pages().items():
            with self.subTest(page=language):
                caps = re.search(r'<dl class="caps">(.*?)</dl>', html, re.S).group(1)
                items = re.findall(r'<div data-kind="(\w+)">(.*?)</div>\n', caps, re.S)
                self.assertEqual(len(items), 19)
                for _kind, body in items:
                    self.assertIn('<details class="try">', body)
                    ask = re.search(r'<p class="ask">(.*?)</p>', body).group(1)
                    self.assertGreater(len(re.sub(r"<[^>]+>", "", ask)), 12)
                # Example requests come before the quick start, so the prerequisites are named ahead of them.
                note = html.index('class="try-note"')
                self.assertLess(note, html.index('<details class="try">'))
                self.assertIn('href="#start"', html[note:note + 300])
                self.assertIn("ChemDraw", html[note:note + 300])
                chips = re.findall(r'data-filter="(\w+)"', html)
                self.assertEqual(chips[0], "all")
                self.assertEqual(set(chips[1:]), {kind for kind, _ in items})
                kinds[language] = [kind for kind, _ in items]
        self.assertEqual(kinds["zh"], kinds["en"])

    def test_file_names_never_show_an_internal_id(self) -> None:
        out = run_editor('console.log(JSON.stringify(["aceticAcid", "aspirin", "phenylAcetate", "wintergreen-edited"].map(E.fileName)))')
        self.assertEqual(out, ["acetic-acid", "aspirin", "phenyl-acetate", "wintergreen-edited"])

    def test_cli_export_builds_a_portable_draw_command(self) -> None:
        out = run_editor('console.log(JSON.stringify([E.cliCommand("CC(=O)Oc1ccccc1C(=O)O", "aspirin"), E.cliCommand("CCO", "aceticAcid")]))')
        self.assertEqual(
            out,
            [
                'cdx.py draw --smiles "CC(=O)Oc1ccccc1C(=O)O" aspirin.cdxml --render',
                'cdx.py draw --smiles "CCO" acetic-acid.cdxml --render',
            ],
        )

    def test_both_pages_carry_the_same_interface_words(self) -> None:
        tables = {language: words(language) for language in PAGES}
        for language, table in tables.items():
            with self.subTest(page=language):
                for key in ("cleaned", "smiles", "copied", "cli", "cliCopied", "download", "noSmiles", "keys", "copyAsk", "copiedAsk", "run", "running", "rerun"):
                    self.assertIn(key, table)
                for key in ("open", "close", "prev", "next", "zoomIn", "zoomOut", "fit", "count", "hint"):
                    self.assertIn(key, table["lightbox"])
        self.assertEqual(key_shape(tables["zh"]), key_shape(tables["en"]))

    def test_editor_exposes_clean_up_and_export_controls(self) -> None:
        for language, html in self.pages().items():
            with self.subTest(page=language):
                for marker in ('data-tool-action="clean"', 'data-export="smiles"', 'data-export="cli"', 'data-export="cdxml"', 'class="progress"',
                               'class="challenge"', 'data-challenge-open', 'data-run'):
                    self.assertIn(marker, html)
                self.assertEqual(html.count("data-zoom"), 9)


class LabPageTests(unittest.TestCase):
    def test_lab_pages_are_a_linked_language_pair(self) -> None:
        for language, path in LAB_PAGES.items():
            with self.subTest(page=language):
                html = path.read_text(encoding="utf-8")
                base = "https://zichenwang114514.github.io/chemdraw-skill/"
                self.assertIn(f'<link rel="canonical" href="{base}{"en/" if language == "en" else ""}lab/">', html)
                self.assertIn(f'hreflang="zh-CN" href="{base}lab/"', html)
                self.assertIn(f'hreflang="en" href="{base}en/lab/"', html)
                self.assertRegex(html, r'<title>[^<]{10,60}</title>')
                self.assertIn('property="og:image"', html)
                for script in (f"words.{language}.js", "chem.js", "editor.js", "lab.js"):
                    self.assertRegex(html, rf'<script src="(\.\./)+{re.escape(script)}" defer></script>')
                self.assertIn('class="prereq-note"', html)
                self.assertIn("<noscript>", html)
                # The progress line tells visitors nothing leaves their browser.
                self.assertIn("data-privacy", html)

    def test_home_pages_lead_to_the_lab_and_search_engines_know_it(self) -> None:
        sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("<loc>https://zichenwang114514.github.io/chemdraw-skill/lab/</loc>", sitemap)
        self.assertIn("<loc>https://zichenwang114514.github.io/chemdraw-skill/en/lab/</loc>", sitemap)
        workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        self.assertIn("${base}lab/", workflow)
        self.assertIn("${base}en/lab/", workflow)
        for language, path in PAGES.items():
            with self.subTest(page=language):
                html = path.read_text(encoding="utf-8")
                self.assertIn('id="lab"', html)
                self.assertIn('href="lab/"', html)
                self.assertIn("data-daily", html)

    def test_pages_load_nothing_from_other_sites(self) -> None:
        for path in [*PAGES.values(), *LAB_PAGES.values()]:
            with self.subTest(page=str(path)):
                html = path.read_text(encoding="utf-8")
                self.assertEqual(re.findall(r'<(?:script|img|iframe)\b[^>]*\bsrc="https?:', html), [])
                self.assertEqual(re.findall(r'<link\b[^>]*rel="stylesheet"[^>]*href="https?:', html), [])
        for name in ("app.js", "chem.js", "editor.js", "lab.js"):
            source = (SITE / name).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"\b(fetch|XMLHttpRequest|sendBeacon|WebSocket|importScripts)\b", name)

    def test_script_weight_stays_within_budget(self) -> None:
        # GitHub Pages serves these compressed, so that is the weight a visitor pays for.
        size = lambda *names: sum(len(gzip.compress((SITE / n).read_bytes(), 9)) for n in names)
        for word_file in ("words.zh.js", "words.en.js"):
            self.assertLessEqual(size("app.js", "chem.js", "editor.js", word_file), HOME_BUDGET)
        self.assertLessEqual(size("lab.js"), 9_000)
        # The Lab's words and every task: one more request in the Lab, budgeted on its own.
        for daily_file in ("daily.zh.js", "daily.en.js"):
            self.assertLessEqual(size(daily_file), DAILY_BUDGET, daily_file)


class ToolPlanTests(unittest.TestCase):
    """applyTool is the one place a click's result is decided, so a preview cannot disagree with it."""

    def plan(self, tool: str, aim: dict, back: bool = False) -> dict:
        return run_editor(f"""
          const g = E.load("aspirin");
          const out = E.applyTool(g, {json.dumps(tool)}, {json.dumps(aim)}, {json.dumps(back)});
          console.log(JSON.stringify({{ before: g, out }}));
        """)

    def test_the_input_is_never_changed(self) -> None:
        for tool, aim in (("bond", {"atom": 0}), ("atom", {"atom": 0}), ("ring", {"atom": 0}), ("erase", {"atom": 0}), ("erase", {"bond": 0}), ("bond", {"bond": 0})):
            with self.subTest(tool=tool, aim=aim):
                done = self.plan(tool, aim)
                self.assertEqual(done["before"], run_editor('console.log(JSON.stringify(E.load("aspirin")))'))

    def test_bond_on_an_atom_grows_one_carbon(self) -> None:
        done = self.plan("bond", {"atom": 0})
        g, before = done["out"]["g"], done["before"]
        self.assertEqual(done["out"]["say"], "grow")
        self.assertEqual(len(g["atoms"]), len(before["atoms"]) + 1)
        self.assertEqual(g["atoms"][-1]["s"], "C")
        self.assertEqual(g["bonds"][-1], {"a": 0, "b": len(before["atoms"]), "o": 1})

    def test_bond_on_a_bond_steps_the_order(self) -> None:
        done = self.plan("bond", {"bond": 0})
        self.assertEqual(done["out"]["g"]["bonds"][0]["o"], done["before"]["bonds"][0]["o"] % 3 + 1)

    def test_atom_tool_cycles_both_ways(self) -> None:
        self.assertEqual(self.plan("atom", {"atom": 0})["out"]["g"]["atoms"][0]["s"], "N")
        self.assertEqual(self.plan("atom", {"atom": 0}, True)["out"]["g"]["atoms"][0]["s"], "Br")

    def test_ring_on_an_atom_hangs_a_benzene_ring(self) -> None:
        done = self.plan("ring", {"atom": 3})
        self.assertEqual(len(done["out"]["g"]["atoms"]) - len(done["before"]["atoms"]), 6)
        self.assertEqual(len(done["out"]["g"]["bonds"]) - len(done["before"]["bonds"]), 7)

    def test_ring_on_a_bond_fuses_on_the_free_side(self) -> None:
        done = run_editor("""
          const g = { atoms: [{ s: "C", x: 140, y: 130 }, { s: "C", x: 196, y: 130 }, { s: "C", x: 112, y: 82 }], bonds: [{ a: 0, b: 1, o: 1 }, { a: 0, b: 2, o: 1 }] };
          const plan = E.applyTool(g, "ring", { bond: 0 });
          const fresh = plan.g.atoms.slice(g.atoms.length);
          console.log(JSON.stringify({ added: fresh.length, bonds: plan.g.bonds.length - g.bonds.length, below: fresh.every((p) => p.y > 130), say: plan.say }));
        """)
        self.assertEqual(done, {"added": 4, "bonds": 5, "below": True, "say": "ring"})

    def test_ring_on_a_full_canvas_says_no_room(self) -> None:
        self.assertEqual(self.plan("ring", {"atom": 0})["out"], {"say": "noRoom", "g": None})
        self.assertEqual(self.plan("ring", {"bond": 0})["out"], {"say": "noRoom", "g": None})

    def test_erase_names_what_goes(self) -> None:
        atom = self.plan("erase", {"atom": 1})
        self.assertEqual(atom["out"]["drop"]["atoms"], [1])
        touching = [k for k, b in enumerate(atom["before"]["bonds"]) if 1 in (b["a"], b["b"])]
        self.assertEqual(atom["out"]["drop"]["bonds"], touching)
        self.assertEqual(self.plan("erase", {"bond": 2})["out"]["drop"], {"atoms": [], "bonds": [2]})

    def test_the_empty_canvas(self) -> None:
        for tool in ("bond", "atom"):
            self.assertEqual(self.plan(tool, {"x": 12, "y": 12})["out"]["say"], "placed")
        self.assertEqual(self.plan("ring", {"x": 160, "y": 130})["out"]["say"], "ringPlaced")
        self.assertIsNone(self.plan("erase", {"x": 160, "y": 130})["out"])
        self.assertIsNone(self.plan("move", {"atom": 0})["out"])
        self.assertIsNone(self.plan("bond", {"x": 2, "y": 2})["out"])

    def test_no_room_refuses_with_no_result(self) -> None:
        self.assertEqual(self.plan("ring", {"x": 15, "y": 15})["out"], {"say": "noRoom", "g": None})

    def test_a_preview_never_carries_a_hit_target(self) -> None:
        marked = run_editor("""
          const g = E.load("aspirin");
          const tools = [["bond", { atom: 0 }], ["bond", { bond: 0 }], ["atom", { atom: 0 }], ["ring", { atom: 3 }], ["erase", { atom: 1 }], ["bond", { x: 30, y: 30 }]];
          console.log(JSON.stringify(tools.map(([t, a]) => E.previewMarkup(g, E.applyTool(g, t, a)))));
        """)
        for markup in marked:
            self.assertTrue(markup.startswith('<g class="preview'), markup[:40])
            self.assertNotIn("data-atom", markup)
            self.assertNotIn("data-bond", markup)


class FormulaDeltaTests(unittest.TestCase):
    """The mission panel's running difference: target minus drawing, one entry per element that differs."""

    def delta(self, current: str, target: str) -> list:
        return run_editor(f"console.log(JSON.stringify(E.formulaDelta({current}, {target})))")

    def test_the_same_formula_has_no_difference(self) -> None:
        self.assertEqual(self.delta('E.load("aspirin")', 'E.load("aspirin")'), [])

    def test_elements_come_in_hill_order_with_signed_counts(self) -> None:
        self.assertEqual(self.delta('E.load("aspirin")', 'E.load("paracetamol")'),
                         [{"s": "C", "n": -1}, {"s": "H", "n": 1}, {"s": "N", "n": 1}, {"s": "O", "n": -2}])

    def test_an_empty_canvas_needs_the_whole_target(self) -> None:
        self.assertEqual(self.delta('{ atoms: [], bonds: [] }', 'E.load("aspirin")'),
                         [{"s": "C", "n": 9}, {"s": "H", "n": 8}, {"s": "O", "n": 4}])

    def test_an_element_the_target_lacks_counts_down(self) -> None:
        done = self.delta('{ atoms: [{ s: "Br", x: 50, y: 50 }], bonds: [] }', '{ atoms: [], bonds: [] }')
        self.assertEqual(done, [{"s": "Br", "n": -1}, {"s": "H", "n": -1}])

    def test_isomers_differ_by_nothing(self) -> None:
        self.assertEqual(self.delta(
            '{ atoms: [{ s: "C", x: 50, y: 50 }, { s: "O", x: 90, y: 50 }], bonds: [{ a: 0, b: 1, o: 2 }] }',
            '{ atoms: [{ s: "O", x: 50, y: 50 }, { s: "C", x: 90, y: 50 }], bonds: [{ a: 0, b: 1, o: 2 }] }'), [])


class ToolbarTests(unittest.TestCase):
    pages = ("index.html", "en/index.html", "lab/index.html", "en/lab/index.html")

    def test_the_palette_uses_drawn_tips_rather_than_titles(self) -> None:
        for page in self.pages:
            with self.subTest(page=page):
                html = (SITE / page).read_text(encoding="utf-8")
                palette = html[html.index('class="palette"'):html.index('class="doc-canvas"')]
                self.assertNotIn(" title=", palette)
                self.assertEqual(palette.count("data-tip="), 7)

    def test_a_tip_shows_on_keyboard_focus_too(self) -> None:
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".palette button[data-tip]:hover::after", css)
        self.assertIn(".palette button[data-tip]:focus-visible::after", css)


class CopyFeedbackTests(unittest.TestCase):
    def test_every_copy_goes_through_one_tick(self) -> None:
        app = (SITE / "app.js").read_text(encoding="utf-8")
        self.assertEqual(app.count("function flashDone("), 1)
        self.assertIn("1500", app[app.index("function flashDone("):app.index("function flashDone(") + 400])
        self.assertNotIn("1600);", app)
        self.assertIn("flashDone(", (SITE / "editor.js").read_text(encoding="utf-8"))
        self.assertIn("flashDone(", (SITE / "lab.js").read_text(encoding="utf-8"))

    def test_the_tick_keeps_the_button_size(self) -> None:
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".btn[data-done]::after", css)
        self.assertIn(".copy[data-done]::after", css)


class CursorTests(unittest.TestCase):
    def test_every_tool_has_a_valid_cursor_with_a_keyword_fallback(self) -> None:
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        for tool in ("bond", "atom", "ring", "erase"):
            with self.subTest(tool=tool):
                path = SITE / "cursors" / f"{tool}.svg"
                root = ET.parse(path).getroot()
                self.assertEqual((root.get("width"), root.get("height")), ("32", "32"))
                self.assertRegex(css, rf'url\("cursors/{tool}\.svg"\) 8 8, crosshair')
        self.assertNotRegex(css, r"cursor:\s*url\([^)]*\)\s*(\d+ \d+)?;")


def faq_entries(language: str) -> list:
    """Each question on the page as (id, question, classes of its first block, blocks of plain text)."""
    source = PAGES[language].read_text(encoding="utf-8")
    faq = source[source.index('<section id="faq">'):source.index("</section>", source.index('<section id="faq">'))]
    plain = lambda text: re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", text))).strip()
    entries = []
    for number, question, answer in re.findall(r'<details id="([^"]+)"[^>]*>\s*<summary>(.*?)</summary>(.*?)</details>', faq, re.S):
        blocks = re.findall(r"<(p|li)\b([^>]*)>(.*?)</\1>", answer, re.S)
        entries.append((number, plain(question), blocks[0][1], [plain(text) for _, _, text in blocks]))
    return entries


def faq_structured_data(language: str) -> list:
    source = PAGES[language].read_text(encoding="utf-8")
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', source, re.S).group(1))
    faq = next(node for node in data["@graph"] if node["@type"] == "FAQPage")
    return [(q["name"], q["acceptedAnswer"]["text"]) for q in faq["mainEntity"]]


class FaqTests(unittest.TestCase):
    def test_both_languages_ask_the_same_questions(self) -> None:
        ids = [[entry[0] for entry in faq_entries(language)] for language in PAGES]
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(len(ids[0]), 10)
        self.assertEqual(len(set(ids[0])), 10)
        self.assertTrue(all(i.startswith("faq-") for i in ids[0]))

    def test_structured_data_quotes_the_page_word_for_word(self) -> None:
        for language in PAGES:
            with self.subTest(language=language):
                self.assertEqual(faq_structured_data(language), [(q, " ".join(blocks)) for _, q, _, blocks in faq_entries(language)])

    def test_each_answer_leads_with_its_conclusion(self) -> None:
        for language in PAGES:
            for number, _, first, _ in faq_entries(language):
                with self.subTest(language=language, question=number):
                    self.assertIn('class="lead"', first)

    def test_no_answer_runs_long(self) -> None:
        for number, _, _, blocks in faq_entries("zh"):
            for block in blocks:
                with self.subTest(question=number, block=block[:20]):
                    self.assertLessEqual(len(re.findall(r"[\u4e00-\u9fff]", block)), 60)
        for number, _, _, blocks in faq_entries("en"):
            for block in blocks:
                with self.subTest(question=number, block=block[:20]):
                    self.assertLessEqual(len(block.split()), 40)

    def test_search_is_added_by_the_script(self) -> None:
        for path in PAGES.values():
            self.assertRegex(path.read_text(encoding="utf-8"), r'class="faq-tools" hidden')


class PageMotionTests(unittest.TestCase):
    """Moving between pages and through them stays cheap and stays optional."""

    css = (SITE / "styles.css").read_text(encoding="utf-8")

    def test_every_page_declares_its_colours_before_the_stylesheet(self) -> None:
        for path in (*PAGES.values(), *LAB_PAGES.values()):
            with self.subTest(page=path.name):
                html = path.read_text(encoding="utf-8")
                self.assertIn('<meta name="color-scheme" content="light dark">', html)
                self.assertIn('meta[name="color-scheme"]', html)
                self.assertLess(html.index('name="color-scheme"'), html.index('rel="stylesheet"'))
        for path in PAGES.values():
            with self.subTest(page=path.name):
                html = path.read_text(encoding="utf-8")
                self.assertIn('<link rel="expect" href="#hero-doc" blocking="render">', html)
                self.assertIn('id="hero-doc"', html)
        for path in LAB_PAGES.values():
            with self.subTest(page=path.name):
                html = path.read_text(encoding="utf-8")
                self.assertIn('<link rel="expect" href="#lab-window" blocking="render">', html)
                self.assertIn('id="lab-window"', html)

    def test_every_page_prefetches_only_its_own_site(self) -> None:
        for path in (*PAGES.values(), *LAB_PAGES.values()):
            with self.subTest(page=path.name):
                html = path.read_text(encoding="utf-8")
                rules = re.search(r'<script type="speculationrules">(.*?)</script>', html, re.S)
                self.assertTrue(rules)
                prefetch = json.loads(rules.group(1))["prefetch"]
                self.assertEqual(prefetch[0]["eagerness"], "moderate")
                self.assertNotIn("github", rules.group(1))

    def test_images_decode_off_the_main_thread(self) -> None:
        for path in PAGES.values():
            html = path.read_text(encoding="utf-8")
            self.assertIn('fetchpriority="high"', html)
            self.assertIn('hidden="until-found"', html)
            self.assertIn('fetchpriority="low"', html)
            for tag in re.findall(r"<img\b[^>]*>", html):
                with self.subTest(tag=tag[:80]):
                    self.assertIn('decoding="async"', tag)

    def test_scrolling_stays_off_the_expensive_paths(self) -> None:
        self.assertNotIn("backdrop-filter", self.css)
        self.assertNotIn("scroll-behavior: smooth", self.css)

    def test_page_transitions_are_skipped_without_motion(self) -> None:
        guarded = re.search(r"@media \(prefers-reduced-motion: no-preference\) \{\s*@view-transition", self.css)
        self.assertTrue(guarded)
        self.assertEqual(self.css.count("@view-transition"), 1)

    def test_404_and_lightbox_follow_color_scheme_and_modal_guards(self) -> None:
        not_found = (SITE / "404.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="color-scheme" content="light dark">', not_found)
        self.assertIn('meta[name="color-scheme"]', not_found)
        self.assertLess(not_found.index('name="color-scheme"'), not_found.index('rel="stylesheet"'))
        self.assertNotIn(" style=", not_found)
        self.assertIn(".lightbox:modal { overscroll-behavior: contain;", self.css)
        self.assertIn("overscroll-behavior: contain;", self.css.split(".lightbox::backdrop", 1)[1].split("}", 1)[0])
        self.assertIn("@starting-style", self.css)
        self.assertIn("transition-behavior: allow-discrete;", self.css)
        app_js = (SITE / "app.js").read_text(encoding="utf-8")
        self.assertIn('box.setAttribute("closedby", "closerequest")', app_js)
        self.assertIn('box.setAttribute("aria-labelledby", "lb-cap")', app_js)


class SharedCardTests(unittest.TestCase):
    def test_each_language_shares_its_own_card_and_every_card_exists(self) -> None:
        pages = {**{f"home-{k}": (k, v) for k, v in PAGES.items()}, **{f"lab-{k}": (k, v) for k, v in LAB_PAGES.items()}}
        for name, (language, path) in pages.items():
            with self.subTest(page=name):
                html = path.read_text(encoding="utf-8")
                card = "og-en.png" if language == "en" else "og.png"
                base = "https://zichenwang114514.github.io/chemdraw-skill/"
                self.assertIn(f'<meta property="og:image" content="{base}{card}">', html)
                self.assertIn(f'<meta name="twitter:image" content="{base}{card}">', html)
                self.assertTrue((SITE / card).is_file())

    def test_no_page_uses_the_middle_dot(self) -> None:
        """Site copy separates items with a slash, a comma or a space, never U+00B7."""
        found = [path.relative_to(SITE).as_posix() for path in SITE.rglob("*")
                 if path.suffix in {".html", ".js", ".xml", ".txt"} and "·" in path.read_text(encoding="utf-8")]
        self.assertEqual(found, [])


class DesignSystemTests(unittest.TestCase):
    """The stylesheet may only reach for the shared tokens."""

    MARGIN_SCALE = {0, 4, 8, 12, 16, 24, 32, 48, 64}
    WEIGHTS = {"400", "500", "600", "700", "inherit"}
    FAMILIES = {"var(--sans)", "var(--display)", "var(--mono)", "var(--chem)", "inherit"}

    @classmethod
    def setUpClass(cls) -> None:
        css = re.sub(r"/\*.*?\*/", "", (SITE / "styles.css").read_text(encoding="utf-8"), flags=re.S)
        css = re.sub(r"@font-face\s*\{[^}]*\}", "", css)
        cls.css = css
        cls.rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)

    @staticmethod
    def declarations_of(css: str, *names):
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
            for declaration in filter(None, map(str.strip, body.split(";"))):
                name, _, value = declaration.partition(":")
                if name.strip() in names:
                    yield selector.strip(), name.strip(), value.strip()

    def declarations(self, *names):
        for selector, body in self.rules:
            for declaration in filter(None, map(str.strip, body.split(";"))):
                name, _, value = declaration.partition(":")
                if name.strip() in names:
                    yield selector.strip(), name.strip(), value.strip()

    def drawn_text(self, selector: str, value: str = "") -> bool:
        """Text inside the imitation ChemDraw window keeps ChemDraw's own fixed sizes."""
        return "var(--chem)" in value or bool(re.search(r"\.analysis|\.thumb \.a", selector))

    def test_radii_are_tokens(self) -> None:
        for selector, _, value in self.declarations("border-radius"):
            for part in value.split():
                with self.subTest(selector=selector):
                    self.assertRegex(part, r"^(0|50%|var\(--r-(xs|sm|md|pill)\))$")

    def test_font_sizes_are_tokens(self) -> None:
        for selector, _, value in self.declarations("font-size"):
            if not self.drawn_text(selector):
                with self.subTest(selector=selector):
                    self.assertRegex(value, r"^(0|inherit|var\(--fs-[a-z0-9]+\))$")
        for selector, _, value in self.declarations("font"):
            if value != "inherit" and not self.drawn_text(selector, value):
                with self.subTest(selector=selector):
                    self.assertRegex(value, r"var\(--fs-[a-z0-9]+\)")

    def test_only_four_weights(self) -> None:
        for selector, _, value in self.declarations("font-weight"):
            with self.subTest(selector=selector):
                self.assertIn(value, self.WEIGHTS)
        for selector, _, value in self.declarations("font"):
            weight = re.match(r"(\d{3})\s", value)
            if weight:
                with self.subTest(selector=selector):
                    self.assertIn(weight.group(1), self.WEIGHTS)

    def test_only_four_families(self) -> None:
        for selector, _, value in self.declarations("font-family"):
            with self.subTest(selector=selector):
                self.assertIn(value, self.FAMILIES)
        for selector, _, value in self.declarations("font"):
            if value != "inherit":
                with self.subTest(selector=selector):
                    self.assertRegex(value, r"var\(--(sans|display|mono|chem)\)$")

    def test_counters_are_not_set_in_the_code_face(self) -> None:
        for selector, _, value in self.declarations("font", "font-family"):
            if "var(--mono)" in value:
                with self.subTest(selector=selector):
                    self.assertRegex(selector, r"^(code, pre|\.log)$")

    def test_margins_stay_on_the_spacing_scale(self) -> None:
        names = ("margin", "margin-top", "margin-right", "margin-bottom", "margin-left", "margin-inline", "margin-block")
        for selector, _, value in self.declarations(*names):
            for number in re.findall(r"(?<![-\w.(,])(\d+(?:\.\d+)?)px", re.sub(r"clamp\([^)]*\)", "", value)):
                with self.subTest(selector=selector, value=value):
                    self.assertIn(float(number), self.MARGIN_SCALE)

    def test_soft_shadows_are_tokens(self) -> None:
        for selector, _, value in self.declarations("box-shadow"):
            if value.startswith("var(--shadow-") or value == "none":
                continue
            with self.subTest(selector=selector, value=value):
                # Hairline rings stand in for borders; anything with blur is a real shadow
                self.assertRegex(value, r"^(inset )?0 0 0 ")

    def test_every_button_shares_one_base(self) -> None:
        for name in (".go", ".run-btn", ".acts button", ".chips button", ".export button", ".ch-actions button", ".ask-copy"):
            with self.subTest(selector=name):
                self.assertNotRegex(self.css, re.escape(name) + r"(?![\w-])")
        self.assertRegex(self.css, r"\.btn:active")
        self.assertRegex(self.css, r"\.btn\.sm\b")
        self.assertRegex(self.css, r"\.btn\.ghost\b")
        self.assertRegex(self.css, r"@media \(pointer: coarse\)[^{]*\{[^}]*\.btn")


class PinnedTitleAndTypeTests(unittest.TestCase):
    """Every section pins its title, and every heading and text face is paired Latin with Chinese."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.css = (SITE / "styles.css").read_text(encoding="utf-8")

    def test_every_home_section_pins_its_title(self) -> None:
        pinned = re.search(r":is\(([^)]*)\) > \.head \{ position: sticky", self.css)
        self.assertTrue(pinned)
        layouts = {name.strip().lstrip(".") for name in pinned.group(1).split(",")}
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            sections = re.findall(r'<section id="(\w+)">\s*<div class="wrap([^"]*)">\s*<div class="head([^"]*)"', html)
            self.assertEqual(len(sections), 7, lang)
            for name, wrap, head in sections:
                with self.subTest(lang=lang, section=name):
                    self.assertTrue("bar" in head.split() or layouts & set(wrap.split()), (wrap, head))

    def test_pinned_titles_need_room(self) -> None:
        self.assertIn("@media (min-width: 901px) and (min-height: 600px) {\n  :is(", self.css)
        self.assertEqual(self.css.count("position: sticky"), self.css.count("var(--pin)") + self.css.count("var(--head-h)") + 1)

    def test_lab_pins_its_tabs_and_chapters(self) -> None:
        self.assertIn(".modes { position: sticky; top: var(--head-h);", self.css)
        self.assertIn(".chap-head { position: sticky; top: calc(var(--head-h) + var(--modes-h));", self.css)
        self.assertRegex(self.css, r"\.lab-window \{[^}]*overflow: clip;")  # hidden would make it the scroller
        self.assertIn('<header class="chap-head">', (SITE / "lab.js").read_text(encoding="utf-8"))

    def test_each_text_stack_pairs_a_latin_and_a_chinese_face_of_one_class(self) -> None:
        stack = lambda name: re.search(rf"--{name}: ([^;]+);", self.css).group(1)
        serif, sans = stack("display-base"), stack("sans-base")
        self.assertTrue(serif.rstrip().endswith("serif") and not serif.rstrip().endswith("sans-serif"))
        self.assertTrue(sans.rstrip().endswith("sans-serif"))
        self.assertLess(serif.index('"Skill Serif"'), serif.index('"Noto Serif SC"'))
        self.assertIn('"Songti SC"', serif)
        for chinese in ('"PingFang SC"', '"Microsoft YaHei"', '"Noto Sans CJK SC"'):
            self.assertIn(chinese, sans)
        for generic in ("mono", "chem"):  # Chinese inside code and drawn labels stays sans, not the browser's default serif
            self.assertIn('"PingFang SC"', stack(generic))
        self.assertNotIn("Schibsted", self.css)

    def test_chinese_puts_its_own_face_first(self) -> None:
        zh = re.search(r"html:lang\(zh\) \{([^}]*)\}", self.css).group(1)
        self.assertIn('--display: "Noto Serif SC", var(--display-base)', zh)
        self.assertIn('--sans: "CJK punctuation", var(--sans-base)', zh)
        self.assertNotIn("CJK punctuation", re.search(r"html:lang\(en\) \{[^}]*\}", self.css).group(0))

    def test_headings_use_the_one_weight_the_serif_files_carry(self) -> None:
        for selector, _, value in DesignSystemTests.declarations_of(self.css, "font-weight"):
            if selector in ("h2", ".hero h1"):
                self.assertEqual(value, "600")
        self.assertGreaterEqual(self.css.count("font-synthesis: none"), 4)  # brand, hero h1, h2, Lab h1: never a faux bold

    def test_font_files_licences_and_preloads(self) -> None:
        files = re.findall(r'url\("fonts/([^"]+)"\)', self.css)
        self.assertEqual(sorted(files), ["noto-serif-sc-heading.woff2", "skill-serif-latin.woff2"])
        for name in files:
            self.assertTrue((SITE / "fonts" / name).is_file(), name)
            self.assertLess((SITE / "fonts" / name).stat().st_size, 60_000, name)
        for licence in ("OFL-source-serif-4.txt", "OFL-noto-serif-sc.txt"):
            self.assertIn("SIL Open Font License", (SITE / "fonts" / licence).read_text(encoding="utf-8"))
        self.assertEqual(sorted(p.name for p in (SITE / "fonts").iterdir()), sorted(files + ["OFL-source-serif-4.txt", "OFL-noto-serif-sc.txt"]))
        pages = {PAGES["zh"]: 2, LAB_PAGES["zh"]: 2, PAGES["en"]: 1, LAB_PAGES["en"]: 1}
        for path, expected in pages.items():
            html = path.read_text(encoding="utf-8")
            hrefs = re.findall(r'<link rel="preload" href="([^"]+)" as="font" type="font/woff2" crossorigin>', html)
            with self.subTest(page=path.relative_to(SITE).as_posix()):
                self.assertEqual(len(hrefs), expected)
                for href in hrefs:
                    self.assertTrue((path.parent / href).resolve().is_file(), href)
                self.assertLess(html.index("preload"), html.index("styles.css"))

    @staticmethod
    def font_build():
        spec = importlib.util.spec_from_file_location("build_site_fonts", ROOT / "scripts" / "build_site_fonts.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def fonts(self):
        """The two trimmed fonts. The website job has fontTools and must not skip what they check."""
        try:
            from fontTools.ttLib import TTFont
            return (TTFont(SITE / "fonts" / "noto-serif-sc-heading.woff2"), TTFont(SITE / "fonts" / "skill-serif-latin.woff2"))
        except ImportError:
            if os.environ.get("SITE_BROWSER"):
                raise
            self.skipTest("fontTools with brotli is not installed")

    def test_every_heading_character_is_in_the_trimmed_fonts(self) -> None:
        chinese, latin = (font.getBestCmap() for font in self.fonts())
        build = self.font_build()
        text = {language: build.heading_text(language) for language in ("zh", "en")}
        self.assertIn("\u62c6", text["zh"])  # a chapter title, only ever written by lab.js
        self.assertIn("\u6768", text["zh"])  # from a task name, in the words the home page does not even load
        missing = [c for c in text["zh"] if build.is_chinese(c) and ord(c) not in chinese]
        missing += [c for c in text["zh"] + text["en"] if not build.is_chinese(c) and ord(c) not in latin and ord(c) not in chinese]
        self.assertFalse(missing, "add them with: python scripts/build_site_fonts.py")
        self.assertIn(ord("\u03b3"), latin)  # gamma in a compound name must not send an English page to the Chinese font

    def test_a_trimmed_font_does_not_carry_the_reserved_name(self) -> None:
        for font in self.fonts():
            names = [r.toUnicode() for r in font["name"].names if r.nameID not in (0, 7)]  # the copyright and the trademark notice stay
            self.assertFalse([n for n in names if "Source" in n])
            self.assertNotIn("ExtraLight", " ".join(names))
            self.assertEqual(font["OS/2"].usWeightClass, 600)

    def test_each_licence_opens_with_the_notice_inside_its_font(self) -> None:
        chinese, latin = self.fonts()
        for font, licence in ((latin, "OFL-source-serif-4.txt"), (chinese, "OFL-noto-serif-sc.txt")):
            notice = font["name"].getDebugName(0)
            years, holder = re.search(r"(\d{4} ?- ?\d{4}) (Adobe)", notice).groups()
            head = (SITE / "fonts" / licence).read_text(encoding="utf-8").split("\n\n")[0]
            self.assertIn(f"{years} {holder}", head)
        head = (SITE / "fonts" / "OFL-source-serif-4.txt").read_text(encoding="utf-8").split("\n\n")[0]
        self.assertIn("Reserved Font Name", head)

    def test_the_chinese_face_is_not_fetched_for_anything_else(self) -> None:
        face = re.search(r'@font-face \{\s*font-family: "Noto Serif SC";[^}]*\}', self.css).group(0)
        self.assertRegex(face, r"unicode-range: [^;]*U\+3400-9FFF")
        self.assertNotIn("U+0", face)  # no Latin, no Greek
        self.assertIn("U+03B1-03B4", re.search(r'@font-face \{\s*font-family: "Skill Serif";[^}]*\}', self.css).group(0))


class AccessibilityTests(unittest.TestCase):
    """The checks axe-core and Lighthouse made by hand, kept so they stay fixed."""

    @staticmethod
    def luminance(colour: str) -> float:
        channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in channels]
        return .2126 * r + .7152 * g + .0722 * b

    def contrast(self, one: str, other: str) -> float:
        a, b = sorted((self.luminance(one), self.luminance(other)), reverse=True)
        return (a + .05) / (b + .05)

    def test_muted_text_is_readable_on_every_surface(self) -> None:
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        for block in re.findall(r"--mute:[^}]*\}", css):
            mute = re.search(r"--mute:\s*(#[0-9a-f]{6})", block).group(1)
            sheet = re.search(r"--sheet:\s*(#[0-9a-f]{6})", block).group(1)
            self.assertGreaterEqual(self.contrast(mute, sheet), 4.5, (mute, sheet))

    def test_filter_counts_are_not_faded_on_the_teal_chip(self) -> None:
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        rule = re.search(r'\.filters button\[aria-pressed="true"\] span \{([^}]*)\}', css).group(1)
        self.assertNotIn("opacity", rule)

    def test_the_clone_command_scrolls_by_keyboard(self) -> None:
        for page in ("index.html", "en/index.html"):
            self.assertRegex((SITE / page).read_text(encoding="utf-8"), r'<code id="clone" tabindex="0"')


class GalleryImageTests(unittest.TestCase):
    """The pages show WebP copies of the READMEs' PNGs, which stay beside them in assets/readme/gallery."""

    GALLERY = ROOT / "assets" / "readme" / "gallery"
    PAGES = ("index.html", "en/index.html")
    BUDGET = 420_000  # bytes of all the copies together; the PNGs are 1.78 MB

    def shown(self) -> set:
        found = set()
        for page in self.PAGES:
            found |= set(re.findall(r'<img\b[^>]*\bsrc="(?:\.\./)?gallery/([^"]+)"', (SITE / page).read_text(encoding="utf-8")))
        return found

    def test_the_pages_show_only_webp(self) -> None:
        names = self.shown()
        self.assertEqual({n for n in names if not n.endswith(".webp")}, set())
        self.assertEqual(len(names), 15)

    def test_every_copy_exists_and_stays_small(self) -> None:
        copies = sorted(self.GALLERY.glob("*.webp"))
        self.assertEqual({p.stem for p in copies}, {p.stem for p in self.GALLERY.glob("*.png")})
        self.assertLessEqual(sum(p.stat().st_size for p in copies), self.BUDGET)

    def test_every_copy_is_its_png(self) -> None:
        try:
            from PIL import Image, ImageChops, ImageStat
        except ImportError:
            self.skipTest("Pillow compares the images")
        for png in self.GALLERY.glob("*.png"):
            def flat(path):
                with Image.open(path) as image:
                    rgba = image.convert("RGBA")
                paper = Image.new("RGBA", rgba.size, "white")
                paper.alpha_composite(rgba)
                return paper.convert("L")
            with self.subTest(png.name):
                original, copy = flat(png), flat(png.with_suffix(".webp"))
                self.assertEqual(copy.size, original.size)
                difference = ImageChops.difference(original.resize((96, 96)), copy.resize((96, 96)))
                self.assertLess(ImageStat.Stat(difference).mean[0], 1.0)

    def test_width_and_height_match_the_image(self) -> None:
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow reads the image size")
        for page in self.PAGES:
            for tag in re.findall(r'<img\b[^>]*\bsrc="(?:\.\./)?gallery/[^"]+"[^>]*>', (SITE / page).read_text(encoding="utf-8")):
                name = re.search(r'gallery/([^"]+)"', tag).group(1)
                with Image.open(self.GALLERY / name) as image:
                    self.assertEqual(image.size, (int(re.search(r'width="(\d+)"', tag).group(1)), int(re.search(r'height="(\d+)"', tag).group(1))), name)


@unittest.skipUnless(os.environ.get("SITE_BROWSER"), "set SITE_BROWSER=1 to drive headless Chrome")
class BrowserSmokeTests(unittest.TestCase):
    def test_the_site_works_with_real_input_in_a_browser(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "chemdraw-skill"
            shutil.copytree(SITE, root)
            shutil.copytree(ROOT / "assets" / "readme" / "gallery", root / "gallery")
            handler = functools.partial(SimpleHTTPRequestHandler, directory=folder)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/chemdraw-skill/"
                done = subprocess.run([NODE, str(ROOT / "tests" / "site_smoke.mjs"), url], capture_output=True, text=True, timeout=300)
            finally:
                server.shutdown()
        self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-2000:])


class DbeAndRedoTests(unittest.TestCase):
    def test_dbe_counts_every_halogen_and_flags_impossible_formulas(self):
        out = run_editor("""
const f = (count) => { const r = E.dbeOf(count); return [r.dbe, r.dbeFlag]; };
console.log(JSON.stringify([
  f({ C: 6, H: 5, I: 1 }), f({ C: 1, H: 3, Si: 1, Cl: 3 }), f({ C: 1, H: 3, P: 1 }),
  f({ C: 1, H: 6 }), f({ C: 1, H: 3 }),
  E.analyse(E.load("benzene")).dbe,
]));
""")
        self.assertEqual(out, [[4, ""], [0, ""], [1, ""], [-1, "impossible"], [0.5, "radical"], 4])
        for language in WORDS:
            self.assertEqual(set(words(language)["dbeFlag"]), {"impossible", "radical"})

    def test_redo_stack_lives_only_on_each_tab(self):
        source = (SITE / "editor.js").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"future")


if __name__ == "__main__":
    unittest.main()
