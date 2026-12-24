"""Reacting shapes for pericyclic steps: an s-cis diene facing its partner, a folded [3,3] system.

When the arrows of a step close one ring through at least one bond that is being made,
the atoms of that ring are laid out on a polygon whose open sides are the new bonds, and
the rest of each molecule is drawn around them.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import product
from typing import Any

from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Geometry import Point2D

from ..chemistry_semantics import mol_with_written_hydrogens
from ..constants import ACS_BOND_LENGTH
from ..depiction_geometry import Skeleton
from ..render import renderer as R
from . import figure_draw
from .figure_electrons import _atoms, _bond_changes

RING_SIZES = range(5, 9)
BOND = 1.5                 # RDKit's bond length
OPEN_SIDES = (1.75 * BOND, 2.6 * BOND, 3.4 * BOND, 4.4 * BOND)   # lengths tried for a side that is a bond being made
LONGEST = 1.6              # longest bond of a readable fold, in bond lengths
CLEAR = 1.0 * BOND         # least distance between atoms of two partners

Atom = tuple  # (species, atom number)


def _walk(edges: list[frozenset]) -> list[Atom] | None:
    """The atoms in order when the edges are exactly one ring."""
    degree = Counter(atom for edge in edges for atom in edge)
    if len(degree) != len(edges) or any(n != 2 for n in degree.values()):
        return None
    order = [min(edges[0])]
    left = sorted(edges, key=sorted)
    while left:
        edge = next((e for e in left if order[-1] in e), None)
        if edge is None:
            return None
        left.remove(edge)
        order.append(next(a for a in edge if a != order[-1]))
    return order[:-1]


def ring_of_moves(moves: list[dict], mols: dict[str, Any]) -> tuple[list[Atom], set[frozenset]] | None:
    """The ring the arrows of a step run around, and which of its sides are bonds being made.

    One side may be a bond that no arrow touches, as between the outer atoms of a 1,3-dipole.
    """
    if any(move.get("electrons", 2) != 2 for move in moves):
        return None
    readings = [_bond_changes(move) for move in moves]
    if None in readings:
        return None
    present = {frozenset(_atoms(end)) for move in moves for end in (move["from"], move["to"])
               if end.get("bond") is not None}
    for reading in product(*readings):
        made = {bond for changes in reading for bond, change in changes if change > 0} - present
        edges = [*present, *made]
        degree = Counter(atom for edge in edges for atom in edge)
        ends = sorted(atom for atom, n in degree.items() if n == 1)
        if len(ends) == 2 and ends[0][0] == ends[1][0] and mols[ends[0][0]].GetBondBetweenAtoms(ends[0][1], ends[1][1]):
            edges.append(frozenset(ends))
        ring = _walk(edges) if made else None
        if ring and len(ring) in RING_SIZES:
            return ring, made
    return None


def _polygon(ring: list[Atom], made: set[frozenset], open_side: float) -> dict[Atom, tuple[float, float]]:
    """Atoms on one circle, the sides that are being made longer than the bonds."""
    sides = [open_side if frozenset((a, b)) in made else BOND for a, b in zip(ring, ring[1:] + ring[:1])]
    low, high = max(sides) / 2.0, sum(sides)
    for _ in range(60):
        radius = (low + high) / 2.0
        if sum(2.0 * math.asin(min(side / (2.0 * radius), 1.0)) for side in sides) > 2.0 * math.pi:
            low = radius
        else:
            high = radius
    places, angle = {}, 0.0
    for atom, side in zip(ring, sides):
        places[atom] = (high * math.cos(angle), high * math.sin(angle))
        angle += 2.0 * math.asin(min(side / (2.0 * high), 1.0))
    return places


def _turned(places: dict, species: list[str], made: set[frozenset]) -> dict:
    """The polygon with the first species on the left, or for one species its open side on the right."""
    def middle(points):
        return tuple(sum(p[k] for p in points) / len(points) for k in (0, 1))

    if len(species) == 2:
        a, b = (middle([p for (s, _), p in places.items() if s == name]) for name in species)
    else:
        a, b = (0.0, 0.0), middle([places[atom] for atom in min(made, key=sorted)])
    angle = -math.atan2(b[1] - a[1], b[0] - a[0])
    c, s = math.cos(angle), math.sin(angle)
    return {atom: (x * c - y * s, x * s + y * c) for atom, (x, y) in places.items()}


def _fit(points: list, targets: list) -> Any:
    """The turn, with or without a mirror, that brings ``points`` closest to ``targets``."""
    best = None
    n = len(points)
    for mirror in (1.0, -1.0):
        moved = [complex(x, mirror * y) for x, y in points]
        goal = [complex(x, y) for x, y in targets]
        c0, c1 = sum(moved) / n, sum(goal) / n
        turn = sum((g - c1) * (m - c0).conjugate() for m, g in zip(moved, goal))
        turn = turn / abs(turn) if abs(turn) > 1e-9 else 1.0
        error = sum(abs(turn * (m - c0) + c1 - g) ** 2 for m, g in zip(moved, goal))
        if best is None or error < best[0] - 1e-6:
            best = (error, lambda x, y, m=mirror, t=turn, a=c0, b=c1: t * (complex(x, m * y) - a) + b)
    return best[1]


def _cis(mol: Any, here: int, there: int, substituent: int, reference: int) -> bool | None:
    """Whether two substituents of a double bond are cis; None when no geometry is given."""
    bond = mol.GetBondBetweenAtoms(here, there)
    cis = {Chem.BondStereo.STEREOZ: True, Chem.BondStereo.STEREOCIS: True,
           Chem.BondStereo.STEREOE: False, Chem.BondStereo.STEREOTRANS: False}.get(bond.GetStereo())
    if cis is None:
        return None
    named = set(bond.GetStereoAtoms())
    return cis ^ (substituent not in named) ^ (reference not in named)


def _with_substituents(mol: Any, wanted: dict[int, tuple[float, float]]) -> dict[int, tuple[float, float]]:
    """``wanted`` plus the first atom of every substituent, turned out of the ring (centred on 0, 0).

    The geometry of a double bond may ask for a substituent that points into the ring.
    """
    places = {i: complex(*xy) for i, xy in wanted.items()}
    out = dict(places)
    for here, at in places.items():
        near = [n.GetIdx() for n in mol.GetAtomWithIdx(here).GetNeighbors()]
        ring, rest = [n for n in near if n in places], [n for n in near if n not in places]
        if len(ring) == 2:
            away = 2 * at - places[ring[0]] - places[ring[1]]
            turns = {1: [0], 2: [35, -35]}.get(len(rest), [])
        elif len(ring) == 1 and rest:
            away = at - places[ring[0]]
            outward = 60 if away.real * at.imag - away.imag * at.real > 0 else -60
            beyond = [n.GetIdx() for n in mol.GetAtomWithIdx(ring[0]).GetNeighbors() if n.GetIdx() != here]
            chain = [n for n in beyond if n in places]
            placed = [n for n in beyond if n in out and n not in places]
            # A chain continues inside the ring; the substituent placed first at the other end is outside or not.
            inside = {}
            for atom in rest:
                if chain:
                    inside[atom] = _cis(mol, here, ring[0], atom, chain[0]) is True
                elif placed:
                    inside[atom] = _cis(mol, here, ring[0], atom, placed[0]) is False
                else:
                    inside[atom] = False
            rest.sort(key=inside.get)
            turns = {1: [-outward if inside[rest[0]] else outward], 2: [outward, -outward]}.get(len(rest), [])
        else:
            continue
        away = away / abs(away) * BOND
        for atom, turn in zip(rest, turns):
            out[atom] = at + away * complex(math.cos(math.radians(turn)), math.sin(math.radians(turn)))
    return {i: (z.real, z.imag) for i, z in out.items()}


def _coordinates(mol: Any, wanted: dict[int, tuple[float, float]]) -> None:
    """2D coordinates with the reacting atoms at ``wanted``; a ring system keeps its shape and is turned to fit."""
    atoms = list(wanted)
    rigid = any(mol.GetBondBetweenAtoms(i, j) is not None and mol.GetBondBetweenAtoms(i, j).IsInRing()
                for i in atoms for j in atoms if i < j)
    if not rigid:
        fixed = {i: Point2D(*xy) for i, xy in _with_substituents(mol, wanted).items()}
        rdDepictor.Compute2DCoords(mol, coordMap=fixed, canonOrient=False)
        return
    rdDepictor.Compute2DCoords(mol)
    conformer = mol.GetConformer()
    points = [(conformer.GetAtomPosition(i).x, conformer.GetAtomPosition(i).y) for i in range(mol.GetNumAtoms())]
    move = _fit([points[i] for i in atoms], list(wanted.values()))
    for i, (x, y) in enumerate(points):
        at = move(x, y)
        conformer.SetAtomPosition(i, (at.real, at.imag, 0.0))


def _drawn(ring: list[Atom], made: set[frozenset], species: list[str], smiles: dict[str, str],
           open_side: float) -> dict | None:
    """Atoms and bonds of each species at one length of the open sides; None when partners run into each other."""
    places = _turned(_polygon(ring, made, open_side), species, made)
    mols = {}
    for name in species:
        mols[name] = mol = mol_with_written_hydrogens(smiles[name])
        _coordinates(mol, {i: xy for (s, i), xy in places.items() if s == name})
        shape = Skeleton.of(mol).measure(mol.GetConformer().GetPositions())
        if shape.faults or max(shape.lengths, default=1.0) > LONGEST:
            return None  # a chain that ties two reacting atoms together does not reach round this ring
    if len(species) == 2:
        first, second = (mols[name].GetConformer().GetPositions() for name in species)
        if min(math.dist(a[:2], b[:2]) for a in first for b in second) < CLEAR:
            return None
    scale = ACS_BOND_LENGTH / BOND
    structures = {}
    for name, mol in mols.items():
        origin = mol.GetConformer().GetAtomPosition(0)
        atoms, bonds = R._mol_fragment_data(mol, 0.0, 0.0)
        R._shift_atoms(atoms, origin.x * scale - atoms[0]["x"], -origin.y * scale - atoms[0]["y"])
        try:
            R._fragment_element(R.ResolvedFragment(ref=None, atoms=atoms, bonds=bonds))
        except ValueError:
            return None  # this shape would change a double bond or a stereocentre
        structures[name] = (atoms, bonds)
    return structures


@dataclass
class ReactingRing:
    ring: list[Atom]
    made: set[frozenset]
    species: list[str]
    structures: dict = field(default_factory=dict)   # species -> (atoms, bonds), once it is folded


def reacting_ring(step: dict, smiles: dict[str, str]) -> ReactingRing | None:
    """The ring that the arrows of a step close over all its substrates, else None."""
    substrates = [str(s) for s in figure_draw._as_list(step["substrates"])]
    found = ring_of_moves(step["moves"], {s: mol_with_written_hydrogens(smiles[s]) for s in substrates})
    if found is None:
        return None
    ring, made = found
    species = [s for s in substrates if any(s == name for name, _ in ring)]
    crossings = sum(a[0] != b[0] for a, b in zip(ring, ring[1:] + ring[:1]))
    if len(species) != len(substrates) or crossings != (2 if len(species) == 2 else 0):
        return None
    return ReactingRing(ring, made, species)


def folded_substrates(found: ReactingRing, smiles: dict[str, str]) -> ReactingRing | None:
    """``found`` with its substrates drawn round the ring; None when no flat drawing does that."""
    for open_side in OPEN_SIDES:
        structures = _drawn(found.ring, found.made, found.species, smiles, open_side)
        if structures:
            return replace(found, structures=structures)
    return None


__all__ = ["ReactingRing", "folded_substrates", "reacting_ring", "ring_of_moves"]
