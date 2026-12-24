"""Flat coordinates for sandwich complexes: rings in perspective above and below the metal.

The first ring's substituent points right and the second's left. When both rings carry donors
to one further metal (dppf on palladium) they point the same way and the chelate closes there.
Everything else hangs from those atoms in RDKit's own depiction, turned into the free direction.
Distances are in RDKit's depiction unit (a bond is 1.5).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdDepictor

from ..depiction_geometry import Skeleton
from .depiction import positions

Point = Tuple[float, float]
BOND = 1.5
SQUASH = 0.55       # height of a ring seen at an angle, as a fraction of its width
RING_HEIGHT = 2.4   # metal to ring centre
LIGAND_BOND = 2.2   # metal to any other ligand; the metal's label hides much of a normal bond
CHELATE_DONOR = (2.4, 0.95)  # from a ring atom to its donor: across, towards the metal's level
CHELATE_METAL = 1.6          # from the donors to the second metal, across


def _ordered_ring(mol: Any, atoms: Sequence[int]) -> List[int]:
    for ring in mol.GetRingInfo().AtomRings():
        if set(ring) == set(atoms):
            return list(ring)
    raise ValueError("hapto atoms are not one ring")


def _outside(mol: Any, ring: Sequence[int], metal: int) -> Dict[int, int]:
    """Ring atom -> the substituent atom on it."""
    return {i: n.GetIdx() for i in ring for n in mol.GetAtomWithIdx(i).GetNeighbors()
            if n.GetIdx() not in ring and n.GetIdx() != metal}


def _chelate(mol: Any, outsides: List[Dict[int, int]]) -> Optional[Tuple[int, int, int]]:
    """(donor on ring 1, donor on ring 2, the atom both are bonded to), when there is one."""
    if len(outsides) != 2:
        return None
    for first in outsides[0].values():
        for second in outsides[1].values():
            shared = {n.GetIdx() for n in mol.GetAtomWithIdx(first).GetNeighbors()} \
                & {n.GetIdx() for n in mol.GetAtomWithIdx(second).GetNeighbors()}
            if first != second and len(shared) == 1:
                return first, second, shared.pop()
    return None


def _place_ring(mol: Any, ring: List[int], substituted: Sequence[int], centre: Point, side: int,
                xy: Dict[int, Point]) -> None:
    """Turn the ring so that substituents stand on ``side`` and a charged atom at the lone corner.

    The corner that stands alone points away from the metal, where a label there is clear of the bond.
    """
    away = 1 if centre[1] > 0 else -1
    radius = BOND / (2 * math.sin(math.pi / len(ring)))
    # A five-membered ring has a corner on top, an arene one at either side.
    turns = [(math.pi / 2 if len(ring) % 2 else 0.0) + 2 * math.pi * k / len(ring) for k in range(len(ring))]
    corners = [(math.cos(turn), math.sin(turn)) for turn in turns]
    best = None
    for order in (ring, ring[::-1]):
        for turn in range(len(ring)):
            at = {atom: corners[(k + turn) % len(ring)] for k, atom in enumerate(order)}
            cost = sum(0.1 * abs(at[a][1]) - side * at[a][0] for a in substituted)
            cost -= 0.2 * sum(at[a][1] for a in ring if mol.GetAtomWithIdx(a).GetFormalCharge())
            if best is None or cost < best[0] - 1e-6:
                best = (cost, at)
    for atom, (x, y) in best[1].items():
        xy[atom] = (centre[0] + radius * x, centre[1] + away * radius * y * SQUASH)


def branch_atoms(mol: Any, start: int, stop: int) -> List[int]:
    found, todo = {start}, [start]
    while todo:
        for n in mol.GetAtomWithIdx(todo.pop()).GetNeighbors():
            if n.GetIdx() != stop and n.GetIdx() not in found:
                found.add(n.GetIdx())
                todo.append(n.GetIdx())
    return sorted(found)


def depict(mol: Any, atoms: Sequence[int]) -> Dict[int, Point]:
    """RDKit's own depiction of a part of the molecule, forked ends turned away from what they come close to."""
    keep = set(atoms)
    part = Chem.RWMol(mol)
    for i in range(mol.GetNumAtoms() - 1, -1, -1):
        if i not in keep:
            part.RemoveAtom(i)
    piece = part.GetMol()
    piece.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(piece)
    rdDepictor.Compute2DCoords(piece)
    xy = _forks_turned(piece, positions(piece))
    return {old: tuple(point) for old, point in zip(sorted(keep), xy.tolist())}


def _forks_turned(piece: Any, xy: np.ndarray) -> np.ndarray:
    """``xy`` with each isopropyl-like end that comes close to a bond turned by 30 degrees, where that helps."""
    skeleton = Skeleton.of(piece)
    found = skeleton.touching(xy)
    for atom in piece.GetAtoms() if found else ():
        ends = [n.GetIdx() for n in atom.GetNeighbors() if n.GetDegree() == 1]
        if len(ends) != 2 or atom.GetDegree() != 3:
            continue
        for turn in (math.radians(30), math.radians(-30)):
            trial, at = xy.copy(), xy[atom.GetIdx()]
            cos, sin = math.cos(turn), math.sin(turn)
            trial[ends] = (xy[ends] - at) @ np.array([[cos, sin], [-sin, cos]]) + at
            count = skeleton.touching(trial)
            if count < found:
                xy, found = trial, count
                break
    return xy


def hang(mol: Any, anchor: int, first: int, direction: float, xy: Dict[int, Point], length: float = BOND) -> None:
    """Place the branch that starts at ``first``, its bond from ``anchor`` pointing along ``direction``."""
    branch = branch_atoms(mol, first, anchor)
    if any(i in xy for i in branch):
        raise ValueError("a branch closes a ring through the metal")
    at = depict(mol, [anchor, *branch])
    (ax, ay), (bx, by) = at[anchor], at[first]
    turn = direction - math.atan2(by - ay, bx - ax)
    cos, sin = math.cos(turn), math.sin(turn)
    longer = length - math.hypot(bx - ax, by - ay)
    ox, oy = xy[anchor][0] + longer * math.cos(direction), xy[anchor][1] + longer * math.sin(direction)
    for i in branch:
        dx, dy = at[i][0] - ax, at[i][1] - ay
        xy[i] = (ox + dx * cos - dy * sin, oy + dx * sin + dy * cos)


def _hang_all(mol: Any, anchor: int, xy: Dict[int, Point], directions: Optional[List[float]] = None,
              length: float = BOND) -> None:
    """Hang every branch still missing from ``anchor``, by default spread over its widest free angle."""
    todo = [n.GetIdx() for n in mol.GetAtomWithIdx(anchor).GetNeighbors() if n.GetIdx() not in xy]
    if not todo:
        return
    if directions is None or len(directions) != len(todo):
        x, y = xy[anchor]
        taken = [math.atan2(xy[n.GetIdx()][1] - y, xy[n.GetIdx()][0] - x)
                 for n in mol.GetAtomWithIdx(anchor).GetNeighbors() if n.GetIdx() in xy]
        taken = sorted(taken)
        gaps = [((taken[(k + 1) % len(taken)] - t) % (2 * math.pi) or 2 * math.pi, t) for k, t in enumerate(taken)]
        width, start = max(gaps)
        directions = [start + width * (k + 1) / (len(todo) + 1) for k in range(len(todo))]
    for first, direction in zip(todo, directions):
        if first not in xy:
            hang(mol, anchor, first, direction, xy, length)


def _metal_directions(mol: Any, metal: int, rings: int) -> List[float]:
    """Where the metal's other ligands point: below a single ring, else into the wedge left of the two rings.

    The left, because the metal's charge and hydrogens are written on its right.
    """
    count = mol.GetAtomWithIdx(metal).GetDegree()
    middle, spread = (180, 45) if rings == 2 else (270, 60)
    step = min(spread, 150 / max(count - 1, 1))
    return [math.radians(middle + step * (k - (count - 1) / 2)) for k in range(count)]


def sandwich_coordinates(mol: Any, hapto: Sequence[Tuple[int, Sequence[int]]]) -> None:
    """Give ``mol`` 2D coordinates; ``hapto`` lists (metal, ring atoms). ValueError if it cannot be drawn so."""
    metal = hapto[0][0]
    if any(m != metal for m, _ in hapto) or len(hapto) > 2:
        raise ValueError("a sandwich has one metal and one or two rings")
    rings = [_ordered_ring(mol, atoms) for _, atoms in hapto]
    outsides = [_outside(mol, ring, metal) for ring in rings]
    chelate = _chelate(mol, outsides)
    xy: Dict[int, Point] = {metal: (0.0, 0.0)}
    for k, (ring, outside) in enumerate(zip(rings, outsides)):
        side = 1 if chelate or k == 0 else -1
        # In a chelate the donor-bearing atom takes the outer corner.
        leading = [a for a, n in outside.items() if n == chelate[k]] if chelate else list(outside)
        _place_ring(mol, ring, leading, (0.0, RING_HEIGHT * (1 if k == 0 else -1)), side, xy)
    if chelate:
        first, second, link = chelate
        for k, donor in enumerate((first, second)):
            x, y = xy[next(a for a, n in outsides[k].items() if n == donor)]
            xy[donor] = (x + CHELATE_DONOR[0], y - CHELATE_DONOR[1] * (1 if k == 0 else -1))
        xy[link] = (max(xy[first][0], xy[second][0]) + CHELATE_METAL, (xy[first][1] + xy[second][1]) / 2)
        for donor, sign in ((first, 1), (second, -1)):
            _hang_all(mol, donor, xy, [math.radians(sign * a) for a in (25, 108)])
        _hang_all(mol, link, xy, [math.radians(a) for a in (18, -18)], LIGAND_BOND)
    for k, (ring, outside) in enumerate(zip(rings, outsides)):
        cy = RING_HEIGHT * (1 if k == 0 else -1)
        for atom, neighbour in outside.items():
            if neighbour not in xy:
                x, y = xy[atom]
                lift = 0.3 if k == 0 else -0.3  # lean away from the metal
                hang(mol, atom, neighbour, math.atan2(y - cy + lift, x), xy)
    _hang_all(mol, metal, xy, _metal_directions(mol, metal, len(rings)), LIGAND_BOND)
    set_coordinates(mol, xy)


def set_coordinates(mol: Any, xy: Dict[int, Point]) -> None:
    """Store ``xy`` as the molecule's 2D coordinates, separate ions placed beside the complex."""
    conf = Chem.Conformer(mol.GetNumAtoms())
    conf.Set3D(False)
    missing = [i for i in range(mol.GetNumAtoms()) if i not in xy]
    right = max(x for x, _ in xy.values())
    for part in Chem.GetMolFrags(mol):  # a counter-ion stands beside the complex
        loose = [i for i in part if i in missing]
        if loose and len(loose) == len(part):
            piece = Chem.Mol(mol)
            rdDepictor.Compute2DCoords(piece)
            at = [piece.GetConformer().GetAtomPosition(i) for i in loose]
            shift = right + 2 * BOND - min(p.x for p in at)
            middle = sum(p.y for p in at) / len(at)
            for i, p in zip(loose, at):
                xy[i] = (p.x + shift, p.y - middle)
            right = max(xy[i][0] for i in loose)
    if len(xy) != mol.GetNumAtoms():
        raise ValueError("part of the complex has no place in this drawing")
    for i, (x, y) in xy.items():
        conf.SetAtomPosition(i, (x, y, 0.0))
    mol.RemoveAllConformers()
    mol.AddConformer(conf, assignId=True)


__all__ = ["LIGAND_BOND", "Point", "branch_atoms", "depict", "hang", "sandwich_coordinates", "set_coordinates"]
