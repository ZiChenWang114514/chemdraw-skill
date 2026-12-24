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

from .declash import CLASH, GOOD
from ..chemistry_semantics import ATROPISOMERS, is_metal
from ..depiction_geometry import FAULT, SMALL_RING, Skeleton, crossing_table, ring_systems, small_rings

BOND = 1.5             # Angstrom, RDKit's depiction bond length
LARGEST_MODEL = 80     # atoms of a ring system and on it; embedding more takes too long
LOOSE_MODELS = 8       # models tried of a cage that cannot be made in the given configuration
MODELS = (7, 23, 51)   # seeds of the 3D models of a cage, the first alone unless its drawings all clash
VIEWS = 200            # directions from which the 3D model is looked at
EVENED = 40            # of these, how many are evened out
RADIAL_STARTS = 10     # ways to push the atoms of a repeated unit in or out before it is evened out
WIDENED = (0.5, 1.0)   # how far the centre of a ring of equal units is opened, for groups that point inwards
TURN = 15              # degrees between the directions tried for a group
BULKY = 15             # a group of more atoms only stands between the bonds of the ring
DRESSED = 60           # different shapes of a ring system on which the groups are arranged
INTO_RING = 2.5        # cost of a group that points into a ring; a bond crossed costs CROSSED
CROSSED = 8.0
ON_BOND = 10.0         # cost, times the square of the overlap, of a letter on a bond
STRETCH, LONGER = (0.25, 0.5), 1.5  # a longer bond brings a group out of a cage; its cost per bond length
OVER_CAGE = 6.0        # penalty of a group that passes over or under a bond of its cage, in place of FAULT
ROOMIER, LARGER = 1.3, 3.0  # a cage in perspective may be drawn this much larger, so that OH fits into it; its cost
TOUCH = 1.6            # atoms farther apart than this have nothing to do with each other, with their labels
MARGIN = 0.1           # more room between a letter and a bond than between two letters
NEAR, ACROSS = 0.68, 0.27  # a letter this close to an atom or a bond clashes with it
LABEL_REACH = 0.45     # radius of the hydrogen of OH beside its letter
REGULAR = 8.0          # a ring of equal units with a smaller penalty and few clashes needs no view of a model
IRREGULAR = 2.5        # penalty of a ring of equal units that is not drawn with its symmetry
FORMS = 4              # forms of a group, its end turned over its first two single bonds or not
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
    around: list[list[int]] = [[] for _ in range(ring.count)]
    for a, b in ring.pairs.tolist():
        around[a].append(b)
        around[b].append(a)
    if not ring.count:
        return None
    best = None
    graph.GetAtomWithIdx(0).SetIsotope(1)
    graph.GetAtomWithIdx(around[0][0]).SetIsotope(2)
    for start in range(1, ring.count):
        for ahead in around[start]:
            moved = Chem.RWMol(graph)
            for atom in moved.GetAtoms():
                atom.SetIsotope({start: 1, ahead: 2}.get(atom.GetIdx(), 0))
            image = moved.GetSubstructMatch(graph)
            found = _units(ring, around, image) if image else None
            if found and (best is None or found[2] > best[2]):
                best = found
    return best


def _units(ring: Skeleton, around: Sequence[Sequence[int]],
           image: Sequence[int]) -> Optional[tuple[np.ndarray, np.ndarray, int]]:
    """The units that a mapping of the ring system on itself moves to each other, as in :func:`_repeated_unit`.

    Where the mapping also turns units over, as the phenylenes of a ring of them, that part of it is left out.
    """
    size, atom = 1, image[0]
    while atom != 0:
        atom, size = image[atom], size + 1
    if size < 3 or ring.count % size:
        return None
    place, unit = np.full(ring.count, -1), np.zeros(ring.count, dtype=int)
    following = np.zeros(ring.count, dtype=int)
    todo, kinds = [0], 0
    while todo:  # one connected unit, and with it its images
        atom = todo.pop(0)
        if place[atom] >= 0:
            continue
        images = [atom]
        while len(images) < size:
            images.append(image[images[-1]])
        if len(set(images)) < size or (place[images] >= 0).any():
            return None
        place[images], unit[images], following[images] = kinds, range(size), images[1:] + images[:1]
        kinds += 1
        todo += around[atom]
    a, b = ring.pairs.T
    if {frozenset(p) for p in ring.pairs.tolist()} != {frozenset(p) for p in following[ring.pairs].tolist()}:
        return None
    step = (unit[b] - unit[a]) % size
    for k in range(1, size // 2 + 1):  # number the units in the order they are joined
        if math.gcd(k, size) == 1 and np.isin(step, (0, k, size - k)).all():
            return place, unit * pow(k, -1, size) % size, size
    return None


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
    shapes = ring.relaxed(np.stack([out * np.cos(angle), out * np.sin(angle)], axis=-1), steps, disturb=False)
    shapes = shapes - shapes.mean(axis=1, keepdims=True)
    away = np.linalg.norm(shapes, axis=-1, keepdims=True)
    rim = away.max(axis=1, keepdims=True)
    return [shape for more in (0.0, *WIDENED) for shape in shapes * (1 + more * (1 - away / rim) / np.maximum(away, 0.1))]


def _spread_out(model: Any) -> bool:
    """Give a closed cage such as C60, which cannot be embedded, a start for the force field: the first three
    vibrations of its graph are its positions on a sphere, and what it carries stands outside. Not for a molecule
    with stereocentres."""
    pairs = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in model.GetBonds()]
    cage = sorted({atom for edges in ring_systems(pairs) for k in edges for atom in pairs[k]})
    joined = Chem.GetAdjacencyMatrix(model).astype(float)
    walls = joined[np.ix_(cage, cage)]
    if (any(a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED for a in model.GetAtoms())
            or len(cage) < 20 or (walls.sum(axis=0) < 3).sum() > len(cage) // 10):
        return False
    points = np.zeros((len(joined), 3))
    points[cage] = np.linalg.eigh(np.diag(walls.sum(axis=0)) - walls)[1][:, 1:4]
    inside, placed = set(cage), list(cage)
    points *= BOND / np.median([np.linalg.norm(points[a] - points[b]) for a, b in pairs if a in inside and b in inside])
    for atom in placed:
        others = [int(i) for i in np.nonzero(joined[atom])[0] if i not in inside]
        for k, other in enumerate(others):  # side by side, so that none stands on another
            out = points[atom] / max(float(np.linalg.norm(points[atom])), 1e-6)
            aside = np.cross(out, np.eye(3)[int(np.argmin(np.round(np.abs(out), 6)))])
            points[other] = points[atom] + BOND * out + (k - (len(others) - 1) / 2) * BOND * aside
            inside.add(other)
            placed.append(other)
    conf = Chem.Conformer(len(points))
    for i, point in enumerate(points.tolist()):
        conf.SetAtomPosition(i, point)
    model.RemoveAllConformers()
    model.AddConformer(conf)
    return True


def _loosely_embedded(model: Any, seed: int) -> Optional[frozenset]:
    """Embed a cage too strained for its given configuration; returns the stereocentres that came out wrong."""
    settings = AllChem.ETKDGv3()
    settings.maxIterations, settings.enforceChirality, settings.useRandomCoords = 5, False, True
    given = [a.GetChiralTag() for a in model.GetAtoms()]
    best = None
    for settings.randomSeed in range(seed - MODELS[0] + 1, seed - MODELS[0] + 1 + LOOSE_MODELS):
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
def _model(binary: bytes, seed: int) -> Optional[tuple[np.ndarray, frozenset]]:
    mol = Chem.Mol(binary)
    wrong: Optional[frozenset] = frozenset()
    try:
        Chem.SanitizeMol(mol)
        model = Chem.AddHs(mol)
        # Either way round an axis gives the same views, and the wedge is chosen for the view. The embedding of
        # a given axis often fails.
        for bond in model.GetBonds():
            if bond.GetStereo() in ATROPISOMERS:
                bond.SetStereo(Chem.BondStereo.STEREONONE)
                for end in (bond.GetBeginAtom(), bond.GetEndAtom()):
                    for near in end.GetBonds():
                        near.SetBondDir(Chem.BondDir.NONE)
        settings = AllChem.ETKDGv3()
        settings.randomSeed, settings.maxIterations = seed, 5
        if AllChem.EmbedMolecule(model, settings) != 0 and not _spread_out(model):
            wrong = _loosely_embedded(model, seed)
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


def model_of(mol: Any, inside: Sequence[int], seed: int = MODELS[0]) -> Optional[tuple[np.ndarray, frozenset]]:
    """A 3D model of the ring system with the atoms ``inside`` and the atoms on it: the positions of the atoms of
    ``mol``, in bond lengths (not a number for the others), and the stereocentres that are not as given. None when
    no model can be made.

    ``seed`` picks the model among the ones a cage can be embedded as: another one puts the groups on it
    elsewhere, which is worth trying when every view of the first leaves two labels on top of each other.
    """
    ring = set(map(int, inside))
    around = {n.GetIdx() for i in ring for n in mol.GetAtomWithIdx(i).GetNeighbors()} - ring
    kept = sorted(ring | around)
    if len(kept) > LARGEST_MODEL:
        return None
    part = Chem.RWMol(mol)
    part.RemoveAllConformers()
    for i in sorted(around):  # an end group, its other bonds replaced by hydrogens
        atom = part.GetAtomWithIdx(i)
        atom.SetIsAromatic(False)
        atom.SetNoImplicit(False)
        atom.SetNumExplicitHs(0)
        atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for bond in list(part.GetBonds()):
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if a in around and b in around:
            part.RemoveBond(a, b)
        elif (a in around) != (b in around):
            bond.SetStereo(Chem.BondStereo.STEREONONE)
    for i in reversed(range(mol.GetNumAtoms())):
        if i not in ring and i not in around:
            part.RemoveAtom(i)
    found = _model(part.GetMol().ToBinary(), seed)
    if found is None:
        return None
    points = np.full((mol.GetNumAtoms(), 3), np.nan)
    points[kept] = found[0]
    return points, frozenset(kept[i] for i in found[1])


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
             look_again: bool, seed: int = MODELS[0]) -> list[tuple[float, np.ndarray]]:
    """(penalty, drawing) of ``mol`` with its hard ring systems laid out anew and the groups on them turned to a
    free side, the best first.

    ``starts`` are drawings in bond lengths. A ring system is hard when its own penalty exceeds ``uneven``. With
    ``look_again`` such a system is evened out and seen from other sides as well; without, all are taken as they
    are and only their groups arranged. ``seed`` is the 3D model the views of a cage come from.
    """
    starts = sorted(starts, key=lambda xy: penalty(mol, xy, skeleton))
    systems = []
    for inside, ring in _parts(skeleton):
        if any(is_metal(mol.GetAtomWithIdx(a)) for a in inside):
            continue  # where the ligands of a metal stand shows its geometry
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
        dressings = [Dressing(mol, xy, inside) for _, xy in beam[:2]]
        clashes = dressings[0].clashes
        if hard and look_again and all(ring.measure(xy).penalty + clashes(xy) > REGULAR for xy in regular):
            shapes += [upright(ring.relaxed(xy), ring.pairs) for xy in list(shapes)]
            model = model_of(mol, inside, seed)
            if model is not None:
                shapes += [upright(xy, ring.pairs) for xy in model_shapes(ring, model[0][inside])]

        def drawn(k: int, extra: float, shape: np.ndarray, rounds: int) -> tuple[float, np.ndarray, tuple]:
            whole, crowding = dressings[k].on(shape, rounds)
            crowding += clashes(shape) + extra
            return round(penalty(mol, whole, skeleton) + crowding, 6), whole, (k, extra, shape)

        quick = [drawn(k, 0.0, shape, 0) for shape in regular for k in range(len(dressings))]
        if not quick or min(f[0] for f in quick) > IRREGULAR:
            extra, shapes = IRREGULAR if regular else 0.0, _distinct(ring, shapes)
            quick += [drawn(k, extra, shape, 0) for shape in shapes for k in range(len(dressings))]
            if hard and look_again and dressings[0].groups:
                quick += [drawn(0, extra + LARGER, shape * ROOMIER, 0) for shape in shapes
                          if ring.measure(shape).bridge_crossings]
        quick.sort(key=lambda f: f[0])
        refined: list[tuple] = []
        for _, _, how in quick[:2 * KEPT]:
            refined.append(drawn(*how, 2))
            if sum(f[0] <= CLEAN for f in refined) >= ENOUGH:
                break
        beam = [f[:2] for f in sorted(refined, key=lambda f: f[0])[:KEPT]]
    if look_again and beam[0][0] > GOOD:  # evened out as a whole, the groups and the cage make room for each other
        whole = skeleton.relaxed(np.stack([xy for _, xy in beam]))
        beam += [(penalty(mol, xy, skeleton) + dressings[0].crowding(xy) + clashes(xy[inside]), xy) for xy in whole]
    beam.sort(key=lambda f: round(f[0], 6))
    apart = [f for k, f in enumerate(beam) if all(np.abs(f[1] - other).max() > 0.05 for _, other in beam[:k])]
    return apart[:KEPT]


def _parts(skeleton: Skeleton) -> list[tuple[list[int], Skeleton]]:
    """The atoms and the skeleton of every ring system, the largest first."""
    found = []
    for edges in sorted(ring_systems(skeleton.pairs.tolist()), key=lambda e: (-len(e), min(e))):
        inside = sorted({int(a) for k in edges for a in skeleton.pairs[k]})
        number = {a: i for i, a in enumerate(inside)}
        found.append((inside, Skeleton(
            len(inside), [(number[a], number[b]) for a, b in skeleton.pairs[sorted(edges)].tolist()],
            elastic=[i for i, k in enumerate(sorted(edges)) if skeleton.elastic[k]])))
    return found


def ring_penalty(xy: np.ndarray, skeleton: Skeleton) -> float:
    """The penalty of the worst ring system by itself."""
    return max((ring.measure(xy[inside]).penalty for inside, ring in _parts(skeleton)), default=0.0)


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
    out: list[tuple[int, int]] = []
    for edges in ring_systems(skeleton.pairs.tolist()):
        atoms = np.unique(skeleton.pairs[sorted(edges)])
        near = np.isin(skeleton.pairs, atoms).any(axis=1)  # the bonds of the ring system, and of the groups to it
        mine = [(i, j) for i, j in crossed if near[i] and near[j] and (i in edges or j in edges)]
        model = model_of(mol, atoms) if mine else None
        if model is None:
            continue
        points, wrong = model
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

    def clashes(self, core: np.ndarray) -> float:
        """The cost of the letters of the ring system that stand on each other or on its bonds in ``core``."""
        number = {a: i for i, a in enumerate(self.inside)}
        lines = np.array([(number[a], number[b]) for a, b in self.pairs.tolist() if a in number and b in number])
        letters = np.nonzero(self.reach[self.inside] > 0.4)[0]
        if not len(letters):
            return 0.0
        off = _to_bonds(core[letters][None], core[lines[:, 0]], core[lines[:, 1]])[0]
        gaps = np.linalg.norm(core[letters][:, None] - core[letters][None], axis=-1)
        off = off[(letters[:, None, None] != lines[None]).all(axis=2)]
        return float(CLASH * ((off < ACROSS).sum() + np.triu(gaps < NEAR, 1).sum())
                     + ON_BOND * (np.maximum(0.0, 0.5 + MARGIN - off) ** 2).sum())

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
        bonds = ~mine[self.pairs].any(axis=1)
        start = math.atan2(*(self.xy[group[0]] - self.xy[atom])[::-1])
        cos, sin = math.cos(start), math.sin(start)
        shape = (self.xy[group] - self.xy[group[0]]) @ np.array([[cos, -sin], [sin, cos]]) + (1.0, 0.0)
        turned = None
        bond = mol.GetBondBetweenAtoms(atom, group[0])
        if bond.GetBondType() == Chem.BondType.DOUBLE and len(group) > 1:
            axis, one, other = (self.xy[j] - self.xy[i] for i, j in (
                (atom, group[0]), (atom, self.near_ring(atom)[0]), (group[0], group[1])))
            turned = (float(np.sign((axis[0] * one[1] - axis[1] * one[0]) * (axis[0] * other[1] - axis[1] * other[0]))), 1)
        shapes = self._bent(mol, atom, group, shape) if len(group) > 2 else [shape]
        return _Group(
            turned=turned, shapes=[form * (1.0, side) for form in shapes for side in ((1.0, -1.0) if len(group) > 1 else (1.0,))],
            others=others, bonds=bonds,
            free=bonds & (self.pairs != atom).all(axis=1), loose=others[~np.isin(others, self.near[atom])],
            own=[(where[i], where.get(j, len(group))) for i, j in self.tails if i in where],
            their=np.array([t for t in self.tails if t[0] not in where], dtype=int).reshape(-1, 2),
            inner=[(where[i], where[j]) for i, j in self.pairs.tolist() if i in where and j in where])

    def _bent(self, mol: Any, atom: int, group: list[int], shape: np.ndarray) -> list[np.ndarray]:
        """The group as it is, and with its end turned over its first single bonds."""
        where = {g: k for k, g in enumerate(group)}
        found = [shape]
        for a, b in ((a, b) for a in group for b in self.near[a] if where.get(b, -1) > where[a]):
            end = [where[i] for i in _branch(self.near, a, b)[1:] if i in where]
            if (not end or where[a] in end or mol.GetBondBetweenAtoms(a, b).IsInRing()
                    or mol.GetBondBetweenAtoms(a, b).GetBondType() != Chem.BondType.SINGLE):
                continue
            for form in list(found):
                axis = form[where[b]] - form[where[a]]
                axis = axis / max(float(np.linalg.norm(axis)), 1e-9)
                off = form[end] - form[where[a]]
                bent = form.copy()
                bent[end] = form[where[a]] + 2 * (off @ axis)[:, None] * axis - off
                found.append(bent)
            if len(found) == FORMS:
                break
        return found

    def on(self, core: np.ndarray, rounds: int = 2) -> tuple[np.ndarray, float]:
        """The drawing with the ring system at ``core``, and how much the groups stand in each other's way.

        Where they end up crossing something, they are placed once more in the opposite order.
        """
        smallest = sorted(range(len(self.groups)), key=lambda k: len(self.groups[k][1]))
        found = self._settled(core, rounds, smallest)
        if rounds and found[1] > CROSSED:
            found = min(found, self._settled(core, rounds, smallest[::-1]), key=lambda f: round(f[1], 6))
        return found

    def _settled(self, core: np.ndarray, rounds: int, order: list[int]) -> tuple[np.ndarray, float]:
        whole = self.xy.copy()
        whole[self.inside] = core
        placed = np.zeros(len(whole), dtype=bool)
        placed[self.inside] = True
        cost = [0.0] * len(self.groups)
        for turn in range(rounds + 1):
            moved = False
            for k in order:
                atom, group = self.groups[k]
                spots = self._choices(whole, atom, self.frames[k], rounds > 0)
                rated = np.round(self._crowding(whole, placed, atom, group, self.frames[k], spots), 6)
                best = int(np.argmin(rated))
                moved |= bool(np.abs(whole[group] - spots[best]).max() > 1e-6)
                whole[group], placed[group], cost[k] = spots[best], True, float(rated[best])
            if not moved:
                break
        return whole, sum(cost)

    def crowding(self, whole: np.ndarray) -> float:
        """How much the groups stand in each other's way in the drawing ``whole``."""
        placed = np.ones(len(whole), dtype=bool)
        return sum(float(self._crowding(whole, placed, atom, group, frame, whole[group][None])[0])
                   for (atom, group), frame in zip(self.groups, self.frames))

    def _choices(self, whole: np.ndarray, atom: int, frame: "_Group", longer: bool) -> np.ndarray:
        """Places for the atoms of a group (choice, atom, 2): between the ring bonds, and all round."""
        ways = sorted(math.atan2(*(whole[n] - whole[atom])[::-1]) for n in self.near_ring(atom))
        gaps = [w + ((ways[(k + 1) % len(ways)] - w) % (2 * math.pi) or 2 * math.pi) / 2 for k, w in enumerate(ways)]
        bulky = len(frame.shapes[0]) > BULKY
        turns = np.concatenate([gaps, [] if bulky else np.radians(np.arange(0, 360, TURN))])
        cos, sin = np.cos(turns), np.sin(turns)
        spin = np.stack([np.stack([cos, sin], axis=1), np.stack([-sin, cos], axis=1)], axis=1)
        longer &= not bulky
        return whole[atom] + np.concatenate([np.einsum("mi,kij->kmj", shape + (more, 0.0), spin)
                                             for more in ((0.0, *STRETCH) if longer else (0.0,)) for shape in frame.shapes[:None if longer else 2]])

    def _crowding(self, whole: np.ndarray, placed: np.ndarray, atom: int, group: list[int], frame: "_Group",
                  spots: np.ndarray) -> np.ndarray:
        """How badly the group stands at each of the ``spots``."""
        # Nothing farther away than this from the atom that bears the group can touch it.
        far = np.linalg.norm(whole - whole[atom], axis=1) - np.linalg.norm(spots - whole[atom], axis=-1).max()
        close = placed & (far < TOUCH)
        lines = placed[self.pairs].all(axis=1) & (
            far[self.pairs].min(axis=1) < TOUCH + np.linalg.norm(whole[self.pairs[:, 0]] - whole[self.pairs[:, 1]], axis=1))
        others = frame.others[close[frame.others]]
        points, wide = whole[others], self.reach[others]
        their = frame.their[close[frame.their[:, 0]]]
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

        free = whole[self.pairs[lines & frame.free]]
        off = _to_bonds(moved, free[:, 0], free[:, 1])
        cost += ON_BOND * (np.maximum(0.0, width[:, None] + MARGIN - off) ** 2).sum(axis=(1, 2))
        cost += CLASH * (off[:, letter] < ACROSS).sum(axis=(1, 2))
        loose = frame.loose[close[frame.loose]]
        off = _to_bonds(whole[loose][None], np.broadcast_to(whole[atom], (len(spots), 1, 2)), spots[:, :1])
        cost += ON_BOND * (np.maximum(0.0, self.reach[loose][:, None] + MARGIN - off) ** 2).sum(axis=(1, 2))
        cost += CLASH * (off[:, self.reach[loose] > 0.4] < ACROSS).sum(axis=(1, 2))

        stem = np.stack([np.broadcast_to(whole[atom], spots[:, 0].shape), spots[:, 0]], axis=1)[:, None]
        cost += CROSSED * _crossings(stem, free).sum(axis=(1, 2))
        if frame.inner:
            bonds = whole[self.pairs[lines & frame.bonds]]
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
    shapes: list[np.ndarray]     # with its first bond along x, and mirrored; then the same with its end turned over
    others: np.ndarray           # atoms outside, without the one that bears it
    bonds: np.ndarray            # which bonds are outside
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
