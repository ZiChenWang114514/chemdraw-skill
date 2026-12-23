"""Turn or flip a fresh 2D depiction whose labels or unconnected parts run into each other.

ChemDraw's Clean Up Structure is disabled for a document opened through COM,
so the toolkit picks an orientation itself before any layout: every candidate
is the depiction turned by a multiple of 60 degrees (rings keep their look),
with or without a mirror flip, and the same after flipping side chains over
their single bonds (as a chemist turns a carbamate so its C=O points away) or swinging a ligand a little about its metal.
When none is clear, the same is tried on other depictions of the molecule
(for example one that is not straightened, or CoordGen). Bonds are wedged
afterwards from the final coordinates and the chiral tags, and every
candidate must read back as the same molecule, so double bonds keep E/Z. A
side-chain flip may not put atoms on top of each other or cross bonds. The candidate
with the fewest clashes wins; the depiction as it came wins every tie, and of
equal candidates one that does not make the drawing bigger comes first.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from itertools import chain
from typing import Callable, Optional, Sequence

from ..cdxml_utils import crossing_issues, label_boxes, label_issues
from ..chemistry_semantics import is_metal

ANGLES = (0, 60, 120, 180, 240, 300)
SWINGS = (-12, 12, -24, 24)


def _measure(xml: str) -> tuple[int, float, float]:
    """Clashes (labels, and parts drawn across each other), width and height of one fragment."""
    fragment = ET.fromstring(xml)
    boxes = [box for _, box in label_boxes(fragment, glyph=True)]
    boxes += [(x, y, x, y) for x, y in (map(float, n.get("p").split()[:2]) for n in fragment.iter("n") if n.get("p"))]
    overlaps = sum(i["crossings"] + i["stacked_atoms"] + i["same_line"] for i in crossing_issues(fragment))
    return (len(label_issues(fragment)) + overlaps,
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


def _sound(mol) -> bool:
    """No two atoms closer than half a bond and no two bonds crossing."""
    xy = _xy(mol)
    pairs = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()]
    if not pairs:
        return True
    lengths = sorted(math.dist(xy[i], xy[j]) for i, j in pairs)
    near = 0.5 * lengths[len(lengths) // 2]
    if any(math.dist(xy[i], xy[j]) < near for i in range(len(xy)) for j in range(i + 1, len(xy))):
        return False

    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    for k, (i, j) in enumerate(pairs):
        for m, n in pairs[k + 1:]:
            if {i, j} & {m, n}:
                continue
            if (cross(xy[i], xy[j], xy[m]) * cross(xy[i], xy[j], xy[n]) < 0
                    and cross(xy[m], xy[n], xy[i]) * cross(xy[m], xy[n], xy[j]) < 0):
                return False
    return True


def _untangled(mol, clashes: int, count: Callable[[object], Optional[int]], rounds: int = 3):
    """``mol`` with side chains flipped or ligands swung, one at a time, while that removes clashes."""
    current, flips = mol, 0
    for _ in range(rounds):
        best = None
        for trial in chain((_flipped(current, *found) for found in _side_chains(current)), _swung(current)):
            found = count(trial) if _sound(trial) else None
            if found is not None and found < clashes and (best is None or found < best[0]):
                best = (found, trial)
        if best is None:
            break
        clashes, current = best
        flips += 1
        if not clashes:
            break
    return current, flips


def declash(mol, draw: Callable[[object], str],
            alternatives: Sequence[tuple[str, Callable[[object], None]]] = ()) -> Optional[str]:
    """Reorient ``mol``'s 2D conformer in place when its labels clash.

    ``draw`` turns a molecule with coordinates into fragment XML;
    ``alternatives`` are named ways to lay the molecule out afresh, tried in
    order when no turn of the given depiction is clear. Returns the change made
    ("rotate 60", "move 1 side chain(s) + rotate 120"), or None.
    """
    from rdkit import Chem

    if mol.GetNumAtoms() < 2 or not mol.GetNumConformers():
        return None
    try:
        clashes, width, height = _measure(draw(mol))
    except Exception:
        return None
    if not clashes:
        return None

    def depictions():
        yield "", mol
        for name, layout in alternatives:
            fresh = Chem.Mol(mol)
            try:
                layout(fresh)
            except Exception:
                continue
            yield name, fresh

    def count(trial) -> Optional[int]:
        try:
            return _measure(draw(trial))[0]
        except Exception:  # includes a candidate that no longer reads back as the molecule
            return None

    best, best_score, best_name, order = None, None, None, 0
    for prefix, depiction in depictions():
        start = clashes if depiction is mol else count(depiction)
        variants = [(depiction, 0)]
        if start:
            untangled, flips = _untangled(depiction, start, count)
            if flips:
                variants.append((untangled, flips))
        for base, flips in variants:
            for mirror in (False, True):
                for angle in ANGLES:
                    if base is mol and not mirror and not angle:
                        continue
                    order += 1
                    trial = _turned(base, angle, mirror)
                    try:
                        found, w, h = _measure(draw(trial))
                    except Exception:
                        continue
                    if found >= clashes:
                        continue
                    # A turn that makes the structure bigger can push it into its neighbours.
                    score = (found, int(w > width + 1.0 or h > height + 1.0), order)
                    if best_score is None or score < best_score:
                        best, best_score = trial, score
                        best_name = " + ".join(filter(None, (
                            prefix, f"move {flips} side chain(s)" if flips else "",
                            "mirror" if mirror else "", f"rotate {angle}" if angle else "")))
            if best_score is not None and best_score[0] == 0:
                break
        if best_score is not None and best_score[0] == 0:
            break
    if best is None:
        return None
    conf, conf_best = mol.GetConformer(), best.GetConformer()
    for i in range(mol.GetNumAtoms()):
        conf.SetAtomPosition(i, conf_best.GetAtomPosition(i))
    return best_name
