"""Coordinates for six-coordinate metals with a ligand of three or more donors, in any of its isomers.

Such a ligand is a chain of chelate rings. It can be drawn without a crossing when the donors that share a ring
follow each other round the metal, so a view is a set of angles for the sites of the octahedron, and the first
view that keeps every ring together is taken. The donors are held at their places while springs bring the rest
of the ligand to its usual bond lengths, angles and rings. Distances are in RDKit's depiction unit (a bond is 1.5).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

import numpy as np
from rdkit import Chem

from .metal_stereo import Order, Sphere
from .sandwich_layout import BOND, Point, branch_atoms, depict

STEPS = 400
NEAREST = 2.4       # atoms with no bond in common stay this far apart
HELD = 1.5          # how firmly a donor is held at its place, a bond being 1
INSIDE = 0.9        # the length of a metal bond that ends inside a macrocycle


class ChainView(NamedTuple):
    """The angle of every site; ``inside`` are sites whose ligands stand within a chelate ring."""
    angles: Tuple[int, ...]
    inside: Tuple[int, ...] = ()


CHAIN_VIEWS = (
    # Two mer ligands facing each other: one in the plane, the ends of the other before and behind it.
    ChainView((180, 118, 58, 0, 242, 302)),
    # Four donors of one ligand in the plane, the axial ligands side by side in the gap of the chain.
    ChainView((108, 155, 230, 72, 310, 25)),
    # A macrocycle in the plane.
    ChainView((180, 135, 225, 0, 315, 45), (0, 3)),
    # The usual hexagon; a fac ligand takes three places in a row.
    ChainView((90, 30, 330, 270, 210, 150)),
    # A mer part on the upper half and the other places below it.
    ChainView((90, 30, 225, 270, 150, 315)),
)


def _strays(sphere: Sphere, order: Order, view: ChainView) -> int:
    """How many chelate rings of ``order`` are not between neighbouring donors in ``view``."""
    site = {donor: k for k, donor in enumerate(order)}
    round_ = sorted((k for k in range(6) if k not in view.inside), key=lambda k: view.angles[k])
    near = {frozenset((k, round_[i - 1])) for i, k in enumerate(round_)}
    return sum(frozenset(site[d] for d in pair) not in near for pair in sphere.chelated)


def chain_view(sphere: Sphere, order: Order) -> Optional[ChainView]:
    """The first view that draws every chelate ring of ``order`` between neighbouring donors, or None."""
    return next((view for view in CHAIN_VIEWS if len(order) == 6 and not (view.inside and len(sphere.chelated) < 4)
                 and not _strays(sphere, order, view)), None)


def crossing_view(sphere: Sphere, order: Order) -> Tuple[int, ChainView]:
    """The view with the narrowest chelate rings, for a ligand no view keeps free of crossings (edta), and its cost."""
    site = {donor: k for k, donor in enumerate(order)}

    def cost(view: ChainView) -> int:
        total = 0
        for a, b in sphere.chelated:
            gap = abs(view.angles[site[a]] - view.angles[site[b]])
            total += max(0, min(gap, 360 - gap) - 75) ** 2
        return total

    return min(((cost(view), view) for view in CHAIN_VIEWS if not view.inside), key=lambda found: found[0])


def view_rank(sphere: Sphere, order: Order) -> int:
    """The place of the view for ``order`` in the order of preference."""
    view = chain_view(sphere, order)
    return len(CHAIN_VIEWS) if view is None else CHAIN_VIEWS.index(view)


def _ring_shapes(free: Any, atoms: Sequence[int]) -> List[Dict[int, Point]]:
    """Every system of small fused rings, as the free ligand is drawn."""
    systems: List[Set[int]] = []
    for ring in free.GetRingInfo().AtomRings():
        if len(ring) <= 7 and set(ring) <= set(atoms):
            joined = set(ring)
            for system in [s for s in systems if len(s & joined) > 1]:
                systems.remove(system)
                joined |= system
            systems.append(joined)
    return [depict(free, sorted(system)) for system in systems]


def _in_shape(now: np.ndarray, shape: np.ndarray) -> np.ndarray:
    """``shape`` (centred on the origin), turned and if need be mirrored, laid over the points ``now``."""
    middle = now.mean(axis=0)
    left, _, right = np.linalg.svd((now - middle).T @ shape)
    return middle + shape @ (left @ right).T


def _start(mol: Any, metal: int, sphere: Sphere, atoms: Set[int], xy: Dict[int, Point]) -> Dict[int, Point]:
    """Rough places: the chelate rings as arcs outside their donors, everything else further out."""
    polar = {d: (math.atan2(xy[d][1], xy[d][0]), math.hypot(*xy[d])) for d in sphere.donors if d in atoms}
    free = Chem.RWMol(mol)
    for donor in sphere.donors:
        free.RemoveBond(metal, donor)
    for a, b in sorted(tuple(sorted(pair)) for pair in sphere.chelated):
        if a not in polar:
            continue
        cut = Chem.RWMol(free)
        for other in sphere.donors:
            if other not in (a, b):
                for n in free.GetAtomWithIdx(other).GetNeighbors():
                    cut.RemoveBond(other, n.GetIdx())
        path = Chem.GetShortestPath(cut, a, b)
        turn = (polar[b][0] - polar[a][0] + math.pi) % (2 * math.pi) - math.pi
        for k, atom in enumerate(path[1:-1], 1):
            share = k / (len(path) - 1)
            polar.setdefault(atom, (polar[a][0] + share * turn,
                                    polar[a][1] + BOND * min(1.0, 0.4 * (len(path) - 1)) * math.sin(math.pi * share) + 0.5))
    edge = sorted(polar)
    while edge:  # outwards, the branches of one atom fanned out
        reached = []
        for atom in edge:
            todo = [n.GetIdx() for n in mol.GetAtomWithIdx(atom).GetNeighbors() if n.GetIdx() not in polar and n.GetIdx() != metal]
            angle, radius = polar[atom]
            for k, other in enumerate(todo):
                spread = (k - (len(todo) - 1) / 2) * BOND
                polar[other] = (angle + spread / (radius + BOND), radius + (BOND if abs(spread) < BOND else BOND / 2))
                reached.append(other)
        edge = reached
    return {i: (r * math.cos(t), r * math.sin(t)) for i, (t, r) in polar.items()}


def _settle(mol: Any, metal: int, sphere: Sphere, atoms: Set[int], xy: Dict[int, Point]) -> None:
    """Move ``atoms`` from their rough places in ``xy`` to good ones; everything else in ``xy`` stays put."""
    fixed = [i for i in sorted(xy) if i not in atoms]
    ids = sorted(atoms) + fixed
    number = {i: k for k, i in enumerate(ids)}
    at = np.array([xy[i] for i in ids], dtype=float)
    # The middle of every metal bond keeps other atoms off it.
    middles = np.array([np.array(xy[d]) * 0.55 for d in sphere.donors])
    owner = np.array([number[d] for d in sphere.donors])
    free = Chem.RWMol(mol)
    for donor in sphere.donors:
        free.RemoveBond(metal, donor)
    Chem.GetSSSR(free)
    shapes = [([number[i] for i in sorted(ring)], np.array([ring[i] for i in sorted(ring)]))
              for ring in _ring_shapes(free, sorted(atoms))]
    shapes = [(places, shape - shape.mean(axis=0)) for places, shape in shapes]
    springs = {}
    for i in sorted(atoms):
        near = [n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors()]
        for a in near:
            if a != metal and i < a:
                springs[(i, a)] = (BOND, 1.0)
            for b in near:
                if a < b and metal not in (a, b):
                    springs.setdefault((a, b), (BOND * (1.73 if len(near) < 4 else 1.5), 0.15))
    pairs = [pair for pair in sorted(springs) if set(pair) <= atoms]
    first, second = np.array([[number[i] for i in pair] for pair in pairs]).T
    length, stiff = np.array([springs[pair] for pair in pairs]).T
    apart = np.triu(np.ones((len(ids), len(ids)), dtype=bool), 1)
    apart[np.minimum(first, second), np.maximum(first, second)] = False
    for ring, _ in shapes:
        apart[np.ix_(ring, ring)] = False
    left, right = apart.nonzero()
    donors = [number[d] for d in sphere.donors if d in atoms]
    places = at[donors].copy()
    moving = np.arange(len(ids))[:, None] < len(atoms)
    speed = np.zeros_like(at)
    for _ in range(STEPS):
        force = np.zeros_like(at)
        for a, b, rest, strength in ((first, second, length, stiff), (left, right, NEAREST, 0.4)):
            along = at[a] - at[b]
            size = np.maximum(np.linalg.norm(along, axis=1), 1e-6)
            pull = strength * (size - rest)
            if a is left:
                pull = np.minimum(pull, 0.0)
            step = (pull / size)[:, None] * along
            np.add.at(force, a, -step)
            np.add.at(force, b, step)
        away = at[:, None] - middles[None]
        size = np.maximum(np.linalg.norm(away, axis=2), 1e-6)
        push = np.maximum(0.0, 1.8 - size)
        push[owner, np.arange(len(owner))] = 0.0
        force += ((push / size)[..., None] * away).sum(axis=1) * 0.5
        force[donors] += HELD * (places - at[donors])
        speed = 0.8 * speed + 0.12 * force * moving
        at = at + speed
        for ring, shape in shapes:  # the rings keep their shape and move as one
            at[ring] = _in_shape(at[ring], shape)
    for i in atoms:
        x, y = at[number[i]]
        xy[i] = (round(float(x), 3), round(float(y), 3))


def place_chains(mol: Any, metal: int, order: Order, view: ChainView, xy: Dict[int, Point], length: float) -> None:
    """Put every ligand with three or more donors round the metal; ``xy`` holds the other ligands already."""
    sphere = Sphere(mol, metal)
    chains = [ligand for ligand in sphere.ligands if len(ligand) > 2]
    for site, donor in enumerate(order):
        if any(donor in ligand for ligand in chains):
            angle = math.radians(view.angles[site])
            xy[donor] = (length * math.cos(angle), length * math.sin(angle))
    atoms = {i for ligand in chains for i in branch_atoms(mol, ligand[0], metal)}
    xy.update(_start(mol, metal, sphere, atoms, xy))
    _settle(mol, metal, sphere, atoms, xy)


def even_out(mol: Any, metal: int, xy: Dict[int, Point]) -> None:
    """Move the parts of all chelate ligands, which have places, out of the way of each other and of the rest."""
    sphere = Sphere(mol, metal)
    _settle(mol, metal, sphere, {i for ligand in sphere.ligands if len(ligand) > 1
                                 for i in branch_atoms(mol, ligand[0], metal)}, xy)


__all__ = ["CHAIN_VIEWS", "INSIDE", "ChainView", "chain_view", "crossing_view", "even_out", "place_chains", "view_rank"]
