"""How much of each bond shows between the labels at its ends, and longer bonds where too little does."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..chemistry_semantics import NONMETALS
from ..cdxml_utils import label_boxes, label_issues, pad_box

LABEL_MARGIN = 2.0         # white space ChemDraw keeps between a label and its bonds
MIN_VISIBLE_BOND = 7.0     # shorter lines between two labels are lengthened
ROUNDS = 3                 # a bond with no room at first may have it once its neighbours are longer


@dataclass
class Ink:
    """What one placed structure draws: atom positions, label boxes and the visible part of each bond."""
    atoms: list
    labels: dict
    bonds: dict


def leaves(box: Any, point: Any, direction: Any) -> float:
    """How far from ``point`` a ray leaves ``box``; 0 when it starts outside."""
    if box is None or not (box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]):
        return 0.0
    reach = [((box[2] if d > 0 else box[0]) - at if axis == 0 else (box[3] if d > 0 else box[1]) - at) / d
             for axis, (at, d) in enumerate(zip(point, direction)) if abs(d) > 1e-9]
    return min(reach)


def ink(atoms: List[Dict], element: ET.Element, nodes: List[str]) -> Ink:
    """The ink of the ``<fragment>`` written for ``atoms``; ``nodes`` holds the node id of each atom."""
    number = {node: i for i, node in enumerate(nodes)}
    at = [(a["x"], a["y"]) for a in atoms]
    labels = {number[node.get("id")]: box for node, box in label_boxes(element, glyph=True) if node.get("id") in number}
    hidden = {i: pad_box(box, LABEL_MARGIN) for i, box in labels.items()}
    bonds = {}
    for bond in element.findall("b"):
        if bond.get("B") not in number or bond.get("E") not in number:
            continue  # the bond to the centre of an eta-n ligand
        i, j = sorted((number[bond.get("B")], number[bond.get("E")]))
        a, b = at[i], at[j]
        length = math.dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        first, last = leaves(hidden.get(i), a, (ux, uy)), leaves(hidden.get(j), b, (-ux, -uy))
        bonds[i, j] = ((a[0] + ux * first, a[1] + uy * first), (b[0] - ux * last, b[1] - uy * last),
                       math.dist(a, b) - first - last)
    return Ink(at, labels, bonds)


def lengthen_hidden_bonds(atoms: List[Dict], build: Callable[[], Tuple[ET.Element, List[str]]],
                          at_metals_only: bool = False) -> bool:
    """Pull apart atoms whose labels cover most of the bond between them, as in O-Mg-Br; whether any moved.

    ``build`` writes the fragment of ``atoms`` as they stand. A bond that would push its atoms into another
    part of the structure keeps its length, and so does one in a ring.
    """
    rounds = 0
    while rounds < ROUNDS and _one_round(atoms, build, at_metals_only):
        rounds += 1
    return rounds > 0


def _one_round(atoms: List[Dict], build: Callable[[], Tuple[ET.Element, List[str]]], at_metals_only: bool) -> bool:
    def metal(i: int) -> bool:
        return int(atoms[i].get("atomic_number") or 6) not in NONMETALS

    element, nodes = build()
    centred = any(n.get("NodeType") == "MultiAttachment" for n in element.findall("n"))
    neighbours: Dict[int, set] = {i: set() for i in range(len(atoms))}
    drawn, changed = ink(atoms, element, nodes).bonds, False
    clashes: Optional[int] = None
    for i, j in drawn:
        neighbours[i].add(j)
        neighbours[j].add(i)
    for (i, j), (_, _, visible) in drawn.items():
        if visible >= MIN_VISIBLE_BOND - 0.01 or at_metals_only and not (metal(i) or metal(j)):
            continue
        if metal(j) and not metal(i):
            i, j = j, i  # the metal stays in the middle of its other ligands
        side, waiting = {j}, [j]
        while waiting:
            here = waiting.pop()
            for atom in neighbours[here] - side - ({i} if here == j else set()):
                side.add(atom)
                waiting.append(atom)
        if i in side or centred and len(side) > 1:  # rings through the centre of a ligand are not in the bonds
            continue
        clashes = len(label_issues(build()[0])) if clashes is None else clashes
        dx, dy = atoms[j]["x"] - atoms[i]["x"], atoms[j]["y"] - atoms[i]["y"]
        more = (MIN_VISIBLE_BOND - visible) / (math.hypot(dx, dy) or 1.0)
        before = [(atoms[k]["x"], atoms[k]["y"]) for k in side]
        for k in side:
            atoms[k]["x"] += dx * more
            atoms[k]["y"] += dy * more
        after = len(label_issues(build()[0]))
        if after > clashes:
            for k, (x, y) in zip(side, before):
                atoms[k]["x"], atoms[k]["y"] = x, y
        else:
            clashes, changed = after, True
    return changed


__all__ = ["Ink", "LABEL_MARGIN", "MIN_VISIBLE_BOND", "ink", "leaves", "lengthen_hidden_bonds"]
