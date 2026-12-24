"""Pick, among several 2D depictions of a molecule, the one that reads best.

ChemDraw's Clean Up Structure is disabled for a document opened through COM,
so the toolkit settles a depiction itself before any layout. Each candidate
carries the penalty of its skeleton (:mod:`..depiction_geometry`). It is tried
turned by multiples of 60 degrees (rings keep their look), with or without a
mirror flip, and after flipping side chains over their single bonds (as a
chemist turns a carbamate so its C=O points away) or swinging a ligand a little
about its metal, until no label runs into another label or a bond. Bonds are
wedged afterwards from the final coordinates and the chiral tags, and every
candidate must read back as the same molecule, so double bonds keep E/Z. The
smallest penalty wins, a label clash counting ``CLASH``; the depiction as it came
wins every tie, and of equal candidates one that does not make the drawing bigger
comes first.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from itertools import chain
from typing import Callable, Iterable, Optional, Sequence

from ..cdxml_utils import label_boxes, label_issues
from ..chemistry_semantics import is_metal

ANGLES = (0, 60, 120, 180, 240, 300)
SWINGS = (-12, 12, -24, 24)
TURNS = (-30, 30, -60, 60)
CLASH = 4.0  # penalty of one label drawn into another label or a bond
CROSSED = 2.5  # a drawing with a larger penalty has bonds or labels across each other
GAIN = 0.5   # a move has to take this much off the penalty
GOOD = 3.0   # a drawing without clashes and with a smaller penalty is not worth a costlier search
MOVES = 3    # side chains moved in one drawing


@dataclass
class Candidate:
    """Another layout of the molecule, the penalty of its skeleton, and what of it no turned group can take off."""
    name: str
    mol: object
    penalty: float
    rings: float = 0.0


def _measure(xml: Optional[str]) -> tuple[int, float, float]:
    """Label clashes, width and height of one fragment; nothing to count without a drawing."""
    if xml is None:
        return 0, 0.0, 0.0
    fragment = ET.fromstring(xml)
    boxes = [box for _, box in label_boxes(fragment, glyph=True)]
    boxes += [(x, y, x, y) for x, y in (map(float, n.get("p").split()[:2]) for n in fragment.iter("n") if n.get("p"))]
    return (len(label_issues(fragment)),
            max(b[2] for b in boxes) - min(b[0] for b in boxes),
            max(b[3] for b in boxes) - min(b[1] for b in boxes))


def _turned(mol, angle: int, mirror: bool, atoms: Optional[Sequence[int]] = None, centre=None):
    """A copy of ``mol``, or of some of its atoms, mirrored (if asked) and turned about its centre."""
    from rdkit import Chem
    from rdkit.Geometry import Point3D

    trial = Chem.Mol(mol)
    conf = trial.GetConformer()
    xy = _xy(mol)
    cx, cy = centre or ((min(p[0] for p in xy) + max(p[0] for p in xy)) / 2.0,
                        (min(p[1] for p in xy) + max(p[1] for p in xy)) / 2.0)
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for i in range(len(xy)) if atoms is None else atoms:
        x, y = xy[i]
        dx, dy = (cx - x if mirror else x - cx), y - cy
        conf.SetAtomPosition(i, Point3D(cx + dx * cos - dy * sin, cy + dx * sin + dy * cos, 0.0))
    return trial


def _xy(mol) -> list[tuple[float, float]]:
    conf = mol.GetConformer()
    return [(conf.GetAtomPosition(i).x, conf.GetAtomPosition(i).y) for i in range(mol.GetNumAtoms())]


def _branch(mol, a: int, b: int) -> list[int]:
    """The atoms on b's side of the acyclic bond a-b."""
    side, todo = {b}, [b]
    while todo:
        for nb in mol.GetAtomWithIdx(todo.pop()).GetNeighbors():
            if nb.GetIdx() != a and nb.GetIdx() not in side:
                side.add(nb.GetIdx())
                todo.append(nb.GetIdx())
    return sorted(side)


def _side_chains(mol) -> list[tuple[int, int, list[int]]]:
    """(a, b, atoms) for every acyclic single bond a-b: the atoms on b's side, the smaller one."""
    from rdkit import Chem

    out = []
    for bond in mol.GetBonds():
        if bond.IsInRing() or bond.GetBondType() != Chem.BondType.SINGLE:
            continue
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if mol.GetAtomWithIdx(a).GetDegree() < 2 or mol.GetAtomWithIdx(b).GetDegree() < 2:
            continue  # flipping a lone end atom over its own bond moves nothing
        side = _branch(mol, a, b)
        if 2 * len(side) > mol.GetNumAtoms():
            a, b = b, a
            side = sorted(set(range(mol.GetNumAtoms())) - set(side))
        out.append((a, b, side))
    return out


def _swung(mol):
    """Copies of ``mol`` with one ligand turned a little about its metal, whose bond angles are free."""
    for bond in mol.GetBonds():
        for metal, other in ((bond.GetBeginAtom(), bond.GetEndAtom()), (bond.GetEndAtom(), bond.GetBeginAtom())):
            if is_metal(metal) and not bond.IsInRing() and metal.GetDegree() > 2:
                atoms = _branch(mol, metal.GetIdx(), other.GetIdx())
                for angle in SWINGS:
                    yield _turned(mol, angle, False, atoms, _xy(mol)[metal.GetIdx()])


def _flipped(mol, a: int, b: int, atoms: list[int]):
    """A copy of ``mol`` with ``atoms`` reflected across the line through atoms a and b."""
    from rdkit import Chem
    from rdkit.Geometry import Point3D

    trial = Chem.Mol(mol)
    conf = trial.GetConformer()
    xy = _xy(mol)
    (ax, ay), (bx, by) = xy[a], xy[b]
    ux, uy = bx - ax, by - ay
    norm = ux * ux + uy * uy
    for i in atoms:
        px, py = xy[i][0] - ax, xy[i][1] - ay
        k = 2 * (px * ux + py * uy) / norm
        conf.SetAtomPosition(i, Point3D(ax + k * ux - px, ay + k * uy - py, 0.0))
    return trial


def _bent(mol):
    """Copies of ``mol`` with one side chain turned about the atom that bears it, as an aryl group on P in BINAP is."""
    for a, _, atoms in _side_chains(mol):
        for angle in TURNS:
            yield _turned(mol, angle, False, atoms, _xy(mol)[a])


def _untangled(mol, clashes: int, count: Callable[[object], Optional[int]],
               penalty: Callable[[object], float], rounds: int = MOVES, bend: bool = False):
    """``mol`` with side chains flipped or ligands swung, one at a time, while that makes the drawing clearer.

    With ``bend`` side chains are also turned away from their usual angle.

    Returns the molecule, the number of moves and what they took off the penalty of the skeleton.
    """
    current, moves, first = mol, 0, penalty(mol)
    skeleton, score = first, first + CLASH * clashes
    for _ in range(rounds * 2 if bend else rounds):
        best = None
        for trial in chain((_flipped(current, *found) for found in _side_chains(current)), _swung(current),
                           _bent(current) if bend else ()):
            rated = penalty(trial)
            if rated >= (score if best is None else best[0]) - GAIN:  # not better even without a clash
                continue
            found = count(trial)
            if found is not None and rated + CLASH * found < (score if best is None else best[0]) - GAIN:
                best = (rated + CLASH * found, rated, trial)
        if best is None:
            break
        score, skeleton, current = best
        moves += 1
    return current, moves, first - skeleton


def choose(mol, draw: Callable[[object], Optional[str]], penalty: Callable[[object], float],
           more: Callable[[bool], Iterable[list[Candidate]]], tolerance: float) -> Optional[str]:
    """Replace ``mol``'s 2D conformer in place by the best candidate.

    ``draw`` turns a molecule with coordinates into fragment XML and raises when
    the drawing is no longer the molecule; ``penalty`` rates its skeleton;
    ``more(uneven)`` yields lists of other layouts, the simple ones first, asked
    for only when the one given has clashing labels, cannot be drawn, or has a
    skeleton penalty above ``tolerance`` (``uneven``). A further list is asked
    for only while no drawing without clashes and with a penalty up to ``GOOD``
    is known. Returns the change made ("rotate 60",
    "coordgen + move 1 side chain(s)"), or None. Raises what ``draw`` raised
    first when no candidate can be drawn.
    """
    first_error: Optional[Exception] = None

    def count(trial) -> Optional[int]:
        nonlocal first_error
        try:
            return _measure(draw(trial))[0]
        except Exception as exc:  # includes a candidate that no longer reads back as the molecule
            first_error = first_error or exc
            return None

    own, own_clashes = penalty(mol), count(mol)
    uneven = own > tolerance or own_clashes is None
    if own_clashes == 0 and not uneven:
        return None
    width = height = None
    best, best_score, best_name, order, clear = None, None, None, 0, False
    if own_clashes is not None:
        _, width, height = _measure(draw(mol))
        best, best_score, clear = mol, (own + CLASH * own_clashes, 0, 0), not own_clashes

    def consider(depiction: Candidate, start: int, bend: bool = False) -> None:
        nonlocal best, best_score, best_name, order, clear, width, height
        variants = [(depiction.mol, 0, depiction.penalty)]
        if start or depiction.penalty > tolerance:
            untangled, flips, gain = _untangled(depiction.mol, start, count, penalty, bend=bend)
            if flips:
                variants.append((untangled, flips, depiction.penalty - gain))
        for base, flips, skeleton in sorted(variants, key=lambda v: v[2]):
            for mirror in (False, True):
                for angle in ANGLES:
                    order += 1
                    if base is mol and not mirror and not angle:
                        continue
                    trial = _turned(base, angle, mirror)
                    try:
                        found, w, h = _measure(draw(trial))
                    except Exception:
                        continue
                    if width is None:
                        width, height = w, h
                    # A turn that makes the structure bigger can push it into its neighbours.
                    score = (skeleton + CLASH * found, int(w > width + 1.0 or h > height + 1.0), order)
                    if best_score is None or score < best_score:
                        best, best_score, clear = trial, score, not found
                        best_name = " + ".join(filter(None, (
                            depiction.name, f"move {flips} side chain(s)" if flips else "",
                            "mirror" if mirror else "", f"rotate {angle}" if angle else "")))
                    if not found and not score[1]:
                        return
            if best_score is not None and best_score[0] <= skeleton:
                return

    known = [(Candidate("", mol, own), own_clashes)] if own_clashes is not None else []
    every = list(known)
    if not uneven:
        consider(*known.pop())
    if uneven or best_score[0] >= own + CLASH:
        def search(hopeful: bool) -> None:
            """Rate the ``known`` layouts, or of these only the ones that can still become good."""
            nonlocal known
            later = []
            # A turn often parts the labels of a simple layout. Among the others those without clashes come first;
            # one whose labels have to be moved is then seldom worth the search.
            weight = 0.0 if hopeful else CLASH
            for depiction, clashes in sorted(known, key=lambda c: round(c[0].penalty + weight * c[1], 3)):
                if hopeful and (depiction.rings > GOOD or clashes > MOVES):
                    later.append((depiction, clashes))
                elif best_score is None or depiction.penalty < best_score[0] - (GAIN if clashes else 0.0):
                    consider(depiction, clashes)
            known = later

        for layouts in more(uneven):
            limit = math.inf if best_score is None else best_score[0]
            counted = [(c, count(c.mol)) for c in layouts if c.penalty < limit]
            fresh = [c for c in counted if c[1] is not None]
            known += fresh
            every += fresh
            search(hopeful=True)
            if clear and best_score[0] <= GOOD:
                known = []
                break
        search(hopeful=False)
        # A side chain turned away from its usual angle is a last resort: it costs a search of its own.
        for depiction, clashes in sorted(every, key=lambda c: c[0].penalty):
            if best_score is not None and best_score[0] <= CROSSED:
                break
            consider(depiction, clashes, bend=True)
    if best is None:
        raise first_error
    if best is mol:
        return None
    conf, conf_best = mol.GetConformer(), best.GetConformer()
    for i in range(mol.GetNumAtoms()):
        conf.SetAtomPosition(i, conf_best.GetAtomPosition(i))
    return best_name
