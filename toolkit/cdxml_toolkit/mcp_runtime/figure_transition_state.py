"""The transition state of a mechanism step, drawn as a chair, a boat, or an endo or exo Diels-Alder complex.

:mod:`..templates.transition_states` finds the arrangement; this module turns it into the substrates of
the step in their reacting positions. Each substrate stays a structure of its own with the bonds of its
SMILES: a bond being broken is drawn dashed, and one being made is a dashed line between the atoms, so the
file still reads back as the substrates. The finished file is measured again for the configuration it shows.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any
from xml.etree import ElementTree as ET

import numpy as np
from rdkit import Chem
from rdkit.Geometry import Point3D

from ..cdxml_utils import crossing_issues, label_issues
from ..chemistry_semantics import mol_with_written_hydrogens, semantic_key, validate_fragment
from ..render import renderer as R
from ..render.group_labels import collapse_groups
from ..render.schema import StructureRef
from ..templates import transition_states
from ..templates.conformers import _PLAIN_STEREO
from . import figure_brief, figure_house, figure_lint, figure_pericyclic

KEYS = {"shape", "ring", *transition_states.POSITIONS, "label", "bracket", "arrows", "show_substrates"}
RING_BOND = 1.5            # RDKit's bond length, one unit of the model
ARROW_VIEWS = 30           # views tried for one that leaves room for the curved arrows
MOVED = 0.1                # how far an atom of the file may stand from its place in the view, in bonds
UNCLEAR = 10.0             # what one finding of the layout check adds to the reading cost of a view
READABLE = 7.0             # reading cost below which no other distance between the halves is tried
CROWDED = 14.0             # reading cost above which the picture needs a second look
DOUBLE_GAP = 2.7           # between the lines of a double bond (pt)
LINE_OFFSET = 0.19         # the same in bonds
LINE_ROOM = 0.45           # from a second line to the atom that would sit on it, in bonds
SHORTER = 0.14             # part of a bond by which its second line stops short at each end

Atom = tuple  # (species, atom number)


@dataclass
class Shape:
    """What a substrate in a transition state needs besides its atoms and bonds. Atoms are numbered from 0."""
    groups: list = field(default_factory=list)          # (label, atoms, atom it hangs on)
    dashed: set = field(default_factory=set)            # single bonds being broken
    partial: dict = field(default_factory=dict)         # double bonds being broken: side of the second line
    plain: set = field(default_factory=set)             # stereo bonds that print as plain lines
    front: list = field(default_factory=list)           # (bond in front, bond behind)
    model: list = field(default_factory=list)           # atom of the model for every atom
    written: int = 0                                    # atoms of the SMILES; drawn hydrogens follow them


@dataclass
class ShapedFragment(R.ResolvedFragment):
    shape: Shape = field(default_factory=Shape)


@dataclass
class TransitionState:
    spec: dict
    model: Any
    view: Any
    given: list                                   # product molecules of the brief
    number: dict[Atom, int]                       # (species, atom) -> atom of the model
    fragments: dict[str, ShapedFragment]
    ring: list[Atom]
    choices: list = field(default_factory=list)           # (view, fragments), the easiest to read first
    nodes: dict[int, str] = field(default_factory=dict)   # atom of the model -> node id in the file


# ---------------------------------------------------------------------------
# The brief
# ---------------------------------------------------------------------------

def spec_errors(where: str, spec: Any) -> list[str]:
    if not isinstance(spec, Mapping):
        return [f'{where}: transition_state is an object such as {{"shape": "chair"}}.']
    errors = figure_brief.unknown_keys_error(f"{where} transition_state", spec, KEYS)
    if spec.get("shape") not in transition_states.SHAPES:
        errors.append(f"{where} transition_state: shape must be one of {list(transition_states.SHAPES)}.")
    if spec.get("label") is not None and not isinstance(spec["label"], str):
        errors.append(f"{where} transition_state: label must be text.")
    errors += [f"{where} transition_state: {key} must be true or false." for key in ("bracket", "arrows", "show_substrates")
               if not isinstance(spec.get(key, True), bool)]
    for key in ("ring", *transition_states.POSITIONS):
        entries = spec.get(key)
        if entries is None:
            continue
        if not isinstance(entries, list) or not all(_atom_shaped(entry) for entry in entries):
            errors.append(f'{where} transition_state: {key} is a list of atoms, each [species, atom number] or the '
                          "map number of an atom in the SMILES.")
        elif key == "ring" and len(entries) != 6:
            errors.append(f"{where} transition_state: ring lists six atoms in the order in which they are joined, "
                          f"not {len(entries)}.")
    return errors


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _atom_shaped(entry: Any) -> bool:
    return _whole(entry) or (isinstance(entry, (list, tuple)) and len(entry) == 2
                             and isinstance(entry[0], str) and _whole(entry[1]))


def _atoms(entries: Any, mols: Mapping[str, Any], key: str) -> list[Atom]:
    """The atoms that a list of the brief names."""
    found = []
    for entry in entries or []:
        if _whole(entry):
            here = [(s, a.GetIdx()) for s, mol in mols.items() for a in mol.GetAtoms() if a.GetAtomMapNum() == entry]
            if len(here) != 1:
                raise transition_states.ShapeError(f"{key}: {len(here)} atoms of the substrates have the map number {entry}")
            found += here
        else:
            species, atom = entry
            if species not in mols or atom >= mols[species].GetNumAtoms():
                raise transition_states.ShapeError(f"{key}: there is no atom {atom} in a substrate {species!r}")
            found.append((species, atom))
    return found


# ---------------------------------------------------------------------------
# From the brief to placed substrates
# ---------------------------------------------------------------------------

def build(step: dict, smiles: Mapping[str, str]) -> TransitionState:
    """The substrates of a step in the shape its ``transition_state`` asks for; raises ``ShapeError``."""
    spec = step["transition_state"]
    names = [str(s) for s in (step["substrates"] if isinstance(step["substrates"], (list, tuple)) else [step["substrates"]])]
    if len(set(names)) != len(names):
        raise transition_states.ShapeError("a substrate is listed twice; give the second molecule its own id")
    mols = {name: mol_with_written_hydrogens(smiles[name]) for name in names}
    ring = _atoms(spec.get("ring"), mols, "ring")
    if not ring:
        found = figure_pericyclic.ring_of_moves(step["moves"], mols) if step["moves"] else None
        if found is None:
            raise transition_states.ShapeError("the arrows of this step do not close a ring; list its six atoms in ring")
        ring = found[0]
    whole, number = None, {}
    for name in names:
        mol = Chem.AddHs(mols[name], onlyOnAtoms=[i for s, i in ring if s == name]) \
            if any(s == name for s, _ in ring) else mols[name]
        shift = whole.GetNumAtoms() if whole is not None else 0
        number.update({(name, i): i + shift for i in range(mol.GetNumAtoms())})
        whole = Chem.CombineMols(whole, mol) if whole is not None else Chem.Mol(mol)
    away = [name for name in names if not any(s == name for s, _ in ring)]
    if away:
        raise transition_states.ShapeError(f"{', '.join(away)} has no atom in the ring; show it over the arrow instead")
    Chem.SanitizeMol(whole)
    item = transition_states.reaction(whole, [number[atom] for atom in ring])
    given = [Chem.MolFromSmiles(smiles[str(p)]) for p in
             (step["products"] if isinstance(step["products"], (list, tuple)) else [step["products"]])]
    wanted, keep = _wanted(spec, mols, number, item), ARROW_VIEWS if step["moves"] and spec.get("arrows", True) else 1
    written = {number[name, a.GetIdx()] for name, mol in mols.items() for a in mol.GetAtoms() if a.GetAtomicNum() == 1}
    best = None
    for drop in transition_states.drops(item):  # a crowded Diels-Alder complex is drawn with its halves further apart
        built = transition_states.model(item, spec["shape"], wanted, given, drop)
        ranked = _ranked(built, transition_states.views(built, written), keep, item,
                         lambda view: {name: _fragment(name, smiles[name], mols[name], number, built, view)
                                       for name in names})
        if best is None or ranked[0][0].cost < best[1][0][0].cost:
            best = built, ranked
        if ranked[0][0].cost < READABLE:
            break
    built, ranked = best
    return TransitionState(dict(spec), built, ranked[0][0], given, number, ranked[0][1], ring, ranked)


def _ranked(built: Any, views: list, keep: int, item: Any, fragments_of: Any) -> list[tuple[Any, dict]]:
    """The ``keep`` views that read best, each with its substrates; raises ``ShapeError`` when none is readable."""
    problem, ranked = None, []
    for view in views:
        if len(ranked) >= keep and view.cost >= ranked[keep - 1][0].cost:
            break
        try:
            fragments = fragments_of(view)
        except ValueError as exc:  # seen from here, a double bond or a stereocentre would read as another one
            problem = problem or exc
            continue
        view.cost += UNCLEAR * _faults(fragments, item)
        ranked.append((view, fragments))
        ranked.sort(key=lambda entry: entry[0].cost)
    if not ranked:
        raise transition_states.ShapeError(f"no view of this {built.shape} keeps the configuration readable ({problem})")
    return ranked[:keep]


def _faults(fragments: Mapping[str, ShapedFragment], item: Any) -> int:
    """What the layout check would find in the substrates taken as one structure, the new bonds included, and one by one."""
    ids, whole, nodes, inks, found = R._IDGen(1000), ET.Element("fragment", id="0"), {}, [], 0
    for fragment in fragments.values():
        element, names = fragment_element(fragment, ids)
        inks.append(figure_lint._ink(element))
        found += len(label_issues(element)) + (len(crossing_issues(element)) if len(fragments) > 1 else 0)
        nodes.update(zip(fragment.shape.model, names))
        whole.extend(element)
    for k in item.made:
        ends = {"B": nodes[item.ring[k]], "E": nodes[item.ring[(k + 1) % 6]]}
        ET.SubElement(whole, "b", {"id": str(ids.next()), **ends})
    # One bond that passes behind another belongs to the perspective; the reading cost counts it.
    crossed = [issue for issue in crossing_issues(whole) if issue["kind"] != "bond_overlap" or issue["crossings"] > 1
               or issue["stacked_atoms"] or issue["same_line"]]
    return (found + len(label_issues(whole)) + len(crossed)
            + sum(figure_lint._inks_meet(a, b) for a, b in combinations(inks, 2)))


def _wanted(spec: Mapping, mols: Mapping[str, Any], number: Mapping[Atom, int], item: Any) -> dict[int, str]:
    """Position asked for, by substituent atom; a ring atom stands for the substituent it carries."""
    wanted: dict[int, str] = {}
    for key in transition_states.POSITIONS:
        for atom in _atoms(spec.get(key), mols, key):
            here = number[atom]
            if here in item.ring:
                heavy = [s for s in item.substituents[here] if item.mol.GetAtomWithIdx(s).GetAtomicNum() != 1]
                if len(heavy) != 1:
                    raise transition_states.ShapeError(
                        f"{key}: ring atom {atom[1]} of {atom[0]} carries {len(heavy)} substituents; name the first "
                        "atom of the one you mean")
                here = heavy[0]
            elif not any(here in attached for attached in item.substituents.values()):
                raise transition_states.ShapeError(
                    f"{key}: atom {atom[1]} of {atom[0]} is not bonded to an atom of the reacting ring")
            if wanted.setdefault(here, key) != key:
                raise transition_states.ShapeError(f"atom {atom[1]} of {atom[0]} is asked to be {wanted[here]} and {key}")
    return wanted


def _drawn_beside(whole: Any, atom: int, drawn: Mapping[int, int], ring: Any) -> list[int]:
    """The drawn atoms outside the reacting ring that are bonded to ``atom``."""
    return [n.GetIdx() for n in whole.GetAtomWithIdx(atom).GetNeighbors() if n.GetIdx() in drawn and n.GetIdx() not in ring]


def _clear_side(a: Any, b: Any, centre: Any, near: list) -> int:
    """1 to draw the second line of the bond a-b on the side of ``centre``, where it belongs, or -1 when one of
    the atoms ``near`` it would sit on it there and the other side is freer."""
    along = (b - a) / (math.hypot(*(b - a)) or 1.0)
    across = np.array((-along[1], along[0]))
    across = across if float(np.dot(across, centre - a)) > 0 else -across

    def room(side: int) -> float:
        def gap(p: Any) -> float:
            reach = float(np.dot(p - a, along))
            beyond = max(-reach, reach - math.hypot(*(b - a)), 0.0)
            return math.hypot(float(np.dot(p - a, across)) - side * LINE_OFFSET, beyond)
        return min((gap(np.asarray(p, float)) for p in near), default=math.inf)

    return -1 if room(1) < LINE_ROOM and room(-1) > room(1) else 1


def _fragment(name: str, smiles: str, plain: Any, number: dict[Atom, int], built: Any, view: Any) -> ShapedFragment:
    """One substrate at the places of ``view``; raises ``ValueError`` when it would read as another compound."""
    whole = built.reaction.mol
    local = {k: i for (species, i), k in number.items() if species == name}
    drawn = {}  # ring atom -> its drawn hydrogen in the model
    for h in view.hydrogens:
        if local.get(h, -1) >= plain.GetNumAtoms():
            drawn[local[whole.GetAtomWithIdx(h).GetNeighbors()[0].GetIdx()]] = h
    mol = Chem.AddHs(plain, onlyOnAtoms=sorted(drawn)) if drawn else Chem.Mol(plain)
    own = {i: number[name, i] for i in range(plain.GetNumAtoms())}
    for atom in list(mol.GetAtoms())[plain.GetNumAtoms():]:
        own[atom.GetIdx()] = drawn[atom.GetNeighbors()[0].GetIdx()]
    conformer = Chem.Conformer(mol.GetNumAtoms())
    conformer.Set3D(False)
    for i, k in own.items():
        x, y, _ = view.places[k]
        conformer.SetAtomPosition(i, Point3D(float(x) * RING_BOND, float(y) * RING_BOND, 0.0))
    mol.RemoveAllConformers()
    mol.AddConformer(conformer, assignId=True)
    # A Kekule form in which the bonds that break are the double ones.
    Chem.Kekulize(mol, clearAromaticFlags=True)
    for bond in mol.GetBonds():
        a, b = own[bond.GetBeginAtomIdx()], own[bond.GetEndAtomIdx()]
        same = whole.GetBondBetweenAtoms(a, b)
        if same is not None:
            bond.SetBondType(same.GetBondType())
    reaction, back = built.reaction, {k: i for i, k in own.items()}
    groups = [(label, tuple(back[i] for i in match), back[outside]) for label, match, outside in view.groups
              if outside in back]

    placed = [i for i, k in own.items() if k in reaction.ring
              and mol.GetAtomWithIdx(i).GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED]
    flat = Chem.Mol(mol)
    for i in placed:  # the perspective shows the centres of the ring; their marks are set below
        flat.GetAtomWithIdx(i).SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    shape = Shape(groups=groups, model=[own[i] for i in range(mol.GetNumAtoms())],
                  written=plain.GetNumAtoms())
    pairs = [(own[a], own[b]) for a, b in ((b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds())]
    centre = sum(view.places[i][:2] for i in reaction.ring) / 6.0
    sides = {frozenset((reaction.ring[k], reaction.ring[(k + 1) % 6])): reaction.changes[k] for k in range(6)}
    for pair, bond in zip(pairs, mol.GetBonds()):
        if sides.get(frozenset(pair), 0) < 0:
            ends = (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
            if bond.GetBondType() == Chem.BondType.SINGLE:
                shape.dashed.add(ends)
            else:
                a, b = (view.places[i][:2] for i in pair)
                inward = (b[0] - a[0]) * (centre[1] - a[1]) - (b[1] - a[1]) * (centre[0] - a[0])
                near = [view.places[k][:2] for i in pair for k in _drawn_beside(whole, i, back, reaction.ring)]
                inward *= _clear_side(a, b, centre, near)
                shape.partial[ends] = "Right" if inward > 0 else "Left"  # as ChemDraw counts, on a page with y down
    for front, behind in view.front:
        if all(i in back for i in (*front, *behind)):
            shape.front.append((tuple(back[i] for i in front), tuple(back[i] for i in behind)))

    problem = None
    for turn in range(4 if placed else 1):  # a mark that a reader takes the wrong way goes to another bond
        atoms, bonds = R.placed_atoms(flat, exactly=True)
        shape.plain = set()
        for i in placed:
            free = [n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors() if own[n.GetIdx()] not in reaction.ring]
            free = free or [n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors()]
            other = free[turn % len(free)]
            trial = Chem.Mol(mol)
            bond = trial.GetBondBetweenAtoms(i, other)
            Chem.WedgeBond(bond, i, trial.GetConformer())
            up = bond.GetBondDir() == Chem.BondDir.BEGINWEDGE
            entry = next(b for b in bonds if {b["atom1"], b["atom2"]} == {i + 1, other + 1})
            entry.update(atom1=i + 1, atom2=other + 1, cfg=1 if up else 6)
            shape.plain.add((i, other))
        atoms[0]["_source_cxsmiles"] = semantic_key(mol)
        collapse_groups(atoms, bonds, groups)
        fragment = ShapedFragment(StructureRef(id=name, smiles=smiles), atoms, bonds, shape=shape)
        try:
            element, _ = fragment_element(fragment, R._IDGen(1000))
            validate_fragment(smiles, ET.tostring(element, encoding="unicode"))
            return fragment
        except ValueError as exc:
            problem = exc
    raise problem


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def fragment_element(frag: Any, ids: Any) -> tuple[ET.Element, list[str]]:
    """The structure as it is written, and the node id of every atom.

    For a substrate in a transition state: dashed bonds, plain stereo bonds, gaps where a bond passes
    behind another one, and labels in place of small groups.
    """
    text, _, _ = R._build_fragment(frag.atoms, frag.bonds, ids)
    element = ET.fromstring(text)
    nodes = element.findall("n")
    names = [node.get("id") for node in nodes]
    if not isinstance(frag, ShapedFragment):
        return element, names
    order = {name: i for i, name in enumerate(names)}
    bonds = {(order[b.get("B")], order[b.get("E")]): b for b in element.findall("b")}
    bonds.update({(j, i): b for (i, j), b in list(bonds.items())})
    for pair in sorted(frag.shape.dashed):
        bonds[pair].set("Display", "Dash")
    for pair, side in sorted(frag.shape.partial.items()):
        bond = bonds[pair]
        if (order[bond.get("B")], order[bond.get("E")]) != pair:
            side = {"Left": "Right", "Right": "Left"}[side]
        bond.set("Display2", "Dash")
        bond.set("DoublePosition", side)
    for pair in sorted(frag.shape.plain):
        bonds[pair].set("BoldWidth", f"{_PLAIN_STEREO['bold_width']:g}")
        bonds[pair].set("HashSpacing", f"{_PLAIN_STEREO['hash_spacing']:g}")
    for front, behind in frag.shape.front:
        bonds[front].set("Z", str(ids.next()))
        crossed = bonds[front].get("CrossingBonds", "").split()
        bonds[front].set("CrossingBonds", " ".join([*crossed, bonds[behind].get("id")]))
    if frag.shape.groups:
        figure_house._abbreviate(element, frag.shape.groups, nodes, ids)
    return element, names


def ring_lines(state: TransitionState, inks: Mapping[str, Any], reach: Any) -> list[tuple[tuple, tuple]]:
    """The dashed lines of the bonds being made: along a new bond, and beside a bond that becomes double.

    ``inks`` holds the drawn atoms and label boxes of each substrate, ``reach(box, point, direction)`` how
    far a label covers the line.
    """
    reaction, at = state.model.reaction, [inks[s].atoms[i] for s, i in state.ring]
    boxes = [inks[s].labels.get(i) for s, i in state.ring]
    middle = tuple(sum(p[k] for p in at) / 6.0 for k in (0, 1))
    lines = []
    for k in range(6):
        if reaction.changes[k] <= 0:
            continue
        a, b = at[k], at[(k + 1) % 6]
        length = math.dist(a, b) or 1.0
        way = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        first, last = reach(boxes[k], a, way), reach(boxes[(k + 1) % 6], b, (-way[0], -way[1]))
        shift = (0.0, 0.0)
        if k in reaction.made:
            first, last = (value + 1.2 if value else 0.8 for value in (first, last))
        else:
            normal = (-way[1], way[0])
            inward = 1.0 if normal[0] * (middle[0] - a[0]) + normal[1] * (middle[1] - a[1]) > 0 else -1.0
            shift = (normal[0] * inward * DOUBLE_GAP, normal[1] * inward * DOUBLE_GAP)
            first, last = max(first, SHORTER * length), max(last, SHORTER * length)
        lines.append(((a[0] + way[0] * first + shift[0], a[1] + way[1] * first + shift[1]),
                      (b[0] - way[0] * last + shift[0], b[1] - way[1] * last + shift[1])))
    return lines


# ---------------------------------------------------------------------------
# What the file shows
# ---------------------------------------------------------------------------

def _drawn_product(state: TransitionState, root: ET.Element) -> tuple[Any, bool]:
    """The product read from the saved positions of the atoms, with the depth of the model.

    The second value tells whether the substrates stand to each other as in the view.
    """
    points = {node.get("id"): tuple(map(float, node.get("p").split()[:2])) for node in root.iter("n") if node.get("p")}
    ring = state.model.reaction.ring
    on_page = {i: points[node] for i, node in state.nodes.items() if node in points}
    size = sum(math.dist(on_page[a], on_page[b]) for a, b in zip(ring, ring[1:] + ring[:1])) \
        / sum(math.dist(state.view.places[a][:2], state.view.places[b][:2]) for a, b in zip(ring, ring[1:] + ring[:1]))
    places = {i: (x / size, -y / size, float(state.view.places[i][2])) for i, (x, y) in on_page.items()}
    shift = [sum(places[i][k] - state.view.places[i][k] for i in ring) / 6.0 for k in (0, 1)]
    in_place = all(math.dist((x - shift[0], y - shift[1]), state.view.places[i][:2]) < MOVED
                   for i, (x, y, _) in places.items())
    mol = state.model.reaction.products
    for i in ring:  # hydrogens that are not drawn stand on atoms that are no stereocentre
        for n in mol.GetAtomWithIdx(i).GetNeighbors():
            if n.GetIdx() not in places:
                x, y, z = places[i]
                places[n.GetIdx()] = (x + 0.3 + 0.1 * (n.GetIdx() % 3), y + 0.2, z + 0.1 * (n.GetIdx() % 2))
    return transition_states.configuration(mol, places, ring), in_place


def report(state: TransitionState, number: int, root: ET.Element) -> tuple[dict, list[str], bool]:
    """(what the drawing of step ``number`` shows, warnings, whether it agrees with the products)."""
    built, warnings = state.model, []
    reaction = built.reaction
    found, in_place = _drawn_product(state, root)
    verdict = transition_states.compare(found, state.given)
    kept = Chem.MolToSmiles(found) == Chem.MolToSmiles(built.product)
    for atom in found.GetAtoms():
        atom.SetAtomMapNum(0)
    drawn = Chem.MolToSmiles(found)
    back = {k: atom for atom, k in state.number.items()}
    positions = [{"species": back[s][0], "atom": back[s][1], "position": built.positions[s]}
                 for i in reaction.ring for s in reaction.substituents[i]
                 if built.positions[s] and reaction.mol.GetAtomWithIdx(s).GetAtomicNum() != 1]
    where = f"Step {number}: the {built.shape}"
    if verdict == "differs" or not kept:
        warnings.append(f"{where} as drawn gives {drawn}, not the product of the brief.")
    elif verdict == "other compound":
        warnings.append(f"{where} gives {drawn}. The product of the brief is another compound; "
                        "check its connectivity and the order of the ring.")
    elif verdict == "open" and transition_states.has_configuration(found):
        warnings.append(f"{where} gives {drawn} (or its mirror image), but the product is drawn "
                        "without configuration. Write it in the product's SMILES.")
    unsaid = transition_states.open_geometry(reaction)
    for a, b in unsaid:
        warnings.append(f"{where} has to be drawn with the double bond of {back[a][0]} between atoms {back[a][1]} and "
                        f"{back[b][1]} as E or Z, and the SMILES does not say which. Write it as /C=C/ or /C=C\\.")
    if not in_place:
        warnings.append(f"{where} was pulled out of shape when the file was written.")
    if built.against_rule:
        alone = {s for attached in reaction.substituents.values() for s in attached
                 if any(reaction.mol.GetAtomWithIdx(other).GetAtomicNum() == 1 for other in attached)}
        axial = [f"{back[s][0]} atom {back[s][1]}" for s in sorted(alone)
                 if built.positions[s] == "axial" and s in back]
        warnings.append(f"{where} gives the product drawn only with {' and '.join(axial)} axial. With the larger groups "
                        "equatorial it gives another stereoisomer; check the geometry of the double bonds and the product.")
    if state.view.cost > CROWDED:
        warnings.append(f"{where} is crowded in every view; look at the render, and write large groups as [1*], [2*].")
    entry = {
        "step": number, "shape": built.shape, "ring": [list(atom) for atom in state.ring], "positions": positions,
        "product_drawn": drawn,
        "product_check": {"open": "the product has no configuration"}.get(verdict, verdict),
    }
    relation = transition_states.relation(reaction, built.places)
    if relation:
        entry["relation"] = relation
    return entry, warnings, in_place and not unsaid and kept and verdict in ("matches", "open")


__all__ = ["KEYS", "ShapedFragment", "TransitionState", "build", "fragment_element", "report", "ring_lines",
           "spec_errors"]
