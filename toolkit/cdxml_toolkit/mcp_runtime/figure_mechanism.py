"""Reaction mechanisms for draw_figure: structures with the curved arrows the brief lists.

The brief names every species, the steps in the order they happen and, for
each step, the electron moves as (from atom or bond, to atom or bond). This
module places the structures, turns each move into a curved arrow from the
drawn 2D coordinates, checks that no arrow runs through a bond, a label or
another arrow (one automatic re-layout if one does), and reads the saved file
back. When the moves of a step close a ring through a bond that is being made,
the reacting atoms are drawn as that ring (:mod:`.figure_pericyclic`); a step that asks
for a transition state gets it as a chair or boat (:mod:`.figure_transition_state`). It never
decides which electrons move: a brief without moves is refused, and a move
that looks wrong is drawn as given and reported.
"""
from __future__ import annotations

import copy
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from rdkit import Chem

from ..constants import (
    ACS_BOND_LENGTH,
    ACS_LINE_WIDTH,
    LAYOUT_BELOW_GAP,
    LAYOUT_FRAG_GAP_BONDS,
    LAYOUT_INTER_GAP_BONDS,
    LAYOUT_PLUS_GAP,
)
from ..cdxml_utils import label_boxes, label_issues, pad_box, segment_hits_box
from ..chemistry_semantics import mol_with_written_hydrogens, unpaired_electrons
from ..drawing_objects import BRACKET_PAD, straight_line, ts_bracket, undrawn_groups_warning
from ..render import renderer as R
from ..render.schema import StructureRef
from ..templates.transition_states import ShapeError
from ..text_formatting import normalize_condition_text
from . import figure_brief, figure_draw, figure_electrons, figure_house, figure_lint, figure_pericyclic
from . import figure_transition_state
from ..runtime_support import artifact_safety

MECH_KEYS = {"kind", "species", "steps", "max_width", "title", "style", "show_atom_numbers"}
SPECIES_KEYS = {"id", "smiles", "name", "label"}
STEP_KEYS = {"substrates", "products", "above", "below", "yield", "arrow", "moves", "transition_state"}
MOVE_KEYS = {"from", "to", "electrons"}
END_KEYS = {"species", "atom", "bond"}
MECH_ARROWS = ("solid", "reversible", "resonance")

X0 = 100.0                 # left edge of every row
FIRST_ROW_TOP = 120.0      # page y of the top of the first row
ROW_GAP = 18.0
TITLE_ROOM = 18.0
BULGE_MIN, BULGE_MAX = 9.0, 28.0
RELAYOUT_BULGE = 1.35
SAMPLES = 24
CARBON_STANDOFF = 3.0      # white space between an arrow and a carbon it starts from or reaches
LABEL_STANDOFF = 1.5       # the same for the edge of an atom label
HEAD_REACH = 2.5           # how far ChemDraw draws the head of a curve past its last point
BOND_STANDOFF = 2.0        # and for the line of a bond
BOND_CLEARANCE = 1.5       # how close an arrow may pass any bond
LABEL_CLEARANCE = 1.0      # or label
CURVE_CLEARANCE = 2.0      # or other arrow
LABEL_MARGIN = 2.0         # white space ChemDraw keeps between a label and its bonds
LABEL_DEPTH = 3.0          # part of a one-line label below its atom that a structure's box leaves out
MIN_VISIBLE_BOND = 7.0     # shorter lines between two labels are lengthened
ANGLE_STEP = 15            # directions tried around an atom (degrees)
BOND_TILTS = (0, 30, -30, 60, -60)   # directions tried at a bond, from its perpendicular
HEIGHTS = ((1.0, 0.0), (0.75, 1.0), (1.4, 1.5), (1.9, 4.0), (2.5, 8.0))   # (relative arc height, cost)
MAX_TRIALS = 800           # curves tested for one arrow when none is clear
HIT_COST = 40.0
LOOP_ROOM = 12.0           # room for the arrows round a transition state, inside its bracket


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _end_errors(where: str, end: Any, ids: set[str]) -> list[str]:
    if not isinstance(end, dict):
        return [f"{where}: give the species and exactly one of atom or bond."]
    errors: list[str] = []
    errors += figure_brief.unknown_keys_error(where, end, END_KEYS)
    species = end.get("species")
    if species is None:
        errors.append(f"{where}: species is missing.")
    elif species not in ids:
        errors.append(f"{where}: species {species!r} is not in species.")
    given = [key for key in ("atom", "bond") if end.get(key) is not None]
    if len(given) != 1:
        errors.append(f"{where}: give exactly one of atom or bond.")
    elif given[0] == "atom" and not (_is_int(end["atom"]) and end["atom"] >= 0):
        errors.append(f"{where}: atom must be a whole number from 0.")
    elif given[0] == "bond":
        bond = end["bond"]
        if not (isinstance(bond, (list, tuple)) and len(bond) == 2 and all(_is_int(i) and i >= 0 for i in bond)
                and bond[0] != bond[1]):
            errors.append(f"{where}: bond must be two different atom numbers, such as [1, 2].")
    return errors


def _validate(brief: dict) -> list[str]:
    errors = figure_brief.header_errors(brief, MECH_KEYS, "mechanism")
    errors += figure_brief.max_width_errors(brief)
    if brief.get("show_atom_numbers") is not None and not isinstance(brief["show_atom_numbers"], bool):
        errors.append("show_atom_numbers must be true or false.")
    if brief.get("title") is not None and not isinstance(brief["title"], str):
        errors.append("title must be text.")

    species = brief.get("species")
    if not isinstance(species, list) or not species:
        errors.append("species: list every structure that is drawn, each with an id and a smiles or a name.")
    species_errors, ids = figure_brief.species_errors(species, SPECIES_KEYS)
    errors += species_errors

    steps = brief.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append("steps: give at least one step with substrates, products and moves.")
        steps = []
    produced: dict[str, int] = {}
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            errors.append(f"Step {number} must be an object.")
            continue
        errors += figure_brief.unknown_keys_error(f"Step {number}", step, STEP_KEYS)
        members: dict[str, list] = {}
        for side in ("substrates", "products"):
            members[side] = _as_ids(step.get(side))
            if not members[side]:
                errors.append(f"Step {number} needs {side}.")
            for member in members[side]:
                if member not in ids:
                    errors.append(f"Step {number} names {member!r} in {side}, which is not in species.")
        for product in members["products"]:
            if product in produced:
                errors.append(f"Species {product} is produced by step {produced[product]} and step {number}; "
                              "draw a second copy under another id if both are meant.")
            produced.setdefault(product, number)
        if step.get("arrow", "solid") not in MECH_ARROWS:
            errors.append(f"Step {number}: arrow must be one of {list(MECH_ARROWS)}.")
        state, moves = step.get("transition_state"), step.get("moves")
        if state is not None:
            errors += figure_transition_state.spec_errors(f"Step {number}", state)
            if moves is None and isinstance(state, dict) and state.get("ring"):
                continue  # the ring says which bonds are made and broken
        if not isinstance(moves, list) or not moves:
            errors.append(f"Step {number} needs moves: list each electron move as from and to "
                          "(an atom number or a bond). A mechanism is never inferred.")
            continue
        for index, move in enumerate(moves, 1):
            errors += _move_errors(number, index, move, members["substrates"], ids)
    return errors


def _as_ids(value: Any) -> list[str]:
    return [str(i) for i in figure_draw._as_list(value)]


def _move_errors(number: int, index: int, move: Any, substrates: list[str], ids: set[str]) -> list[str]:
    where = f"Step {number} move {index}"
    if not isinstance(move, dict):
        return [f"{where} must be an object with from and to."]
    errors: list[str] = []
    errors += figure_brief.unknown_keys_error(where, move, MOVE_KEYS)
    if move.get("electrons", 2) not in (1, 2) or isinstance(move.get("electrons"), bool):
        errors.append(f"{where}: electrons must be 1 or 2.")
    for side in ("from", "to"):
        errors += _end_errors(f"{where} {side}", move.get(side), ids)
        end = move.get(side)
        if isinstance(end, dict) and end.get("species") in ids and end["species"] not in substrates:
            errors.append(f"{where} {side}: species {end['species']!r} is not one of the step's substrates; "
                          "electrons move within the species that react.")
        elif isinstance(end, dict) and substrates.count(str(end.get("species"))) > 1:
            errors.append(f"{where} {side}: species {end['species']!r} is listed {substrates.count(end['species'])} "
                          "times in the substrates, so the arrow could belong to any copy. Give the second copy its "
                          "own id in species with the same smiles, and use both ids in substrates and moves.")
    if not errors and _end_key(move["from"]) == _end_key(move["to"]):
        errors.append(f"{where}: the arrow starts and ends on the same atom or bond.")
    return errors


def _end_key(end: dict) -> tuple:
    if end.get("atom") is not None:
        return (end["species"], "atom", end["atom"])
    return (end["species"], "bond", tuple(sorted(end["bond"])))


def _index_errors(brief: dict, mols: dict[str, Any]) -> list[str]:
    """Atom and bond numbers must exist in the grounded structures."""
    errors: list[str] = []
    for number, step in enumerate(brief["steps"], 1):
        for index, move in enumerate(step["moves"], 1):
            for side in ("from", "to"):
                end = move[side]
                mol = mols[end["species"]]
                where = f"Step {number} move {index} {side}"
                if end.get("atom") is not None:
                    if end["atom"] >= mol.GetNumAtoms():
                        errors.append(f"{where}: atom {end['atom']} does not exist in {end['species']} "
                                      f"({mol.GetNumAtoms()} atoms, numbered from 0).")
                else:
                    i, j = end["bond"]
                    if max(i, j) >= mol.GetNumAtoms() or mol.GetBondBetweenAtoms(i, j) is None:
                        errors.append(f"{where}: bond {[i, j]} does not exist in {end['species']}.")
    return errors


# ---------------------------------------------------------------------------
# Move checks (reported, never blocking)
# ---------------------------------------------------------------------------

def _describe(end: dict, mol) -> str:
    if end.get("atom") is not None:
        return f"{end['species']} atom {end['atom']} ({mol.GetAtomWithIdx(end['atom']).GetSymbol()})"
    i, j = end["bond"]
    return f"{end['species']} bond {i}-{j}"


def _move_checks(move: dict, mol) -> list[str]:
    checks: list[str] = []
    source = move["from"]
    if source.get("atom") is None:
        return checks
    atom = mol.GetAtomWithIdx(source["atom"])
    name = _describe(source, mol)
    if move.get("electrons", 2) == 2:
        if atom.GetFormalCharge() >= 0 and figure_electrons.lone_pairs(atom) == 0:
            checks.append(f"{name} has no lone pair or negative charge to donate; "
                          "start the arrow on a bond or on an atom that has one.")
    elif unpaired_electrons(atom) == 0:
        checks.append(f"{name} has no unpaired electron for a one-electron arrow.")
    return checks


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

@dataclass
class _Inst:
    uid: int
    species: str
    frag: Any
    row: int = 0


@dataclass
class _Drawing:
    cdxml: Any
    lint_cdxml: Any
    rows: list
    curves: list
    notes: list = field(default_factory=list)


@dataclass
class _Ink:
    """What one placed structure draws: atom positions, label boxes and the visible part of each bond."""
    atoms: list
    labels: dict
    bonds: dict


def _exit(box, point, direction) -> float:
    """How far from ``point`` a ray leaves ``box``; 0 when it starts outside."""
    if box is None or not (box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]):
        return 0.0
    reach = [((box[2] if d > 0 else box[0]) - at if axis == 0 else (box[3] if d > 0 else box[1]) - at) / d
             for axis, (at, d) in enumerate(zip(point, direction)) if abs(d) > 1e-9]
    return min(reach)


def _ink(frag) -> _Ink:
    element, nodes = figure_transition_state.fragment_element(frag, R._IDGen(1000))
    number = {node: i for i, node in enumerate(nodes)}
    atoms = [(a["x"], a["y"]) for a in frag.atoms]
    labels = {number[node.get("id")]: box for node, box in label_boxes(element, glyph=True)}
    hidden = {i: pad_box(box, LABEL_MARGIN) for i, box in labels.items()}
    bonds = {}
    for bond in element.findall("b"):
        i, j = sorted((number[bond.get("B")], number[bond.get("E")]))
        a, b = atoms[i], atoms[j]
        ux, uy = _unit(b[0] - a[0], b[1] - a[1])
        first, last = _exit(hidden.get(i), a, (ux, uy)), _exit(hidden.get(j), b, (-ux, -uy))
        bonds[i, j] = ((a[0] + ux * first, a[1] + uy * first), (b[0] - ux * last, b[1] - uy * last),
                       math.dist(a, b) - first - last)
    return _Ink(atoms, labels, bonds)


def _lengthen_hidden_bonds(frag) -> Any:
    """Pull apart atoms whose labels cover most of the bond between them, as in O-Mg-Br.

    A bond that would push its atoms into another part of the structure keeps its length.
    """
    def clashes() -> int:
        return len(label_issues(figure_transition_state.fragment_element(frag, R._IDGen(1000))[0]))

    neighbours: dict[int, set] = {i: set() for i in range(len(frag.atoms))}
    bonds = _ink(frag).bonds
    for i, j in bonds:
        neighbours[i].add(j)
        neighbours[j].add(i)
    for (i, j), (_, _, visible) in bonds.items():
        if visible >= MIN_VISIBLE_BOND:
            continue
        side, waiting = {j}, [j]
        while waiting:
            here = waiting.pop()
            for atom in neighbours[here] - side - ({i} if here == j else set()):
                side.add(atom)
                waiting.append(atom)
        if i in side:
            continue  # a ring bond keeps its length
        a, b = frag.atoms[i], frag.atoms[j]
        ux, uy = _unit(b["x"] - a["x"], b["y"] - a["y"])
        missing = MIN_VISIBLE_BOND - visible
        moved, before = [frag.atoms[k] for k in side], clashes()
        R._shift_atoms(moved, ux * missing, uy * missing)
        if clashes() > before:
            R._shift_atoms(moved, -ux * missing, -uy * missing)
    return _boxed(frag)


def _boxed(frag) -> Any:
    left, top, right, bottom = R._fragment_bbox(frag.atoms)
    # Labels such as R1 reach over the sides, and hydrogens stacked under an atom count for the compound number.
    labels = list(_ink(frag).labels.values())
    left, right = min([left, *(box[0] for box in labels)]), max([right, *(box[2] for box in labels)])
    lowest = max((box[3] for box in labels), default=bottom)
    frag.bbox = (left, top, right, max(bottom, lowest - LABEL_DEPTH))
    frag.cx, frag.cy = R._bbox_center(frag.bbox)
    return frag


def _place_together(insts: list, left: float, row: int) -> float:
    """Move structures as one block, their relative places kept; return the block's right edge."""
    boxes = [inst.frag.bbox for inst in insts]
    dx = left - min(b[0] for b in boxes)
    dy = -(min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2.0
    for inst in insts:
        R._shift_atoms(inst.frag.atoms, dx, dy)
        _boxed(inst.frag)
        inst.row = row
    return max(inst.frag.bbox[2] for inst in insts)


def _place(inst: _Inst, left: float, row: int) -> float:
    """Put the structure's left edge at ``left`` and its centre on the arrow line; return its right edge."""
    frag = inst.frag
    R._shift_atoms(frag.atoms, left + R._bbox_width(frag.bbox) / 2.0 - frag.cx, -frag.cy)
    _boxed(frag)
    inst.row = row
    return frag.bbox[2]


def _partners(species: str, order: list[str], moves) -> list[tuple[list[int], int]]:
    """(atoms of ``species``, side) for every arrow to or from another structure; side is -1 left, 1 right."""
    found = []
    for move in moves:
        for here, there in ((move["from"], move["to"]), (move["to"], move["from"])):
            if here["species"] == species != there["species"]:
                atoms = [here["atom"]] if here.get("atom") is not None else list(here["bond"])
                found.append((atoms, 1 if order.index(there["species"]) > order.index(species) else -1))
    return found


def _facing(ref: StructureRef, partners) -> Any:
    """The structure, mirrored or turned when that brings the atoms other structures react with to their side."""
    best = _lengthen_hidden_bonds(R._resolve_structure(ref))
    if not partners:
        return best

    def cost(frag) -> float:
        left, top, right, _ = frag.bbox
        total = 0.0
        for atoms, side in partners:
            x = sum(frag.atoms[i]["x"] for i in atoms) / len(atoms)
            y = sum(frag.atoms[i]["y"] for i in atoms) / len(atoms)
            # Arrows between structures pass over the top, so a high atom is the easier one to reach.
            total += (right - x if side > 0 else x - left) + 0.5 * (y - top)
        return total

    lowest = cost(best) - 0.5 * ACS_BOND_LENGTH  # turn a structure only for a clear gain
    for orientation in R.ORIENTATIONS:
        trial = _lengthen_hidden_bonds(R._resolve_structure(replace(ref, orientation=orientation)))
        if cost(trial) < lowest:
            best, lowest = trial, cost(trial)
    return best


def _text_lines(step: dict) -> tuple[list[str], list[str]]:
    above = [normalize_condition_text(str(t)) for t in figure_draw._as_list(step.get("above"))]
    below = [normalize_condition_text(str(t)) for t in figure_draw._as_list(step.get("below"))]
    if step.get("yield") not in (None, ""):
        below.append(str(step["yield"]))
    return above, below


def _arrange(brief: dict, grounded: list[dict], width: float, gap_scale: float, folds: list[dict],
             states: list):
    """Place every structure and step arrow in rows; returns (rows, per-step instances, notes).

    ``folds`` holds, for each step, the substrates drawn as the ring its moves close, and ``states`` its
    transition state or None.
    """
    bond = ACS_BOND_LENGTH
    frag_gap = bond * LAYOUT_FRAG_GAP_BONDS * gap_scale
    inter_gap = max(bond * LAYOUT_INTER_GAP_BONDS, LAYOUT_PLUS_GAP) * gap_scale
    limit = X0 + width
    by_id = {g["id"]: g for g in grounded}
    insts: list[_Inst] = []
    notes: list[str] = []

    def new(species: str, partners: tuple = (), fold: dict | None = None) -> _Inst:
        item = by_id[species]
        label = str(item["label"]) if item["label"] else None
        ref = StructureRef(id=species, smiles=item["smiles"], label=label, written_hydrogens=True,
                           geometry=item.get("geometry"))
        if fold and species in fold:
            frag = R._resolve_structure(ref)
            frag.atoms, frag.bonds = copy.deepcopy(fold[species])
            _boxed(frag)
        else:
            frag = _facing(ref, partners)
        inst = _Inst(len(insts), species, frag)
        insts.append(inst)
        return inst

    def place_group(row_items: list, ids: list[str], cursor: float, row: int,
                    moves: tuple = (), fold: dict | None = None) -> tuple[list[_Inst], float]:
        if fold and len(fold) == len(ids) > 1:
            # The partners stand in their reacting positions, without a plus between them.
            placed = [new(species, fold=fold) for species in ids]
            row_items += [{"t": "frag", "inst": inst} for inst in placed]
            return placed, _place_together(placed, cursor, row) + inter_gap
        placed = []
        for position, species in enumerate(ids):
            if position:
                row_items.append({"t": "plus", "x": cursor - inter_gap / 2.0})
            inst = new(species, _partners(species, ids, moves), fold)
            cursor = _place(inst, cursor, row) + inter_gap
            row_items.append({"t": "frag", "inst": inst})
            placed.append(inst)
        return placed, cursor

    def place_state(row_items: list, state: Any, cursor: float, row: int) -> tuple[list[_Inst], float]:
        """The transition state with room for its arrows, its bracket and the dagger."""
        placed = []
        for species, shaped in state.fragments.items():
            insts.append(_Inst(len(insts), species, _boxed(copy.deepcopy(shaped))))
            placed.append(insts[-1])
        room = BRACKET_PAD + (LOOP_ROOM if _state_arrows(state) else 0.0)
        right = _place_together(placed, cursor + room, row)
        row_items += [{"t": "frag", "inst": inst} for inst in placed]
        row_items.append({"t": "state", "state": state, "insts": placed})
        return placed, right + room + (9.0 if state.spec.get("bracket", True) else 0.0)

    rows: list[list[dict]] = []
    step_insts: list[dict] = []
    drawn: set[str] = set()
    previous_products: list[str] = []
    last_product: _Inst | None = None

    for number, step in enumerate(brief["steps"], 1):
        substrates, products = _as_ids(step["substrates"]), _as_ids(step["products"])
        above, below = _text_lines(step)
        fold = folds[number - 1]
        # A product that the next step starts from alone is drawn once, so it takes that step's shape.
        follows = number < len(folds) and _as_ids(brief["steps"][number]["substrates"]) == products
        state = states[number - 1]
        shortest = (3.0 if state else 5.0) * bond  # three stages of a step share a row when the arrows are short
        arrow_len = max(max(R._estimate_text_width(above), R._estimate_text_width(below)) + 10.0, shortest)
        product_widths = []
        for species in products:
            probe = _lengthen_hidden_bonds(R._resolve_structure(StructureRef(
                id=species, smiles=by_id[species]["smiles"], written_hydrogens=True,
                geometry=by_id[species].get("geometry"))))
            product_widths.append(R._bbox_width(probe.bbox))
        beyond_head = frag_gap + sum(product_widths) + inter_gap * (len(products) - 1)
        after_arrow = 0.3 * frag_gap + arrow_len + beyond_head

        chained = number > 1 and substrates == previous_products and len(previous_products) == 1 and last_product
        sub_insts: list[_Inst]
        if state and not state.spec.get("show_substrates", True):
            rows.append([])
            row_items = rows[-1]
            sub_insts, cursor = [], X0
        elif chained:
            row_items = rows[-1]
            cursor = last_product.frag.bbox[2] + inter_gap
            if cursor + after_arrow > limit and any(i["t"] == "arrow" for i in row_items):
                rows.append([])
                row_items = rows[-1]
                sub_insts, cursor = place_group(row_items, substrates, X0, len(rows) - 1, step["moves"],
                                                fold)
                notes.append(f"species {substrates[0]} is drawn again at the start of row {len(rows)} "
                             "because the route does not fit on one row.")
            else:
                sub_insts = [last_product]
        else:
            rows.append([])
            row_items = rows[-1]
            for species in substrates:
                if species in drawn:
                    notes.append(f"species {species} is drawn again in step {number} (row {len(rows)}) because "
                                 "that step has more than one substrate or does not directly follow the previous one.")
            sub_insts, cursor = place_group(row_items, substrates, X0, len(rows) - 1, step["moves"],
                                                fold)
        drawn.update(substrates)

        reacting = sub_insts
        tail = cursor + (0.3 * frag_gap if sub_insts else 0.0)
        head = tail + arrow_len
        if state:
            if sub_insts:
                shaped = [inst.bbox for inst in state.fragments.values()]
                shaped_width = max(b[2] for b in shaped) - min(b[0] for b in shaped) + 2.0 * (BRACKET_PAD + LOOP_ROOM)
                if head + frag_gap + shaped_width + after_arrow - arrow_len + shortest > limit:
                    rows.append([])
                    row_items = rows[-1]
                    tail, head = X0, X0 + arrow_len
                    notes.append(f"the transition state of step {number} starts row {len(rows)} because the step "
                                 "does not fit on one row.")
                row_items.append({"t": "arrow", "tail": tail, "head": head, "above": above, "below": below,
                                  "style": step.get("arrow", "solid")})
                above, below, cursor = [], [], head + frag_gap
                arrow_len = shortest
            reacting, cursor = place_state(row_items, state, cursor, len(rows) - 1)
            tail = cursor + frag_gap
            if tail + arrow_len + beyond_head > limit:
                rows.append([])
                row_items = rows[-1]
                tail = X0
                notes.append(f"the products of step {number} start row {len(rows)} because the step does not fit on "
                             "one row.")
            head = tail + arrow_len
        row_items.append({"t": "arrow", "tail": tail, "head": head, "above": above, "below": below,
                          "style": step.get("arrow", "solid")})
        prod_insts, cursor = place_group(row_items, products, head + frag_gap, len(rows) - 1,
                                         fold=folds[number] if follows and len(products) == 1 else None)
        drawn.update(products)
        step_insts.append({"subs": dict(zip(state.fragments if state else substrates, reacting)),
                           "prods": dict(zip(products, prod_insts))})
        previous_products = products
        last_product = prod_insts[0] if len(prod_insts) == 1 else None
    return rows, step_insts, notes


def _state_arrows(state: Any) -> bool:
    return bool(state.spec.get("arrows", True))


def _row_extent(row: list[dict]) -> tuple[float, float]:
    top = bottom = 0.0
    for item in row:
        if item["t"] == "frag":
            frag = item["inst"].frag
            top = min(top, frag.bbox[1])
            bottom = max(bottom, frag.bbox[3] + (20.0 if frag.ref.label else 0.0))
        elif item["t"] == "arrow":
            if item["above"]:
                top = min(top, -LAYOUT_BELOW_GAP - R._estimate_text_height(item["above"]))
            if item["below"]:
                bottom = max(bottom, LAYOUT_BELOW_GAP + R._estimate_text_height(item["below"]))
        elif item["t"] == "state" and item["state"].spec.get("bracket", True):
            top, bottom = min(top, item["box"][1]), max(bottom, item["box"][3])
            if item["state"].spec.get("label"):
                bottom += 16.0
    return top, bottom


# ---------------------------------------------------------------------------
# Curved arrows
# ---------------------------------------------------------------------------

def _unit(dx: float, dy: float) -> tuple[float, float]:
    length = math.hypot(dx, dy) or 1.0
    return dx / length, dy / length


def _turned(direction, degrees: float) -> tuple[float, float]:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return direction[0] * c - direction[1] * s, direction[0] * s + direction[1] * c


def _ends(ink: _Ink, end: dict, head: bool = False) -> tuple[tuple[float, float], list]:
    """The atom or bond an arrow end belongs to, and the places it may stand: (point, direction out, cost).

    The ``head`` of an arrow keeps clear of the letters of a label by the length ChemDraw adds to it.
    """
    if end.get("atom") is not None:
        centre, box = ink.atoms[end["atom"]], ink.labels.get(end["atom"])
        bonds = [_unit(ink.atoms[j if i == end["atom"] else i][0] - centre[0],
                       ink.atoms[j if i == end["atom"] else i][1] - centre[1])
                 for i, j in ink.bonds if end["atom"] in (i, j)]
        places = []
        for angle in range(0, 360, ANGLE_STEP):
            out = _turned((1.0, 0.0), angle)
            reach = _exit(box, centre, out) + LABEL_STANDOFF if box else CARBON_STANDOFF
            beyond = HEAD_REACH if head and box else 0.0
            # Leaving across the H or charge of a wide label reads as starting there.
            cost = (max(reach - 7.0, 0.0) / 2.0) ** 2
            cost += sum(6.0 for bond in bonds if out[0] * bond[0] + out[1] * bond[1] > 0.8)
            places.append(((centre[0] + out[0] * (reach + beyond), centre[1] + out[1] * (reach + beyond)), out, cost))
        return centre, places
    a, b, _ = ink.bonds[tuple(sorted(end["bond"]))]
    centre = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    first, last = (ink.atoms[i] for i in sorted(end["bond"]))
    ux, uy = _unit(last[0] - first[0], last[1] - first[1])
    return centre, [((centre[0] + nx * BOND_STANDOFF, centre[1] + ny * BOND_STANDOFF), _turned((nx, ny), tilt),
                     abs(tilt) / 30.0)
                    for nx, ny in ((-uy, ux), (uy, -ux)) for tilt in BOND_TILTS]


def _angle(direction, reference) -> float:
    """Signed angle in degrees from ``reference`` to ``direction``."""
    return math.degrees(math.atan2(reference[0] * direction[1] - reference[1] * direction[0],
                                   reference[0] * direction[0] + reference[1] * direction[1]))


def _candidates(source, target, middle, bulge: float):
    """Curves between two ends, the most conventional first: one even arc, lower arcs before higher ones.

    ``middle`` is the point the arc should curve away from; None prefers arcs over the top.
    """
    (src, starts), (dst, stops) = source, target
    length = math.dist(src, dst)
    chord = _unit(dst[0] - src[0], dst[1] - src[1])
    # Long arrows leave at 45 degrees; one from an atom to its own bond has to loop out sideways.
    ideal = 45.0 + 45.0 * min(max((30.0 - length) / 20.0, 0.0), 1.0)
    reach = min(max(0.45 * length, BULGE_MIN), BULGE_MAX) * bulge / (0.75 * math.sin(math.radians(ideal)))
    reach = min(reach, 0.4 * length * bulge / max(math.cos(math.radians(ideal)), 1e-6))
    away = {}
    for side in (1, -1):
        normal = (-chord[1] * side, chord[0] * side)
        if middle is None:
            away[side] = 5.0 if normal[1] > 0.3 else 0.0
        else:
            centre = ((src[0] + dst[0]) / 2.0 - middle[0], (src[1] + dst[1]) / 2.0 - middle[1])
            away[side] = 3.0 if normal[0] * centre[0] + normal[1] * centre[1] < 0 else 0.0
    found = []
    for p0, out0, cost0 in starts:
        lean0 = _angle(out0, chord)
        for p3, out3, cost3 in stops:
            lean3 = -_angle(out3, (-chord[0], -chord[1]))
            side = 1 if lean0 + lean3 > 0 else -1
            shape = ((side * lean0 - ideal) / 20.0) ** 2 + ((side * lean3 - ideal) / 20.0) ** 2 + away[side]
            # Handles that together reach further than the chord meet in a sharp point.
            along = (math.cos(math.radians(lean0)) + math.cos(math.radians(lean3))) / (math.dist(p0, p3) or 1.0)
            for scale, height_cost in HEIGHTS:
                sharp = 25.0 * max(reach * scale * along - 0.8, 0.0)
                found.append((cost0 + cost3 + shape + height_cost + sharp, p0, out0, p3, out3, reach * scale))
    found.sort(key=lambda item: item[0])
    for cost, p0, out0, p3, out3, k in found:
        yield cost, [p0, (p0[0] + out0[0] * k, p0[1] + out0[1] * k), (p3[0] + out3[0] * k, p3[1] + out3[1] * k), p3]


def _sample(points, count: int = SAMPLES):
    out = []
    for step in range(count + 1):
        t = step / count
        u = 1 - t
        out.append((
            u ** 3 * points[0][0] + 3 * u * u * t * points[1][0] + 3 * u * t * t * points[2][0] + t ** 3 * points[3][0],
            u ** 3 * points[0][1] + 3 * u * u * t * points[1][1] + 3 * u * t * t * points[2][1] + t ** 3 * points[3][1],
        ))
    return out


def _bounds(points, by: float):
    return (min(x for x, _ in points) - by, min(y for _, y in points) - by,
            max(x for x, _ in points) + by, max(y for _, y in points) + by)


def _obstacle(name: str, clearance: float, box=None, line=None, uid=None) -> dict:
    """Something an arrow must not touch: a box, or a line of points."""
    return {"name": name, "uid": uid, "clearance": clearance, "line": line,
            "box": pad_box(box, clearance) if line is None else _bounds(line, clearance)}


def _hits(path, obstacles: list[dict]) -> list[dict]:
    """The obstacles a sampled curve touches."""
    around = _bounds(path, 0.0)
    pieces = list(zip(path, path[1:]))
    found = []
    for obstacle in obstacles:
        box, line = obstacle["box"], obstacle["line"]
        if around[0] > box[2] or around[2] < box[0] or around[1] > box[3] or around[3] < box[1]:
            continue
        near = [piece for piece in pieces if segment_hits_box(*piece, box)]
        if near and (line is None or any(figure_lint._segment_distance(a, b, c, d) < obstacle["clearance"]
                                         for a, b in near for c, d in zip(line, line[1:]))):
            found.append(obstacle)
    return found


def _row_obstacles(row: list[dict], inks: dict[int, _Ink]) -> list[dict]:
    """Every bond, atom label, compound number and plus sign of a row."""
    found = []
    for item in row:
        if item["t"] == "plus":
            found.append(_obstacle("the plus sign", LABEL_CLEARANCE, box=(item["x"] - 3, -3, item["x"] + 3, 3)))
        if item["t"] == "state":
            found += [_obstacle("a bond being made", BOND_CLEARANCE, line=list(line)) for line in item["lines"]]
        if item["t"] != "frag":
            continue
        inst = item["inst"]
        ink, frag, name = inks[inst.uid], inst.frag, inst.species
        for i, box in ink.labels.items():
            found.append(_obstacle(f"{name} atom {i}", LABEL_CLEARANCE, box=box, uid=inst.uid))
        for (i, j), (a, b, visible) in ink.bonds.items():
            if visible > 0:
                found.append(_obstacle(f"{name} bond {i}-{j}", BOND_CLEARANCE, line=[a, b], uid=inst.uid))
        if frag.ref.label:
            half = R._estimate_text_width([frag.ref.label]) / 2.0 + 1.0
            found.append(_obstacle(f"the label {frag.ref.label}", LABEL_CLEARANCE, uid=inst.uid, box=(
                frag.cx - half, frag.bbox[3] + 14.0 - R._CAP_HEIGHT, frag.cx + half, frag.bbox[3] + 14.0 + R._DESCENT)))
    return found


def _row_curves(brief: dict, step_insts: list[dict], rows: list[list[dict]], bulge: float,
                folds: list[Any]) -> dict[int, list[dict]]:
    """Curved arrows in row-local coordinates, keyed by row."""
    inks = {item["inst"].uid: _ink(item["inst"].frag) for row in rows for item in row if item["t"] == "frag"}
    for item in (item for row in rows for item in row if item["t"] == "state"):
        item["lines"] = figure_transition_state.ring_lines(
            item["state"], {inst.species: inks[inst.uid] for inst in item["insts"]},
            lambda box, point, way: _exit(box and pad_box(box, LABEL_MARGIN - 1.0), point, way))
    obstacles = [_row_obstacles(row, inks) for row in rows]
    curves: dict[int, list[dict]] = {i: [] for i in range(len(rows))}
    for number, step in enumerate(brief["steps"], 1):
        subs = step_insts[number - 1]["subs"]
        fold = folds[number - 1]
        if isinstance(fold, figure_transition_state.TransitionState) and not _state_arrows(fold):
            continue
        for index, move in enumerate(step["moves"], 1):
            src, dst = subs[move["from"]["species"]], subs[move["to"]["species"]]
            middle = None
            if fold:  # the arrows of a pericyclic step run round the outside of its ring
                pts = [inks[subs[s].uid].atoms[i] for s, i in fold.ring]
            else:
                pts = inks[src.uid].atoms if src is dst else []
            if pts:
                middle = (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))
            curves[src.row].append({
                "step": number, "move": index, "electrons": move.get("electrons", 2), "within": src is dst,
                "uids": {src.uid, dst.uid}, "pts": None, "hits": [],
                "ends": (_ends(inks[src.uid], move["from"]), _ends(inks[dst.uid], move["to"], head=True), middle)})

    for row, group in curves.items():
        for turn in range(2):  # the second turn lets an early arrow make room for a later one
            for curve in group:
                if turn and not any(c["hits"] for c in group):
                    break
                others = [_obstacle(f"the arrow of move {c['move']}", CURVE_CLEARANCE, line=_sample(c["pts"], 12))
                          for c in group if c is not curve and c["pts"]]
                best = None
                for trial, (cost, points) in enumerate(_candidates(*curve["ends"], bulge)):
                    if best and (cost >= best[0] or trial >= MAX_TRIALS):
                        break
                    hits = _hits(_sample(points, 16), obstacles[row] + others)
                    total = cost + HIT_COST * len(hits)
                    if best is None or total < best[0]:
                        best = (total, points, hits)
                curve["pts"], curve["hits"] = best[1], best[2]
    return curves


def _with_room_for_arrows(step: dict, state: Any) -> None:
    """Turn a transition state so that its curved arrows run clear, if one of its good views allows that."""
    if not step["moves"] or not _state_arrows(state):
        return
    best = None
    for view, fragments in state.choices:
        if best and view.cost >= best[0]:
            break
        state.view, state.fragments = view, fragments
        insts = [_Inst(k, species, frag) for k, (species, frag) in enumerate(fragments.items())]
        row = [{"t": "frag", "inst": inst} for inst in insts] + [{"t": "state", "state": state, "insts": insts}]
        curves = _row_curves({"steps": [step]}, [{"subs": {inst.species: inst for inst in insts}}], [row], 1.0, [state])
        cost = view.cost + HIT_COST * sum(len(curve["hits"]) for curve in curves[0])
        if best is None or cost < best[0]:
            best = (cost, view, fragments)
    _, state.view, state.fragments = best


def _crossings(curves: list[dict]) -> list[dict]:
    """What a curved arrow passes through."""
    return [{"step": curve["step"], "move": curve["move"], "with": hit["name"],
             "within_one_structure": curve["within"] and hit["uid"] in (*curve["uids"], None)}
            for curve in curves for hit in curve["hits"]]


def _curve_xml(curve: dict, ids) -> str:
    p = curve["pts"]
    flat = " ".join(f"{x:.2f} {y:.2f}" for x, y in (p[0], p[0], p[1], p[2], p[3], p[3]))
    samples = _sample(p)
    xs, ys = [s[0] for s in samples], [s[1] for s in samples]
    head = "HalfLeft" if curve["electrons"] == 1 else "Full"
    return (f'<curve id="{ids.next()}" BoundingBox="{min(xs):.2f} {min(ys):.2f} {max(xs):.2f} {max(ys):.2f}" '
            f'Z="{ids.next()}" CurvePoints="{flat}" FillType="None" LineWidth="{ACS_LINE_WIDTH}" '
            f'ArrowheadHead="{head}" ArrowheadType="Solid" HeadSize="1000" '
            f'ArrowheadCenterSize="875" ArrowheadWidth="250"/>')


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _draw(brief: dict, grounded: list[dict], width: float, gap_scale: float, bulge: float,
          numbers: bool, folds: list, states: list) -> _Drawing:
    rows, step_insts, notes = _arrange(brief, grounded, width, gap_scale, [f.structures if f else {} for f in folds],
                                       states)
    local_curves = _row_curves(brief, step_insts, rows, bulge, [s or f for s, f in zip(states, folds)])
    for row_index, row in enumerate(rows):
        for item in (item for item in row if item["t"] == "state"):
            item["box"] = _state_box(item, local_curves[row_index])

    # Row-local layout -> page coordinates: stack the rows, leaving room for the loops.
    title = brief.get("title")
    cursor = FIRST_ROW_TOP + (TITLE_ROOM if title else 0.0)
    offsets: list[float] = []
    for row_index, row in enumerate(rows):
        top, bottom = _row_extent(row)
        for curve in local_curves[row_index]:
            ys = [y for _, y in _sample(curve["pts"])]
            top, bottom = min(top, min(ys)), max(bottom, max(ys))
        offset = cursor - top
        offsets.append(offset)
        cursor = offset + bottom + ROW_GAP
        for item in row:
            if item["t"] == "frag":
                R._shift_atoms(item["inst"].frag.atoms, 0.0, offset)
                _boxed(item["inst"].frag)
            elif item["t"] == "state":
                item["lines"] = [tuple((x, y + offset) for x, y in line) for line in item["lines"]]
                left, upper, right, lower = item["box"]
                item["box"] = (left, upper + offset, right, lower + offset)
        for curve in local_curves[row_index]:
            curve["pts"] = [(x, y + offset) for x, y in curve["pts"]]

    curves = [c for row_index in range(len(rows)) for c in local_curves[row_index]]
    nodes: dict[int, list[str]] = {}  # node ids of each placed structure, in atom order

    def build(with_numbers: bool):
        def make(ids) -> str:
            parts: list[str] = []
            if title:
                xml, _ = R._build_text_element([str(title)], X0, FIRST_ROW_TOP - 4.0, ids, justification="Left",
                                               use_formatting=False)
                parts.append(xml)
            for row_index, row in enumerate(rows):
                y = offsets[row_index]
                for item in row:
                    if item["t"] == "frag":
                        inst, frag = item["inst"], item["inst"].frag
                        element, nodes[inst.uid] = figure_transition_state.fragment_element(frag, ids)
                        parts.append(ET.tostring(element, encoding="unicode"))
                        if frag.ref.label:
                            label, _ = R._build_label_element(frag.ref.label, frag.cx, frag.bbox[3] + 14.0, ids)
                            parts.append(label)
                    elif item["t"] == "state":
                        parts += _state_xml(item, nodes, ids)
                    elif item["t"] == "plus":
                        xml, _ = R._build_text_element(["+"], item["x"], y + 3.5, ids)
                        parts.append(xml)
                    else:
                        parts += _arrow_xml(item, y, ids)
            if with_numbers:
                for row in rows:
                    for item in row:
                        if item["t"] == "frag":
                            frag = item["inst"].frag
                            shape = getattr(frag, "shape", None)
                            for number, a in enumerate(frag.atoms[:shape.written] if shape else frag.atoms):
                                if a.get("in_label"):
                                    continue
                                xml, _ = R._build_text_element([str(number)], a["x"] + 4.0, a["y"] - 4.0, ids,
                                                               justification="Left", use_formatting=False,
                                                               font_size=7)
                                parts.append(xml)
            parts += [_curve_xml(c, ids) for c in curves]
            return "\n".join(parts)
        return make

    cdxml = R.render_with(build(numbers))
    clean = R.render_with(build(False)) if numbers else cdxml
    return _Drawing(cdxml=cdxml, lint_cdxml=clean, rows=rows, curves=curves, notes=notes)


def _state_box(item: dict, curves: list[dict]) -> tuple[float, float, float, float]:
    """The box of the bracket: round the structures, the lines between them and their arrows."""
    uids = {inst.uid for inst in item["insts"]}
    boxes = [inst.frag.bbox for inst in item["insts"]]
    boxes += [box for inst in item["insts"] for box in _ink(inst.frag).labels.values()]
    points = [p for line in item["lines"] for p in line]
    points += [p for curve in curves if curve["uids"] <= uids for p in _sample(curve["pts"])]
    points += [corner for box in boxes for corner in (box[:2], box[2:])]
    return _bounds(points, BRACKET_PAD)


def _state_xml(item: dict, nodes: dict, ids) -> list[str]:
    """The bonds being made and the bracket of a transition state."""
    state = item["state"]
    state.nodes = {atom: node for inst in item["insts"] for atom, node in zip(inst.frag.shape.model, nodes[inst.uid])}
    drawn = [straight_line(*line, "dashed", ids.next, line_width=ACS_LINE_WIDTH) for line in item["lines"]]
    captions = []
    if state.spec.get("bracket", True):
        graphics, captions = ts_bracket(item["box"], {"label": state.spec.get("label")}, ids.next)
        drawn += graphics
    elif state.spec.get("label"):
        left, _, right, bottom = item["box"]
        captions = [{"x": (left + right) / 2.0, "y": bottom + 9.0, "text": state.spec["label"], "align": "Center"}]
    parts = [ET.tostring(element, encoding="unicode") for element in drawn]
    for caption in captions:
        xml, _ = R._build_text_element([caption["text"]], caption["x"], caption["y"], ids,
                                       justification=caption["align"])
        parts.append(xml)
    return parts


def _arrow_xml(item: dict, y: float, ids) -> list[str]:
    parts: list[str] = []
    style = item["style"]
    xml, _ = R._build_arrow(item["tail"], y, item["head"], y, ids, kind=R._arrow_kind(style))
    parts.append(xml)
    middle = (item["tail"] + item["head"]) / 2.0
    if item["above"]:
        xml, _ = R._build_text_element(item["above"], middle, R.above_arrow_baseline(y, item["above"]), ids)
        parts.append(xml)
    if item["below"]:
        xml, _ = R._build_text_element(item["below"], middle, y + LAYOUT_BELOW_GAP + R._CAP_HEIGHT, ids)
        parts.append(xml)
    return parts


def _move_report(brief: dict, mols: dict[str, Any]) -> tuple[list[dict], list[str]]:
    report: list[dict] = []
    warnings: list[str] = []
    for number, step in enumerate(brief["steps"], 1):
        overfull = figure_electrons.overfull_atoms(step["moves"], mols)
        for index, move in enumerate(step["moves"], 1):
            checks = _move_checks(move, mols[move["from"]["species"]])
            checks += [f"{_describe({'species': species, 'atom': atom}, mols[species])} {problem}"
                       for species, atom, problem in overfull.get(index, ())]
            report.append({
                "step": number, "move": index,
                "from": _describe(move["from"], mols[move["from"]["species"]]),
                "to": _describe(move["to"], mols[move["to"]["species"]]),
                "electrons": move.get("electrons", 2),
                "checks": checks,
            })
            warnings += [f"Step {number} move {index}: {text}" for text in checks]
        if step["moves"] and figure_electrons.leads_elsewhere(step["moves"], mols, _as_ids(step["substrates"]),
                                            _as_ids(step["products"])):
            warnings.append(f"Step {number}: these arrows do not lead to the products drawn; the atoms would be "
                            "joined differently. Check the atom numbers of the moves against species[].atoms.")
    return report, warnings


def draw_mechanism(brief: dict, output_path: str | None, render: bool) -> dict:
    """Draw a mechanism; called by draw_figure for ``kind: mechanism``."""
    errors = _validate(brief)
    if errors:
        return figure_draw._failure(errors, kind="mechanism")
    grounded, errors = figure_draw._ground(brief["species"])
    if errors:
        return figure_draw._failure(errors, kind="mechanism")
    mols = {g["id"]: mol_with_written_hydrogens(g["smiles"]) for g in grounded}
    for step in brief["steps"]:
        step.setdefault("moves", [])
    errors = _index_errors(brief, mols)
    if errors:
        return figure_draw._failure(errors, kind="mechanism")
    smiles = {g["id"]: g["smiles"] for g in grounded}
    states: list[Any] = []
    for number, step in enumerate(brief["steps"], 1):
        try:
            states.append(figure_transition_state.build(step, smiles) if step.get("transition_state") else None)
        except ShapeError as exc:
            errors.append(f"Step {number} transition_state: {exc}.")
    if errors:
        return figure_draw._failure(errors, kind="mechanism")
    for step, state in zip(brief["steps"], states):
        if state:
            _with_room_for_arrows(step, state)

    balance, warnings, notes = figure_draw._check_balance(brief, smiles)
    moves, move_warnings = _move_report(brief, mols)
    warnings += move_warnings + figure_house.text_warnings(brief)
    warnings += [f"Species {ident}: {note}" for ident, text in smiles.items()
                 if (note := undrawn_groups_warning(Chem.MolFromSmiles(text)))]
    used = {i for step in brief["steps"] for side in ("substrates", "products") for i in _as_ids(step[side])}
    for item in grounded:
        if item["id"] not in used:
            notes.append(f"species {item['id']} is not used in any step, so it is not drawn.")
    numbers = bool(brief.get("show_atom_numbers"))
    if numbers:
        warnings.append("The atom numbers are drawn so the moves can be checked; "
                        "remove show_atom_numbers for the final figure.")

    folds: list[Any] = []
    for number, (step, state) in enumerate(zip(brief["steps"], states), 1):
        found = None if state else figure_pericyclic.reacting_ring(step, smiles)
        folds.append(figure_pericyclic.folded_substrates(found, smiles) if found else None)
        if found and not folds[-1]:
            warnings.append(f"Step {number}: its arrows close a ring of {len(found.ring)} atoms, but no flat drawing "
                            "folds the substrates round it without distorting them, so they are drawn unfolded."
                            + (" A transition_state draws the step in perspective." if len(found.ring) == 6 else ""))

    requested_width = float(brief.get("max_width") or figure_draw.DEFAULT_MAX_WIDTH)
    # Laid out at ACS geometry; the style preset rescales the saved file afterwards.
    slug, scale = figure_draw.brief_style(brief)
    budget = requested_width / scale
    width, gap_scale, bulge = budget, 1.0, 1.0
    try:
        drawing = _draw(brief, grounded, width, gap_scale, bulge, numbers, folds, states)
        issues = figure_lint.lint_cdxml(drawing.lint_cdxml, max_width=budget)
        crossings = _crossings(drawing.curves)
        relayout = None
        if issues or crossings:
            first = {"issues": issues, "crossings": crossings}
            new_width, new_gap, changed, *_ = figure_draw._relayout(issues, width, gap_scale)
            if crossings:
                if new_gap == gap_scale:
                    new_gap = round(gap_scale * figure_draw.RELAYOUT_GAP_SCALE, 2)
                    changed.append(f"widened the gaps between structures by x{figure_draw.RELAYOUT_GAP_SCALE:g}")
                bulge = RELAYOUT_BULGE
                changed.append(f"raised the arrow loops by x{RELAYOUT_BULGE:g}")
            if changed:
                drawing = _draw(brief, grounded, new_width, new_gap, bulge, numbers, folds, states)
                issues = figure_lint.lint_cdxml(drawing.lint_cdxml, max_width=budget)
                crossings = _crossings(drawing.curves)
                relayout = {"changed": changed, "first_issues": first["issues"],
                            "first_crossings": first["crossings"]}
    except Exception as exc:
        return figure_draw._failure([f"The layout failed: {exc}"], kind="mechanism", warnings=warnings)

    house = figure_draw.brief_house(brief)
    final = figure_draw.styled(drawing.cdxml, slug)
    house_applied: list[str] = []
    house_skipped = ["the reaction-scheme conventions (labels, yields, abbreviations) apply to schemes only"]
    if house is not None:
        final, house_applied, _ = figure_house.apply_measured_geometry(final, house, slug)
        final, applied, more = figure_house.apply_figure_type_conventions(final, house, "mechanism", slug)
        house_applied += applied
        house_skipped += more
    try:
        target = artifact_safety.resolve_destination(
            source=None, output_path=output_path, tag="figure", suffix=".cdxml")
        with artifact_safety.staging_file(target) as stage:
            stage.write_text(str(final), encoding="utf-8", newline="")
            artifact_safety.publish_file(stage, target)
    except ValueError as exc:  # includes OutputExistsError
        return figure_draw._failure([str(exc)], kind="mechanism", warnings=warnings)

    notes += drawing.notes
    for issue in issues:
        warnings.append(f"Layout check: {issue['message']}")
    for crossing in crossings:
        advice = ("the structure leaves no free side there, so draw this step with explicit coordinates "
                  "(cdx.py scientific mechanism) or move the arrow in ChemDraw" if crossing["within_one_structure"]
                  else "reorder the substrates so that the reacting ones are neighbours")
        warnings.append(f"Step {crossing['step']} move {crossing['move']}: the arrow passes through "
                        f"{crossing['with']}; {advice}.")
    readback = figure_draw._readback(target, grounded, used, getattr(drawing.cdxml, "chemistry_validation", None))
    if readback["status"] != "matched":
        warnings.append(f"The saved file does not match the brief: missing {readback['missing']}, "
                        f"{readback['unexpected']} unexpected structure(s).")
    if readback["fragment_roundtrip"] != "preserved":
        warnings.append(f"Per-structure round-trip is {readback['fragment_roundtrip']}: "
                        "a structure may have changed while drawing.")
    shapes, shapes_agree = [], True
    if any(states):
        root = ET.parse(str(target)).getroot()
        for number, state in enumerate(states, 1):
            if state:
                entry, found, agrees = figure_transition_state.report(state, number, root)
                shapes.append(entry)
                warnings += found
                shapes_agree &= agrees
    notes.append("The curved arrows are drawn exactly as listed in moves; the tool checks lone pairs, full "
                 "shells and atom balance but does not decide whether the mechanism is chemically right.")

    native: dict[str, Any]
    produced = [target]
    if not render:
        native = {"status": "not_run", "reason": "native rendering was not requested"}
        notes.append("The drawing has not been rendered natively; look at a render before treating it as final.")
    else:
        png = figure_draw._png_destination(target)
        try:
            figure_draw._render_png(str(target), str(png))
            native = {"status": "rendered", "png_path": str(png)}
            produced.append(png)
        except Exception as exc:
            native = {"status": "not_run", "reason": str(exc)}
            notes.append("Native rendering did not run, so the drawing is an unrendered draft.")

    species = []
    for g in grounded:
        entry = {k: g[k] for k in ("id", "label", "name", "smiles", "source")}
        entry["atoms"] = ", ".join(f"{a.GetIdx()} {a.GetSymbol()}" for a in mols[g["id"]].GetAtoms())
        species.append(entry)
    report = {
        "ok": True,
        "operation": "draw_figure",
        "kind": "mechanism",
        "output_path": str(target),
        "species": species,
        "steps": balance,
        "balanced": figure_draw.balance_verdict(balance),
        "moves": moves,
        **({"transition_states": shapes} if shapes else {}),
        "arrows": {"count": len(drawing.curves), "crossings": crossings, "relayout": relayout},
        "style": figure_draw.style_report(slug, house, house_applied, house_skipped),
        "lint": {"issues": issues, "relayout": relayout, "max_width": requested_width},
        "readback": readback,
        "native": native,
        "checks_passed": (not issues and not crossings and readback["status"] == "matched"
                          and readback["fragment_roundtrip"] == "preserved" and shapes_agree),
        "notes": notes,
        "warnings": warnings,
    }
    drawn = [item["inst"].species for row in drawing.rows for item in row if item["t"] == "frag"]
    in_drawing_order = sorted(grounded, key=lambda g: drawn.index(g["id"]) if g["id"] in drawn else len(drawn))
    return figure_draw.finish_figure(report, in_drawing_order, produced)


__all__ = ["MECH_KEYS", "draw_mechanism"]
