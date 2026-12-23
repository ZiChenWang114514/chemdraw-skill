"""Read a saved CDXML figure from its own geometry and compare it with a reference.

Nothing here trusts what a file says about itself: which structure stands before or after an
arrow, and which text belongs to it, follows from the coordinates a chemist would look at.
"""

from __future__ import annotations

import itertools
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from rdkit import Chem

from cdxml_toolkit.chemistry_semantics import read_fragments, semantic_key
from cdxml_toolkit.mcp_runtime import figure_lint
from cdxml_toolkit.mcp_runtime.metal_templates import strip_hapto

NONMETALS = {0, 1, 2, 5, 6, 7, 8, 9, 10, 14, 15, 16, 17, 18, 32, 33, 34, 35, 36, 51, 52, 53, 54}
LINE = 14.0  # points between two lines of one caption
EDGE = 0.2  # share of an arrow's length by which a condition may stand out at each end


# --- identity --------------------------------------------------------------------------

def _plain(mol, bond_stereo: bool, stereo: bool = True):
    mol = Chem.Mol(mol)
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
        if atom.GetAtomicNum() == 0:  # R, R1 and [*:1] are the same open position
            atom.SetIsotope(0)
            for name in ("atomLabel", "dummyLabel", "_MolFileRLabel"):
                atom.ClearProp(name)
    if not stereo:
        Chem.RemoveStereochemistry(mol)
    elif not bond_stereo:
        for bond in mol.GetBonds():
            bond.SetStereo(Chem.BondStereo.STEREONONE)
            bond.SetBondDir(Chem.BondDir.NONE)
    return Chem.MolFromSmiles(Chem.MolToSmiles(mol), sanitize=True) or mol


def _component_keys(mol, options: dict) -> list[str]:
    """One key for every ion or molecule, so a salt is the same in one fragment or in two."""
    if has_bound_metal(mol):
        return [complex_key(mol)]
    parts = Chem.GetMolFrags(mol, asMols=True)
    return [semantic_key(_plain(part, not options.get("ignore_double_bond_stereo"),
                                not options.get("ignore_stereo"))) for part in parts]


def has_bound_metal(mol) -> bool:
    return any(atom.GetAtomicNum() not in NONMETALS and atom.GetDegree() for atom in mol.GetAtoms())


def complex_key(graph) -> str:
    """Metal, ligands, donor atoms and hapticity, whatever bond type joins them to the metal."""
    atoms = list(graph.GetAtoms())
    metals = {atom.GetIdx() for atom in atoms if atom.GetAtomicNum() not in NONMETALS}
    donors: Counter = Counter()
    ligands = Chem.RWMol(graph)
    for bond in list(graph.GetBonds()):
        ends = {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()}
        if ends & metals:
            donors.update(ends - metals)
            ligands.RemoveBond(*ends)
    described = []
    for part in Chem.GetMolFrags(ligands):
        if set(part) <= metals:
            continue
        inside = [b for b in ligands.GetBonds() if b.GetBeginAtomIdx() in part and b.GetEndAtomIdx() in part]
        skeleton = Chem.RWMol()
        index = {}
        for number in part:
            atom = Chem.Atom(atoms[number].GetAtomicNum())
            atom.SetNoImplicit(True)
            atom.SetAtomMapNum(1 if number in donors else 0)
            index[number] = skeleton.AddAtom(atom)
        for bond in inside:
            skeleton.AddBond(index[bond.GetBeginAtomIdx()], index[bond.GetEndAtomIdx()], Chem.BondType.SINGLE)
        unsaturation = sum(bond.GetBondTypeAsDouble() - 1 for bond in inside)
        # A ring drawn with a circle has 1.5 bonds: half a double bond more than its Kekule form.
        described.append(f"{Chem.MolToSmiles(skeleton)}/{math.floor(unsaturation)}")
    metal = ",".join(sorted(atoms[number].GetSymbol() for number in metals))
    return f"{metal}|{'|'.join(sorted(described))}|{sum(atom.GetFormalCharge() for atom in atoms)}"


def reference_keys(smiles: str, options: dict | None = None) -> list[str]:
    params = Chem.SmilesParserParams()
    params.removeHs = False
    mol = Chem.MolFromSmiles(smiles, params)
    if mol is None:
        raise ValueError(f"reference SMILES does not parse: {smiles}")
    if not has_bound_metal(mol):
        mol = Chem.RemoveHs(mol)
    else:
        Chem.Kekulize(mol, clearAromaticFlags=True)
    return _component_keys(mol, options or {})


def complex_reference_key(reference: dict) -> str:
    """The key of a complex given as metal and ligands with donor atom and hapticity."""
    mol = Chem.RWMol()
    metal = mol.AddAtom(Chem.Atom(reference["metal"]))
    mol.GetAtomWithIdx(metal).SetFormalCharge(reference["oxidation_state"])
    for ligand in reference["ligands"]:
        part = Chem.MolFromSmiles(ligand["smiles"])
        Chem.Kekulize(part, clearAromaticFlags=True)
        bound = [a.GetIdx() for a in part.GetAtoms() if a.GetSymbol() == ligand["donor"]][:ligand["hapticity"]]
        for _ in range(ligand["count"]):
            offset = mol.GetNumAtoms()
            mol.InsertMol(part)
            for number in bound:
                mol.AddBond(metal, offset + number, Chem.BondType.SINGLE)
    return complex_key(mol)


# --- the drawn figure ------------------------------------------------------------------

def _floats(text: str | None) -> list[float]:
    return [float(value) for value in (text or "").split()]


def normal_text(text: str) -> str:
    """Text as a reader compares it: no layout, subscripts, degree signs or Greek spelling."""
    text = unicodedata.normalize("NFKC", text.replace("\u00ba", "\u00b0")).casefold()
    for sign, plain in {"\u00b0": "", "\u03b1": "alpha", "\u03b2": "beta", "\u2212": "-", "\u2013": "-",
                        "\u00d7": "x"}.items():
        text = text.replace(sign, plain)
    return "\n".join("".join(line.split()) for line in text.splitlines())


def says(text: str, wanted: str) -> bool:
    """Whether normalized ``text`` contains ``wanted`` and not only inside a longer number or word."""
    wanted = normal_text(wanted)
    start = r"(?<![\d.])" if wanted[:1].isdigit() else ""
    return re.search(start + r"\n?".join(map(re.escape, wanted)), text) is not None  # it may run over two lines


def _distance(point, box) -> float:
    dx = max(box[0] - point[0], 0, point[0] - box[2])
    dy = max(box[1] - point[1], 0, point[1] - box[3])
    return math.hypot(dx, dy)


def _center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


class Structure:
    """One top-level fragment: its atoms with coordinates, expanded labels included."""

    def __init__(self, element: ET.Element):
        self.element = element
        self.id = element.get("id")
        self.points: list[tuple[float, float]] = []
        self.graph = Chem.RWMol()
        self._index: dict[str, int] = {}
        self._ports: dict[str, list[str]] = {}
        self._add(element, None)
        xs, ys = zip(*self.points) if self.points else ((0.0,), (0.0,))
        self.box = (min(xs), min(ys), max(xs), max(ys))
        self.keys: list[str] = []

    def _add(self, fragment: ET.Element, place) -> None:
        """Add the atoms of a fragment; those of an expanded label stand where the label is."""
        for node in fragment.findall("n"):
            ident, kind = node.get("id", ""), node.get("NodeType")
            point = place or tuple(_floats(node.get("p"))[:2]) or (0.0, 0.0)
            inner = node.find("fragment")
            if kind == "MultiAttachment":
                self._ports[ident] = (node.get("Attachments") or "").split()
            elif inner is not None:
                self._add(inner, point)
                outside = [n.get("id") for n in inner.findall("n") if n.get("NodeType") == "ExternalConnectionPoint"]
                self._ports[ident] = [bond.get("E") if bond.get("B") in outside else bond.get("B")
                                      for bond in inner.findall("b") if {bond.get("B"), bond.get("E")} & set(outside)]
            elif kind != "ExternalConnectionPoint":
                atom = Chem.Atom(int(node.get("Element") or 6) if kind in (None, "Element") else 0)
                atom.SetFormalCharge(int(node.get("Charge") or 0))
                atom.SetNoImplicit(True)
                self._index[ident] = self.graph.AddAtom(atom)
                self.points.append(point)
        for bond in fragment.findall("b"):
            ends = [self._ports.get(bond.get(end), [bond.get(end)]) for end in ("B", "E")]
            order = {"2": Chem.BondType.DOUBLE, "3": Chem.BondType.TRIPLE,
                     "1.5": Chem.BondType.AROMATIC}.get(bond.get("Order", "1"), Chem.BondType.SINGLE)
            for first, second in itertools.product(*ends):
                if first in self._index and second in self._index:
                    self.graph.AddBond(self._index[first], self._index[second], order)

    def bonds(self) -> list[tuple[int, int]]:
        return [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in self.graph.GetBonds()]


class Arrow:
    """A reaction arrow with its direction, its type and the text beside it."""

    def __init__(self, element: ET.Element):
        self.tail, self.head, self.kind = _arrow_shape(element)
        self.curved = abs(float(element.get("AngularSize") or 0)) > 0
        self.center = tuple(_floats(element.get("Center3D"))[:2]) if self.curved else ()

    @property
    def middle(self):
        """The point halfway along the drawn line, which for an arc lies beside its chord."""
        chord = (self.tail[0] + self.head[0]) / 2, (self.tail[1] + self.head[1]) / 2
        if not self.center:
            return chord
        out = chord[0] - self.center[0], chord[1] - self.center[1]
        scale = math.dist(self.tail, self.center) / (math.hypot(*out) or 1.0)
        return self.center[0] + out[0] * scale, self.center[1] + out[1] * scale

    def along(self, point) -> float:
        """Position on the arrow: 0 at the tail, 1 at the head."""
        dx, dy = self.head[0] - self.tail[0], self.head[1] - self.tail[1]
        length = dx * dx + dy * dy
        return ((point[0] - self.tail[0]) * dx + (point[1] - self.tail[1]) * dy) / length if length else 0.0

    def distance(self, box) -> float:
        steps = [self.along(_center(box)), 0.5]
        points = [(self.tail[0] + t * (self.head[0] - self.tail[0]), self.tail[1] + t * (self.head[1] - self.tail[1]))
                  for t in (min(max(step, 0.0), 1.0) for step in steps)]
        return min(_distance(point, box) for point in points)


_OLD_ARROWS = {"RetroSynthetic": "retrosynthetic", "Resonance": "resonance", "Equilibrium": "reversible"}


def _arrow_shape(element: ET.Element):
    if element.tag == "graphic":  # ChemDraw before version 12: the box starts at the head
        box = _floats(element.get("BoundingBox"))
        return (box[2], box[3]), (box[0], box[1]), _OLD_ARROWS.get(element.get("ArrowType"), "solid")
    if element.get("Head3D") and element.get("Tail3D"):
        head, tail = _floats(element.get("Head3D"))[:2], _floats(element.get("Tail3D"))[:2]
    else:
        box = _floats(element.get("BoundingBox"))
        tail, head = (box[0], (box[1] + box[3]) / 2), (box[2], (box[1] + box[3]) / 2)
    at_head, at_tail = (element.get(name) or "None" for name in ("ArrowheadHead", "ArrowheadTail"))
    if at_head == "None" and at_tail == "None":
        kind = "none"
    elif at_head.startswith("Half") and at_tail.startswith("Half"):
        kind = "reversible"
    elif at_head != "None" and at_tail != "None":
        kind = "resonance"
    elif element.get("ArrowheadType") == "Angle" and float(element.get("ArrowShaftSpacing") or 0) > 0:
        kind = "retrosynthetic"
    elif element.get("NoGo", "None") != "None":
        kind = "failed"
    elif "dash" in element.get("LineType", "").lower():
        kind = "dashed"
    else:
        kind = "solid"
    if at_head == "None":
        head, tail = tail, head
    return tuple(tail), tuple(head), kind


class Curve:
    """A curved electron arrow: where it starts, where its head is and how many electrons move."""

    def __init__(self, element: ET.Element):
        if element.tag == "curve":
            values = _floats(element.get("CurvePoints"))
            points = list(zip(values[::2], values[1::2]))
            first, last = points[1], points[-2]  # the outer points are Bezier handles
        else:
            first, last = (tuple(_floats(element.get(name))[:2]) for name in ("Tail3D", "Head3D"))
        head, tail = (element.get(name) or "None" for name in ("ArrowheadHead", "ArrowheadTail"))
        self.start, self.end = (first, last) if head != "None" else (last, first)
        self.heads = [value for value in (head, tail) if value != "None"]
        self.electrons = 1 if self.heads and self.heads[0].startswith("Half") else 2


class Figure:
    def __init__(self, path: Path, options: dict | None = None):
        self.options = options or {}
        self.xml = path.read_text(encoding="utf-8-sig")
        root = ET.fromstring(self.xml)
        parents = {child: parent for parent in root.iter() for child in parent}

        def top_level(element) -> bool:
            while (element := parents.get(element)) is not None:
                if element.tag in ("fragment", "stoichiometrygrid"):
                    return False
            return True

        self.structures = [Structure(e) for e in root.iter("fragment") if top_level(e)]
        self.texts = []
        for element in root.iter("t"):
            box = _floats(element.get("BoundingBox")) or _floats(element.get("p"))[:2] * 2
            if top_level(element) and len(box) == 4:
                self.texts.append((tuple(box), "".join(element.itertext()).strip()))
        self.blocks = _blocks(self.texts)
        self.arrows = [Arrow(e) for e in root.iter() if e.tag == "arrow" or (
            e.tag == "graphic" and e.get("ArrowType", "NoHead") != "NoHead" and not e.get("SupersededBy"))]
        self.arrows = [arrow for arrow in self.arrows if arrow.kind != "none"]
        self.curves = [Curve(e) for e in root.iter() if e.tag == "curve" or (
            e.tag == "arrow" and float(e.get("AngularSize") or 0))]
        self.branches = [curve for curve in self.curves if curve.start and curve.end]
        self.curves = [curve for curve in self.curves if curve.heads]
        self._read_structures(root)

    def _read_structures(self, root: ET.Element) -> None:
        for structure in self.structures:
            graph = structure.graph.GetMol()
            if has_bound_metal(graph):
                structure.keys = [complex_key(graph)]
                continue
            plain = ET.Element("CDXML")
            page = ET.SubElement(plain, "page")
            page.append(strip_hapto(structure.element))
            for _, mol in read_fragments(ET.tostring(plain, encoding="unicode")):
                structure.keys += _component_keys(mol, self.options)

    def inventory(self) -> Counter:
        return Counter(key for structure in self.structures for key in structure.keys)

    def all_text(self) -> str:
        return " ".join(normal_text(text) for _, text in self.texts)

    # --- gate ---

    def is_readable(self) -> bool:
        """No overlap, no collapsed bond, and every stereocentre shown by a wedge."""
        if not self.structures or figure_lint.lint_cdxml(self.xml):
            return False
        lengths = []
        for structure in self.structures:
            places = {node.get("id"): _floats(node.get("p"))[:2] for node in structure.element.findall("n")
                      if node.get("p") and int(node.get("Element") or 6) in NONMETALS}
            lengths += [math.dist(places[bond.get("B")], places[bond.get("E")])
                        for bond in structure.element.findall("b") if {bond.get("B"), bond.get("E")} <= set(places)]
            if any("@" in key for key in structure.keys) and not any(
                    "Wedge" in (bond.get("Display") or "") for bond in structure.element.iter("b")):
                return False
        return not lengths or min(lengths) > 0.3 * sorted(lengths)[len(lengths) // 2] > 0

    # --- steps ---

    def nearest_arrow(self, structure: Structure) -> Arrow:
        return min(self.arrows, key=lambda a: _distance(a.middle, structure.box))

    def beside(self, arrow: Arrow, keys: list[str], head: bool, among: set[str] | None = None) -> bool:
        """Whether the structures next to one end of an arrow are exactly ``keys``."""
        end = arrow.head if head else arrow.tail
        near = sorted((s for s in self.structures if (arrow.along(_center(s.box)) > 0.5) is head
                       and (among is None or set(s.keys) & among)), key=lambda s: _distance(end, s.box))
        found: list[str] = []
        for structure in near:
            if len(found) >= len(keys):
                break
            found += structure.keys
        return Counter(found) == Counter(keys)

    def leaves(self, structure: Structure, arrow: Arrow) -> bool:
        """Whether a structure beside a cycle arrow is given off there: the head of a side line points at it.

        Without a side line it leaves when it stands beside the head half of the arrow.
        """
        ends = [(_distance(point, structure.box), bool(curve.heads) and point == curve.end)
                for curve in self.branches for point in (curve.start, curve.end)]
        gap, at_head = min(ends, default=(math.inf, False))
        return at_head if gap <= 2 * LINE else arrow.along(_center(structure.box)) > 0.5

    def arrow_texts(self, arrow: Arrow) -> dict[str, str]:
        """Texts over the shaft of an arrow, above and below it; both sides of a vertical one count twice."""
        sides = {"above": "", "below": ""}
        upright = abs(arrow.head[1] - arrow.tail[1]) > abs(arrow.head[0] - arrow.tail[0])
        for box, text in self.texts:
            if self._owner(box) is not arrow:
                continue
            for side in sides:
                if upright or arrow.curved or (_center(box)[1] < arrow.middle[1]) == (side == "above"):
                    sides[side] += normal_text(text) + "\n"
        return sides

    def _owner(self, box) -> Arrow | None:
        """The arrow a text stands beside, or None for a caption."""
        if not self.arrows:
            return None
        arrow = min(self.arrows, key=lambda a: a.distance(box))
        return arrow if arrow.curved or -EDGE <= arrow.along(_center(box)) <= 1 + EDGE else None

    def captions(self, key: str) -> str:
        """Texts that stand closest to the structure with ``key`` and beside no arrow."""
        found = ""
        for box, text in self.blocks:
            if self._owner(box) is None or all(a.distance(box) > self._gap(box) for a in self.arrows):
                nearest = min(self.structures, key=lambda s: _box_gap(s.box, box))
                if key in nearest.keys:
                    found += normal_text(text) + "\n"
        return found

    def _gap(self, box) -> float:
        return min(_box_gap(s.box, box) for s in self.structures)


def _blocks(texts: list[tuple]) -> list[tuple]:
    """Lines written under each other as one caption, so all its lines go with one structure."""
    blocks: list[tuple] = []
    for box, text in sorted(texts, key=lambda item: item[0][1]):
        for number, (above, before) in enumerate(blocks):
            if abs(_center(above)[0] - _center(box)[0]) < LINE and 0 <= box[1] - above[3] < LINE:
                whole = min(above[0], box[0]), above[1], max(above[2], box[2]), max(above[3], box[3])
                blocks[number] = whole, f"{before}\n{text}"
                break
        else:
            blocks.append((box, text))
    return blocks


def _box_gap(first, second) -> float:
    dx = max(first[0] - second[2], 0, second[0] - first[2])
    dy = max(first[1] - second[3], 0, second[1] - first[3])
    return math.hypot(dx, dy) + abs(_center(first)[0] - _center(second)[0]) * 1e-3


# --- comparisons -----------------------------------------------------------------------

def matches_structures(figure: Figure, references: list[dict]) -> bool:
    """Exactly the reference compounds: none missing, none extra; ``accept`` lists other forms."""
    forms = [[entry["smiles"], *entry.get("accept", [])] for entry in references]
    drawn = figure.inventory()
    return any(Counter(key for smiles in choice for key in reference_keys(smiles, figure.options)) == drawn
               for choice in itertools.product(*forms))


def matches_scheme(figure: Figure, reference: dict) -> bool:
    steps = reference["steps"]
    if any(says(figure.all_text(), text) for text in reference.get("absent_text", [])) \
            or not all(says(figure.all_text(), text) for text in reference.get("texts", [])):
        return False
    sides = [[[key for smiles in step[side] for key in reference_keys(smiles, figure.options)]
              for side in ("substrates", "products")] for step in steps]
    wanted: Counter = Counter()
    for pair in sides:
        for keys in pair:
            wanted |= Counter(keys)
    drawn = figure.inventory()
    if set(drawn) != set(wanted) or (reference.get("draw_once", len(steps) == 1) and drawn != wanted):
        return False
    return _assign(figure, steps, lambda arrow, number: _shows_step(figure, arrow, steps[number], *sides[number]))


def _assign(figure: Figure, steps: list[dict], shows) -> bool:
    """Whether every arrow shows one step and every step has its own arrow."""
    if len(figure.arrows) != len(steps):
        return False
    fits = [[shows(arrow, number) for arrow in figure.arrows] for number in range(len(steps))]
    return any(all(fits[number][arrow] for number, arrow in enumerate(order))
               for order in itertools.permutations(range(len(steps))))


def _shows_step(figure: Figure, arrow: Arrow, step: dict, substrates: list[str], products: list[str]) -> bool:
    if arrow.kind != step.get("arrow", "solid"):
        return False
    there = figure.beside(arrow, substrates, False) and figure.beside(arrow, products, True)
    if not there and arrow.kind == "resonance":  # it has no direction
        there = figure.beside(arrow, products, False) and figure.beside(arrow, substrates, True)
    if not there:
        return False
    texts = figure.arrow_texts(arrow)
    if step.get("side") == "any":
        texts = dict.fromkeys(texts, "\n".join(texts.values()))
    if not all(says(texts[side], text) for side in texts for text in step.get(side, [])):
        return False
    near = "\n".join([*texts.values(), *(figure.captions(key) for key in products)])
    return not step.get("yield") or says(near, step["yield"])


def matches_cycle(figure: Figure, reference: dict) -> bool:
    """A closed ring of one-way steps, with what enters and what leaves beside the right one."""
    steps = reference["steps"]

    def keys(step, name):
        return [key for smiles in step.get(name, []) for key in reference_keys(smiles, figure.options)]

    ring = [keys(step, "substrates")[0] for step in steps]
    if [keys(step, "products")[0] for step in steps] != ring[1:] + ring[:1]:
        raise ValueError("the reference cycle is not closed")
    wanted = Counter(ring) + Counter(key for step in steps for name in ("enters", "leaves") for key in keys(step, name))
    optional = {key for step in steps for key in keys(step, "leaves_optional")}
    drawn = figure.inventory()
    if wanted - drawn or set(drawn - wanted) - optional:
        return False

    def shows(arrow, number):
        step = steps[number]
        if arrow.kind != "solid" or not figure.beside(arrow, [ring[number]], False, set(ring)) \
                or not figure.beside(arrow, [ring[(number + 1) % len(ring)]], True, set(ring)):
            return False
        for name, out in (("enters", False), ("leaves", True)):
            for key in keys(step, name):
                if not any(key in s.keys and figure.nearest_arrow(s) is arrow
                           and figure.leaves(s, arrow) is out for s in figure.structures):
                    return False
        beside = "\n".join(normal_text(text) for box, text in figure.texts
                           if min(figure.arrows, key=lambda a: _distance(a.middle, box)) is arrow)
        return all(says(beside, text) for text in step.get("above", []))

    return _assign(figure, steps, shows)


def matches_complex(figure: Figure, reference: dict) -> bool:
    return figure.inventory() == Counter([complex_reference_key(reference)])


def matches_scope(figure: Figure, reference: dict) -> bool:
    general = {**reference["general"], "draw_once": True}
    entries = [(entry, reference_keys(entry["smiles"])[0]) for entry in reference["entries"]]
    keys = {key for _, key in entries}
    products = [s for s in figure.structures if set(s.keys) & keys]
    if Counter(key for s in products for key in s.keys) != Counter(key for _, key in entries):
        return False
    captions: dict[str, str] = {}
    lowest_arrow = max((arrow.middle[1] for arrow in figure.arrows), default=-math.inf)
    for box, text in figure.blocks:
        if products and _center(box)[1] > lowest_arrow:
            nearest = min(products, key=lambda s: _box_gap(s.box, box))
            captions[nearest.keys[0]] = captions.get(nearest.keys[0], "") + normal_text(text) + "\n"
    for entry, key in entries:
        if not all(says(captions.get(key, ""), text) for text in (entry["label"], *entry["values"])):
            return False
    figure.structures = [s for s in figure.structures if s not in products]
    return matches_scheme(figure, {"steps": [general]})


def matches_mechanism(figure: Figure, reference: dict) -> bool:
    """The scheme without its texts, plus one curved arrow per move from and to the right place."""
    curves = figure.curves
    figure.arrows = [arrow for arrow in figure.arrows if not arrow.curved]
    step, = reference["steps"]  # one elementary step per task
    figure.options = {"ignore_stereo": bool(step.get("ignore_stereo"))}
    if figure.options["ignore_stereo"]:
        for structure in figure.structures:
            structure.keys = [key for old in structure.keys for key in reference_keys(old, figure.options)]
    if not matches_scheme(figure, {"steps": [step], "draw_once": True}) or len(curves) != len(step["moves"]):
        return False
    arrow, = figure.arrows
    left = [s for s in figure.structures if arrow.along(_center(s.box)) < 0.5]
    drawn = [(_pointed_at(left, curve.start), _pointed_at(left, curve.end), curve.electrons) for curve in curves]
    for names in _numberings(left, step["substrates"]):
        moves = [(_place(names, move["from"]), _place(names, move["to"]), move["electrons"]) for move in step["moves"]]
        if any(all(start in starts and end in ends and electrons == count
                   for (start, end, electrons), (starts, ends, count) in zip(moves, order))
               for order in itertools.permutations(drawn)):
            return True
    return False


def _pointed_at(structures: list[Structure], point) -> set[frozenset]:
    """The atom or bond nearest to the end of a curved arrow, as sets of (structure, atom) pairs.

    More than one when the arrow ends midway between them, as two fishhooks that meet do.
    """
    found = []
    for number, structure in enumerate(structures):
        found += [(math.dist(point, place), frozenset([(number, atom)])) for atom, place in enumerate(structure.points)]
        for first, second in structure.bonds():
            a, b = structure.points[first], structure.points[second]
            middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            found.append((math.dist(point, middle), frozenset([(number, first), (number, second)])))
    nearest = min(distance for distance, _ in found)
    return {place for distance, place in found if distance <= 1.2 * nearest}


def _place(names: dict[int, tuple[int, int]], atoms: list[int]) -> frozenset:
    return frozenset(names[atom] for atom in atoms)


def _numberings(structures: list[Structure], substrates: list[str]):
    """Every way to give the drawn atoms the atom maps of the reference (equivalent atoms swap)."""
    params = Chem.SmilesParserParams()
    params.removeHs = False
    references = [Chem.MolFromSmiles(smiles, params) for smiles in substrates]
    for order in itertools.permutations(range(len(structures)), len(references)):
        choices = []
        for reference, number in zip(references, order):
            query, graph = _skeleton(reference), _skeleton(structures[number].graph)
            matches = graph.GetSubstructMatches(query, uniquify=False, maxMatches=10000) \
                if query.GetNumAtoms() == graph.GetNumAtoms() and query.GetNumBonds() == graph.GetNumBonds() else ()
            choices.append([{atom.GetAtomMapNum(): (number, match[atom.GetIdx()]) for atom in reference.GetAtoms()}
                            for match in matches])
        for choice in itertools.product(*choices):
            yield {atom: place for part in choice for atom, place in part.items()}


def _skeleton(mol):
    """Elements, connectivity and double-bond positions outside aromatic rings; nothing else."""
    copy = Chem.RWMol()
    for atom in mol.GetAtoms():
        plain = Chem.Atom(atom.GetAtomicNum())
        plain.SetNoImplicit(True)
        copy.AddAtom(plain)
    ring_like = Chem.Mol(mol)
    Chem.FastFindRings(ring_like)
    for bond in ring_like.GetBonds():
        kind = Chem.BondType.SINGLE if bond.IsInRing() else bond.GetBondType()
        copy.AddBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), kind)
    skeleton = copy.GetMol()
    skeleton.UpdatePropertyCache(strict=False)
    return skeleton
