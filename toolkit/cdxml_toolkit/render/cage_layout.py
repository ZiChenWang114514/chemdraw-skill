"""Layouts for the ring systems a flat layout squeezes: rings of repeated units, and cages.

A macrocycle of equal units is laid out with its own rotational symmetry (:func:`symmetric_shapes`), a cage as
a view of its 3D model (:func:`model_shapes`). :class:`Dressing` then turns every group around the ring system to
where there is room for it and its label. :func:`bonds_in_front` tells which bond of a crossing is nearer.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional, Sequence

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem

from .declash import CLASH
from ..chemistry_semantics import is_metal
from ..depiction_geometry import FAULT, SMALL_RING, Skeleton, crossing_table, ring_systems, small_rings

BOND = 1.5             # Angstrom, RDKit's depiction bond length
LARGEST_MODEL = 80     # heavy atoms; embedding a larger molecule takes too long
LOOSE_MODELS = 8       # models tried of a cage that cannot be made in the given configuration
VIEWS = 200            # directions from which the 3D model is looked at
EVENED = 40            # of these, how many are evened out
RADIAL_STARTS = 10     # ways to push the atoms of a repeated unit in or out before it is evened out
TURN = 15              # degrees between the directions tried for a group
DRESSED = 60           # different shapes of a ring system on which the groups are arranged
INTO_RING = 2.5        # cost of a group that points into a ring; a bond crossed costs CROSSED
CROSSED = 5.0
ON_BOND = 10.0         # cost, times the square of the overlap, of a letter on a bond
STRETCH, LONGER = (0.25, 0.5), 1.5  # a longer bond brings a group out of a cage; its cost per bond length
OVER_CAGE = 3.0        # penalty of a group that passes over or under a bond of its cage, in place of FAULT
MARGIN = 0.1           # more room between a letter and a bond than between two letters
NEAR, ACROSS = 0.68, 0.27  # a letter this close to an atom or a bond clashes with it
LABEL_REACH = 0.45     # radius of the hydrogen of OH beside its letter
REGULAR = 8.0          # a ring of equal units with a smaller penalty needs no view of a model
IRREGULAR = 2.5        # penalty of a ring of equal units that is not drawn with its symmetry
KEPT = 8               # drawings of the molecule that are kept
CLEAN, ENOUGH = 1.5, 3  # with this many drawings under this penalty no more are looked for
SAME_VIEW = 0.6        # a drawing this far (bond lengths) from every view of the 3D model shows no depth
SAME_DEPTH = 0.2       # bonds closer than this (bond lengths) where they cross are neither in front


def _repeated_unit(ring: Skeleton, elements: Sequence[int]) -> Optional[tuple[np.ndarray, np.ndarray, int]]:
    """How the ring system repeats round a centre: for every atom its place in the unit and the number of the
    unit, and how many units there are. None without three equal units joined in a circle."""
    graph = Chem.RWMol()
    for number in elements:
        graph.AddAtom(Chem.Atom(int(number)))
    for a, b in ring.pairs.tolist():
        graph.AddBond(a, b, Chem.BondType.SINGLE)
    best = None
    around: list[list[int]] = [[] for _ in range(ring.count)]
    for a, b in ring.pairs.tolist():
        around[a].append(b)
        around[b].append(a)
    for match in graph.GetSubstructMatches(graph, uniquify=False, maxMatches=500):
        size, image = 1, np.array(match)
        turned = image
        while (turned != np.arange(ring.count)).all():
            turned, size = image[turned], size + 1
        if size < 3 or (turned != np.arange(ring.count)).any() or (best and size <= best[2]):
            continue
        place, unit = np.full(ring.count, -1), np.zeros(ring.count, dtype=int)
        todo, kinds = [0], 0
        while todo:  # one connected unit, and with it its images
            atom = todo.pop(0)
            if place[atom] >= 0:
                continue
            for k in range(size):
                place[atom], unit[atom] = kinds, k
                atom = int(image[atom])
            kinds += 1
            todo += around[atom]
        a, b = ring.pairs.T
        step = (unit[b] - unit[a]) % size
        for k in range(1, size // 2 + 1):  # number the units in the order they are joined
            if math.gcd(k, size) == 1 and np.isin(step, (0, k, size - k)).all():
                best = (place, unit * pow(k, -1, size) % size, size)
                break
    return best


def symmetric_shapes(ring: Skeleton, elements: Sequence[int], steps: int = 200) -> list[np.ndarray]:
    """Drawings of a ring system of equal units joined in a circle, with that symmetry."""
    found = _repeated_unit(ring, elements)
    if found is None:
        return []
    place, unit, units = found
    a, b = ring.pairs.T
    turn = 2 * np.pi / units
    # The angle of every atom round the centre: neighbours as close as the walk round the ring allows.
    rows = np.zeros((len(a), ring.count))
    rows[np.arange(len(a)), b], rows[np.arange(len(a)), a] = 1.0, -1.0
    ahead = (unit[b] - unit[a] + units // 2) % units - units // 2
    angle = np.linalg.lstsq(rows, -ahead * turn, rcond=None)[0] + unit * turn
    apart = (angle[b] - angle[a] + np.pi) % (2 * np.pi) - np.pi
    radius = 0.9 / max(float(np.sqrt((apart ** 2).mean())), 1e-6)
    random = np.random.default_rng(5)  # fixed, so a structure is always drawn the same
    out = radius + random.uniform(-1.0, 1.0, size=(RADIAL_STARTS, place.max() + 1))[:, place]
    return list(ring.relaxed(np.stack([out * np.cos(angle), out * np.sin(angle)], axis=-1), steps, disturb=False))


def _spread_out(model: Any) -> bool:
    """Give a closed cage such as C60, which cannot be embedded, a start for the force field: the first three
    vibrations of its graph are its positions on a sphere. Not for a molecule with stereocentres."""
    if any(a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED or a.GetTotalDegree() != 3 for a in model.GetAtoms()):
        return False
    joined = Chem.GetAdjacencyMatrix(model).astype(float)
    sphere = np.linalg.eigh(np.diag(joined.sum(axis=0)) - joined)[1][:, 1:4]
    lengths = [np.linalg.norm(sphere[b.GetBeginAtomIdx()] - sphere[b.GetEndAtomIdx()]) for b in model.GetBonds()]
    conf = Chem.Conformer(len(sphere))
    for i, point in enumerate((sphere * BOND / np.median(lengths)).tolist()):
        conf.SetAtomPosition(i, point)
    model.RemoveAllConformers()
    model.AddConformer(conf)
    return True


def _loosely_embedded(model: Any) -> Optional[frozenset]:
    """Embed a cage too strained for its given configuration; returns the stereocentres that came out wrong."""
    settings = AllChem.ETKDGv3()
    settings.maxIterations, settings.enforceChirality, settings.useRandomCoords = 5, False, True
    given = [a.GetChiralTag() for a in model.GetAtoms()]
    best = None
    for settings.randomSeed in range(1, LOOSE_MODELS + 1):
        if best is not None and not best[0]:
            break
        trial = Chem.Mol(model)
        if AllChem.EmbedMolecule(trial, settings) != 0:
            continue
        found = trial.GetConformer().GetPositions()
        for mirror in (1.0, -1.0):
            points = found * (mirror, 1.0, 1.0)
            for i, point in enumerate(points.tolist()):
                trial.GetConformer().SetAtomPosition(i, point)
            Chem.AssignAtomChiralTagsFromStructure(trial)
            wrong = frozenset(i for i, a in enumerate(trial.GetAtoms()) if a.GetChiralTag() != given[i]
                              and given[i] != Chem.ChiralType.CHI_UNSPECIFIED)
            if best is None or len(wrong) < len(best[0]):
                best = (wrong, points)
    if best is None:
        return None
    conf = Chem.Conformer(len(given))
    for i, point in enumerate(best[1].tolist()):
        conf.SetAtomPosition(i, point)
    model.RemoveAllConformers()
    model.AddConformer(conf)
    return best[0]


@lru_cache(maxsize=16)
def _model(binary: bytes) -> Optional[tuple[np.ndarray, frozenset]]:
    mol = Chem.Mol(binary)
    wrong: Optional[frozenset] = frozenset()
    try:
        model = Chem.AddHs(mol)
        settings = AllChem.ETKDGv3()
        settings.randomSeed, settings.maxIterations = 7, 5
        if AllChem.EmbedMolecule(model, settings) != 0 and not _spread_out(model):
            wrong = _loosely_embedded(model)
            if wrong is None:
                return None
        if AllChem.MMFFHasAllMoleculeParams(model):
            AllChem.MMFFOptimizeMolecule(model)
    except Exception:  # an element or valence the 3D methods do not know
        return None
    points = np.array(model.GetConformer().GetPositions())[:mol.GetNumAtoms()] / BOND
    points -= points.mean(axis=0)
    # The way round is arbitrary; the first atom that is not at the centre settles it.
    first = points[int(np.argmax(np.linalg.norm(points, axis=1) > 0.5))]
    second = points[int(np.argmax(np.linalg.norm(np.cross(points, first), axis=1) > 0.5 * np.linalg.norm(first)))]
    frame, sense = np.linalg.qr(np.stack([first, second, np.cross(first, second)], axis=1))
    return points @ (frame * np.where(np.diag(sense) < 0, -1.0, 1.0)), wrong


def model_of(mol: Any) -> Optional[tuple[np.ndarray, frozenset]]:
    """Positions of the atoms of ``mol`` in a 3D model, in bond lengths, and the stereocentres that are not as
    given; None when no model can be made."""
    if mol.GetNumAtoms() > LARGEST_MODEL:
        return None
    bare = Chem.Mol(mol)
    bare.RemoveAllConformers()
    return _model(bare.ToBinary())


def model_shapes(ring: Skeleton, points: np.ndarray) -> list[np.ndarray]:
    """The clearest flat views of the 3D ``points`` of a ring system, as they are and evened out."""
    points = points - points.mean(axis=0)
    up = (np.arange(VIEWS) + 0.5) / VIEWS  # directions spread evenly over a half sphere
    way = np.arange(VIEWS) * math.pi * (3 - math.sqrt(5))
    out = np.sqrt(1 - up * up)
    looks = [*np.stack([out * np.cos(way), out * np.sin(way), up], axis=1)]
    looks += [np.linalg.svd(points[list(r)] - points[list(r)].mean(axis=0))[2][2] for r in ring.rings]
    frames = []
    for look in looks:
        side = np.cross(look, np.eye(3)[int(np.argmin(np.round(np.abs(look), 6)))])
        side /= np.linalg.norm(side)
        frames.append(np.stack([side, np.cross(look, side)], axis=1))
    views = np.einsum("ij,vjk->vik", points, np.array(frames))
    best = np.argsort(np.round(_confusion(ring, views), 6), kind="stable")
    evened = [ring.relaxed(views[best[:EVENED]], steps, disturb=False) for steps in (40, 300)]
    return [*views[best[:EVENED // 8]], *evened[0], *evened[1]]


def arranged(mol: Any, skeleton: Skeleton, starts: Sequence[np.ndarray], uneven: float,
             look_again: bool) -> list[tuple[float, np.ndarray]]:
    """(penalty, drawing) of ``mol`` with its hard ring systems laid out anew and the groups on them turned to a
    free side, the best first.

    ``starts`` are drawings in bond lengths. A ring system is hard when its own penalty exceeds ``uneven``. With
    ``look_again`` such a system is evened out and seen from other sides as well; without, all are taken as they
    are and only their groups arranged.
    """
    starts = sorted(starts, key=lambda xy: penalty(mol, xy, skeleton))
    systems = []
    for edges in sorted(ring_systems(skeleton.pairs.tolist()), key=lambda e: (-len(e), min(e))):
        inside = sorted({int(a) for k in edges for a in skeleton.pairs[k]})
        if any(is_metal(mol.GetAtomWithIdx(a)) for a in inside):
            continue  # where the ligands of a metal stand shows its geometry
        number = {a: i for i, a in enumerate(inside)}
        ring = Skeleton(len(inside), [(number[a], number[b]) for a, b in skeleton.pairs[sorted(edges)].tolist()],
                        elastic=[i for i, k in enumerate(sorted(edges)) if skeleton.elastic[k]])
        systems.append((ring.measure(starts[0][inside]).penalty > uneven, inside, ring))
    if any(hard for hard, _, _ in systems):
        systems = [system for system in systems if system[0]]
    beam = [(0.0, starts[0])]
    beam += [(0.0, xy) for xy in starts[1:] if np.abs(xy - starts[0]).max() > SAME_VIEW][:1]
    for hard, inside, ring in systems:
        shapes, regular = [xy[inside] for xy in starts], []
        if len(ring.pairs) > 2 * SMALL_RING:
            regular = _distinct(ring, [upright(xy, ring.pairs) for xy in symmetric_shapes(
                ring, [mol.GetAtomWithIdx(a).GetAtomicNum() for a in inside])])
        if hard and look_again and not (regular and ring.measure(regular[0]).penalty <= REGULAR):
            shapes += [upright(ring.relaxed(xy), ring.pairs) for xy in list(shapes)]
            model = model_of(mol)
            if model is not None:
                shapes += [upright(xy, ring.pairs) for xy in model_shapes(ring, model[0][inside])]
        dressings = [Dressing(mol, xy, inside) for _, xy in beam[:2]]

        def drawn(k: int, extra: float, shape: np.ndarray, rounds: int) -> tuple[float, np.ndarray, tuple]:
            whole, crowding = dressings[k].on(shape, rounds)
            return round(penalty(mol, whole, skeleton) + crowding + extra, 6), whole, (k, extra, shape)

        quick = [drawn(k, 0.0, shape, 0) for shape in regular for k in range(len(dressings))]
        if not quick or min(f[0] for f in quick) > IRREGULAR:
            quick += [drawn(k, IRREGULAR if regular else 0.0, shape, 0)
                      for shape in _distinct(ring, shapes) for k in range(len(dressings))]
        quick.sort(key=lambda f: f[0])
        refined: list[tuple] = []
        for _, _, how in quick[:2 * KEPT]:
            refined.append(drawn(*how, 2))
            if sum(f[0] <= CLEAN for f in refined) >= ENOUGH:
                break
        beam = [f[:2] for f in sorted(refined, key=lambda f: f[0])[:KEPT]]
    return beam


def penalty(mol: Any, xy: np.ndarray, skeleton: Skeleton) -> float:
    """The penalty of the skeleton, less what the crossings of groups with their own cage count for when it is
    known which bond is in front."""
    found = skeleton.measure(xy)
    if not found.crossings:
        return found.penalty
    settled = sum(skeleton.system[i] != skeleton.system[j] or skeleton.system[i] < 0
                  for i, j in bonds_in_front(mol, xy, skeleton))
    return found.penalty - (FAULT - OVER_CAGE) * settled


def _distinct(ring: Skeleton, shapes: Sequence[np.ndarray]) -> list[np.ndarray]:
    """The most even of the ``shapes``, each only once."""
    rated = sorted(((round(ring.measure(xy).penalty, 6), k) for k, xy in enumerate(shapes)))
    kept: list[tuple[np.ndarray, np.ndarray]] = []
    for _, k in rated:
        gaps = np.linalg.norm(shapes[k][ring.apart[0]] - shapes[k][ring.apart[1]], axis=1)
        if all(len(gaps) == 0 or np.abs(gaps - other).max() > 0.25 for other, _ in kept):
            kept.append((gaps, shapes[k]))
        if len(kept) == DRESSED:
            break
    return [xy for _, xy in kept]


def bonds_in_front(mol: Any, xy: np.ndarray, skeleton: Skeleton) -> list[tuple[int, int]]:
    """(nearer, farther) for every two bonds that cross in ``xy``, as the 3D model has them when it is looked
    at from the side that the drawing shows; a crossing whose depth the model does not settle is left out."""
    crossed = np.argwhere(crossing_table(xy[None], skeleton.pairs)[0]).tolist()
    model = model_of(mol) if crossed else None
    if model is None:
        return []
    points, wrong = model
    out = []
    for edges in ring_systems(skeleton.pairs.tolist()):
        atoms = np.unique(skeleton.pairs[sorted(edges)])
        near = np.isin(skeleton.pairs, atoms).any(axis=1)  # the bonds of the ring system, and of the groups to it
        mine = [(i, j) for i, j in crossed if near[i] and near[j] and (i in edges or j in edges)]
        if not mine:
            continue
        flat, solid = xy[atoms] - xy[atoms].mean(axis=0), points[atoms] - points[atoms].mean(axis=0)
        view, *_ = np.linalg.lstsq(solid, flat, rcond=None)
        look = np.cross(view[:, 0], view[:, 1])
        if np.sqrt(((solid @ view - flat) ** 2).sum(axis=1).mean()) > SAME_VIEW or np.linalg.norm(look) < 1e-6:
            continue
        height = points @ (look / np.linalg.norm(look))
        for i, j in mine:
            if wrong & {*skeleton.pairs[i].tolist(), *skeleton.pairs[j].tolist()}:
                continue
            above = _height(xy, height, skeleton.pairs[i], skeleton.pairs[j])
            if abs(above) > SAME_DEPTH and (i, j) not in out and (j, i) not in out:
                out.append((i, j) if above > 0 else (j, i))
    return out


def _height(xy: np.ndarray, height: np.ndarray, first: np.ndarray, second: np.ndarray) -> float:
    """How far the first bond passes above the second where they cross."""
    (a, b), (c, d) = first, second
    part = np.linalg.solve(np.stack([xy[b] - xy[a], xy[c] - xy[d]], axis=1), xy[c] - xy[a])
    return float(height[a] + part[0] * (height[b] - height[a]) - height[c] - part[1] * (height[d] - height[c]))


def _confusion(ring: Skeleton, views: np.ndarray) -> np.ndarray:
    """A quick rating of many views: bonds that cross, atoms that hide each other, bonds seen end on."""
    a, b = ring.pairs.T
    c, d = ring.apart
    gaps = np.linalg.norm(views[:, c] - views[:, d], axis=-1)
    lengths = np.linalg.norm(views[:, a] - views[:, b], axis=-1)
    return (crossing_table(views, ring.pairs).sum(axis=(1, 2)) + 4.0 * np.maximum(0.0, 0.5 - gaps).sum(axis=1)
            + 4.0 * np.maximum(0.0, 0.6 - lengths).sum(axis=1))


def upright(xy: np.ndarray, pairs: np.ndarray) -> np.ndarray:
    """Turned so that as many bonds as possible stand at multiples of 30 degrees, wider than high."""
    along = xy[pairs[:, 1]] - xy[pairs[:, 0]]
    off = np.exp(12j * np.arctan2(along[:, 1], along[:, 0])).sum()
    wide = np.linalg.svd(xy - xy.mean(axis=0), full_matrices=False)[2][0]
    angle, long_way = -np.angle(off) / 12, math.atan2(wide[1], wide[0])
    angle += math.radians(30) * round((-long_way - angle) / math.radians(30))
    cos, sin = math.cos(angle), math.sin(angle)
    return (xy - xy.mean(axis=0)) @ np.array([[cos, sin], [-sin, cos]])


class Dressing:
    """The groups on one ring system of ``mol``, shaped as in the drawing ``xy`` (bond lengths).

    :meth:`on` puts them on a drawing of the ring system, each turned to the side with the most room.
    """

    def __init__(self, mol: Any, xy: np.ndarray, inside: Sequence[int]):
        self.xy, self.inside = xy, list(inside)
        self.ring = set(self.inside)
        self.near = [[n.GetIdx() for n in a.GetNeighbors()] for a in mol.GetAtoms()]
        self.groups = [(atom, _branch(self.near, atom, first)) for atom in self.inside
                       for first in self.near[atom] if first not in self.ring]
        self.pairs = np.array([(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()])
        text = np.array([a.GetAtomicNum() != 6 or a.GetFormalCharge() != 0 for a in mol.GetAtoms()])
        self.reach = np.where(text, 0.5, 0.4)
        # End groups such as OH, whose hydrogen stands beside the letter.
        self.tails = [(a.GetIdx(), self.near[a.GetIdx()][0]) for a in mol.GetAtoms()
                      if text[a.GetIdx()] and a.GetTotalNumHs() and a.GetDegree() == 1]
        self.corners: dict[int, list[tuple[int, int]]] = {}
        for path in small_rings(len(xy), self.pairs.tolist()):
            for k, at in enumerate(path):
                self.corners.setdefault(at, []).append((path[k - 1], path[(k + 1) % len(path)]))
        self.frames = [self._frame(mol, atom, group) for atom, group in self.groups]

    def near_ring(self, atom: int) -> list[int]:
        """The neighbours of a ring atom in its ring system."""
        return [n for n in self.near[atom] if n in self.ring]

    def _frame(self, mol: Any, atom: int, group: list[int]) -> "_Group":
        """What the rating of a group needs that does not depend on where it stands."""
        mine = np.zeros(len(self.xy), dtype=bool)
        mine[group] = True
        where = {g: k for k, g in enumerate(group)}
        others = np.nonzero(~mine)[0]
        others = others[others != atom]
        bonds = self.pairs[~mine[self.pairs].any(axis=1)]
        start = math.atan2(*(self.xy[group[0]] - self.xy[atom])[::-1])
        cos, sin = math.cos(start), math.sin(start)
        shape = (self.xy[group] - self.xy[group[0]]) @ np.array([[cos, -sin], [sin, cos]]) + (1.0, 0.0)
        turned = None
        bond = mol.GetBondBetweenAtoms(atom, group[0])
        if bond.GetBondType() == Chem.BondType.DOUBLE and len(group) > 1:
            axis, one, other = (self.xy[j] - self.xy[i] for i, j in (
                (atom, group[0]), (atom, self.near_ring(atom)[0]), (group[0], group[1])))
            turned = (float(np.sign((axis[0] * one[1] - axis[1] * one[0]) * (axis[0] * other[1] - axis[1] * other[0]))), 1)
        return _Group(
            turned=turned, shapes=[shape, shape * (1.0, -1.0)] if len(group) > 1 else [shape], others=others, bonds=bonds,
            free=bonds[(bonds != atom).all(axis=1)], loose=others[~np.isin(others, self.near[atom])],
            own=[(where[i], where.get(j, len(group))) for i, j in self.tails if i in where],
            their=np.array([t for t in self.tails if t[0] not in where], dtype=int).reshape(-1, 2),
            inner=[(where[i], where[j]) for i, j in self.pairs.tolist() if i in where and j in where])

    def on(self, core: np.ndarray, rounds: int = 2) -> tuple[np.ndarray, float]:
        """The drawing with the ring system at ``core``, and how much the groups stand in each other's way."""
        whole = self.xy.copy()
        whole[self.inside] = core
        placed = np.zeros(len(whole), dtype=bool)
        placed[self.inside] = True
        cost = [0.0] * len(self.groups)
        for turn in range(rounds + 1):
            moved = False
            for k in sorted(range(len(cost)), key=lambda k: len(self.groups[k][1])) if turn == 0 else range(len(cost)):
                atom, group = self.groups[k]
                spots = self._choices(whole, atom, self.frames[k], turn > 0)
                rated = np.round(self._crowding(whole, placed, atom, group, self.frames[k], spots), 6)
                best = int(np.argmin(rated))
                moved |= bool(np.abs(whole[group] - spots[best]).max() > 1e-6)
                whole[group], placed[group], cost[k] = spots[best], True, float(rated[best])
            if not moved:
                break
        return whole, sum(cost)

    def _choices(self, whole: np.ndarray, atom: int, frame: "_Group", longer: bool) -> np.ndarray:
        """Places for the atoms of a group (choice, atom, 2): between the ring bonds, and all round."""
        ways = sorted(math.atan2(*(whole[n] - whole[atom])[::-1]) for n in self.near_ring(atom))
        gaps = [w + ((ways[(k + 1) % len(ways)] - w) % (2 * math.pi) or 2 * math.pi) / 2 for k, w in enumerate(ways)]
        turns = np.concatenate([gaps, np.radians(np.arange(0, 360, TURN))])
        cos, sin = np.cos(turns), np.sin(turns)
        spin = np.stack([np.stack([cos, sin], axis=1), np.stack([-sin, cos], axis=1)], axis=1)
        return whole[atom] + np.concatenate([np.einsum("mi,kij->kmj", shape + (more, 0.0), spin)
                                             for more in ((0.0, *STRETCH) if longer else (0.0,)) for shape in frame.shapes])

    def _crowding(self, whole: np.ndarray, placed: np.ndarray, atom: int, group: list[int], frame: "_Group",
                  spots: np.ndarray) -> np.ndarray:
        """How badly the group stands at each of the ``spots``."""
        others = frame.others[placed[frame.others]]
        points, wide = whole[others], self.reach[others]
        their = frame.their[placed[frame.their[:, 0]]]
        if len(their):
            points = np.concatenate([points, _label_ends(whole[their[:, 0]], whole[their[:, 1]])])
            wide = np.append(wide, np.full(len(their), LABEL_REACH))
        moved, width = spots, self.reach[group]
        if frame.own:
            base = np.concatenate([spots, np.broadcast_to(whole[atom], (len(spots), 1, 2))], axis=1)
            ends = _label_ends(base[:, [i for i, _ in frame.own]], base[:, [j for _, j in frame.own]])
            moved, width = np.concatenate([spots, ends], axis=1), np.append(width, np.full(len(frame.own), LABEL_REACH))
        away = np.linalg.norm(moved[:, :, None] - points[None, None], axis=-1)
        cost = 6.0 * (np.maximum(0.0, width[:, None] + wide - away) ** 2).sum(axis=(1, 2))
        letter = width > 0.4
        cost += CLASH * ((away < NEAR) & (letter[:, None] | (wide > 0.4))).sum(axis=(1, 2))

        free = whole[frame.free[placed[frame.free].all(axis=1)]]
        off = _to_bonds(moved, free[:, 0], free[:, 1])
        cost += ON_BOND * (np.maximum(0.0, width[:, None] + MARGIN - off) ** 2).sum(axis=(1, 2))
        cost += CLASH * (off[:, letter] < ACROSS).sum(axis=(1, 2))
        loose = frame.loose[placed[frame.loose]]
        off = _to_bonds(whole[loose][None], np.broadcast_to(whole[atom], (len(spots), 1, 2)), spots[:, :1])
        cost += ON_BOND * (np.maximum(0.0, self.reach[loose][:, None] + MARGIN - off) ** 2).sum(axis=(1, 2))
        cost += CLASH * (off[:, self.reach[loose] > 0.4] < ACROSS).sum(axis=(1, 2))

        stem = np.stack([np.broadcast_to(whole[atom], spots[:, 0].shape), spots[:, 0]], axis=1)[:, None]
        cost += CROSSED * _crossings(stem, free).sum(axis=(1, 2))
        if frame.inner:
            bonds = whole[frame.bonds[placed[frame.bonds].all(axis=1)]]
            cost += CROSSED * _crossings(spots[:, np.array(frame.inner)], bonds).sum(axis=(1, 2))

        out = spots[:, 0] - whole[atom]
        if frame.turned:  # a double bond keeps its E/Z geometry
            (kept, ahead), first = frame.turned, whole[self.near_ring(atom)[0]] - whole[atom]
            along = spots[:, ahead] - spots[:, 0]
            cost += 1e3 * ((out[:, 0] * first[1] - out[:, 1] * first[0]) * (
                out[:, 0] * along[:, 1] - out[:, 1] * along[:, 0]) * kept < 0)
        cost += LONGER * np.maximum(0.0, np.linalg.norm(out, axis=1) - 1.0)
        for near in self.near[atom]:
            if placed[near] and near != group[0]:
                along = whole[near] - whole[atom]
                angle = np.degrees(np.arccos(np.clip((out @ along) / max(float(np.linalg.norm(along)), 1e-9), -1, 1)))
                cost += np.maximum(0.0, 65.0 - angle) ** 2 / 500.0
        for x, y in self.corners.get(atom, ()):  # into a small ring of the atom
            u, v = whole[x] - whole[atom], whole[y] - whole[atom]
            turn = u[0] * v[1] - u[1] * v[0]
            cost += INTO_RING * (((u[0] * out[:, 1] - u[1] * out[:, 0]) * turn > 1e-6)
                                 & ((out[:, 0] * v[1] - out[:, 1] * v[0]) * turn > 1e-6))
        return cost


@dataclass
class _Group:
    """One group of a :class:`Dressing`; atoms of its own are counted within the group, the others in the molecule."""
    turned: Optional[tuple[float, int]]  # on a double bond, the sense of its E/Z geometry and the atom that shows it
    shapes: list[np.ndarray]     # with its first bond along x, and mirrored
    others: np.ndarray           # atoms outside, without the one that bears it
    bonds: np.ndarray            # bonds outside
    free: np.ndarray             # of these, the ones that do not end at the atom that bears it
    loose: np.ndarray            # of the atoms outside, the ones not bonded to the atom that bears it
    own: list[tuple[int, int]]   # its end groups with a hydrogen, and the atom each stands on
    their: np.ndarray            # the same outside
    inner: list[tuple[int, int]]  # its bonds


def _label_ends(at: np.ndarray, stem: np.ndarray) -> np.ndarray:
    """Where the hydrogens of end groups such as OH reach: beside the atom, away from the bond."""
    side = np.where(at[..., 0] - stem[..., 0] >= -1e-6, 0.5, -0.5)
    return at + np.stack([side, np.zeros_like(side)], axis=-1)


def _to_bonds(points: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance of (choice, m, 2) points to (n, 2) or (choice, n, 2) line segments: (choice, m, n)."""
    a, b = (x[None] if x.ndim == 2 else x for x in (a, b))
    along = b - a
    offset = points[:, :, None] - a[:, None]
    t = np.clip((offset * along[:, None]).sum(axis=-1) / np.maximum((along * along).sum(axis=-1), 1e-9)[:, None], 0, 1)
    return np.linalg.norm(offset - t[..., None] * along[:, None], axis=-1)


def _crossings(lines: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Which of (choice, m, 2, 2) segments cross which of (n, 2, 2): (choice, m, n)."""
    def side(o, p, q):
        return (p[..., 0] - o[..., 0]) * (q[..., 1] - o[..., 1]) - (p[..., 1] - o[..., 1]) * (q[..., 0] - o[..., 0])

    a, b = lines[:, :, None, 0], lines[:, :, None, 1]
    c, d = others[None, None, :, 0], others[None, None, :, 1]
    return (side(a, b, c) * side(a, b, d) < -1e-9) & (side(c, d, a) * side(c, d, b) < -1e-9)


def _branch(near: Sequence[Sequence[int]], atom: int, first: int) -> list[int]:
    """The atoms of the group that starts with ``first`` on ``atom``, ``first`` in front."""
    group, seen = [first], {atom, first}
    for at in group:
        for other in near[at]:
            if other not in seen:
                seen.add(other)
                group.append(other)
    return group
