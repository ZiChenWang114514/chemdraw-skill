"""How well a flat drawing shows its skeleton: one measure for choosing a layout and for checking a file.

Everything is measured in bond lengths (the median of the drawing). ``faults`` counts what makes a
drawing read as another structure; ``penalty`` ranks drawings that a chemist would rate differently.
"""
from __future__ import annotations

from functools import cached_property
from typing import Iterable, Sequence

import numpy as np

from .constants import NONMETALS

STACKED = 0.12         # unbonded atoms closer than this are printed on one spot
CROWDED = 0.5          # unbonded atoms closer than this are hard to tell apart
ON_BOND = 0.06         # an atom this close to a bond that is not its own seems to be part of it
TOUCHING = 0.4         # an atom this close to a bond of another part seems to touch it
SQUEEZED = 0.36        # a bond shorter than this disappears under a label or a line join
SQUEEZED_GROUP = 0.45  # the same outside the rings, where no view of a cage foreshortens a bond
STRETCHED = 2.6        # a bond longer than this does not read as one bond
STRETCHED_ELASTIC = 3.0  # the same for a bond of a metal, which has to get out from between bulky ligands
FLAT_RING = 0.12       # area of a small ring, as part of the regular polygon with the same outline
SMALL_RING = 8
FAULT = 12.0           # penalty of anything that makes the drawing read as another structure


def small_rings(count: int, pairs: Sequence[tuple[int, int]]) -> list[tuple[int, ...]]:
    """A shortest ring through every bond, up to ``SMALL_RING`` atoms, each as an ordered path."""
    around: list[list[int]] = [[] for _ in range(count)]
    for a, b in pairs:
        around[a].append(b)
        around[b].append(a)
    rings: dict[frozenset, tuple[int, ...]] = {}
    for a, b in pairs:
        came_from, level = {a: a}, [a]
        for _ in range(SMALL_RING - 1):
            level = [(node, near) for node in level for near in around[node] if (node, near) != (a, b)]
            for node, near in level:
                came_from.setdefault(near, node)
            if b in came_from:
                break
            level = list(dict.fromkeys(near for node, near in level if came_from[near] == node and near != a))
        if b in came_from:
            ring = [b]
            while ring[-1] != a:
                ring.append(came_from[ring[-1]])
            rings.setdefault(frozenset(ring), tuple(ring))
    return list(rings.values())


def ring_systems(pairs: Sequence[tuple]) -> list[set[int]]:
    """Bond numbers of every fused or bridged ring system (biconnected components with a cycle).

    Iterative, since a polymer chain can be long.
    """
    around: dict = {}
    for k, (a, b) in enumerate(pairs):
        around.setdefault(a, []).append((b, k))
        around.setdefault(b, []).append((a, k))
    order: dict = {}
    low: dict = {}
    systems: list = []
    for root in around:
        if root in order:
            continue
        order[root] = low[root] = len(order)
        path, edges = [(root, None, iter(around[root]))], []
        while path:
            node, via, neighbours = path[-1]
            step = next(neighbours, None)
            if step is None:
                path.pop()
                if path:
                    parent = path[-1][0]
                    low[parent] = min(low[parent], low[node])
                    if low[node] >= order[parent]:
                        system = set(edges[edges.index(via):])
                        del edges[edges.index(via):]
                        if len(system) > 1:
                            systems.append(system)
                continue
            other, k = step
            if k == via:
                continue
            if other not in order:
                order[other] = low[other] = len(order)
                edges.append(k)
                path.append((other, k, iter(around[other])))
            elif order[other] < order[node]:
                edges.append(k)
                low[node] = min(low[node], order[other])
    return systems


class Skeleton:
    """Atoms 0..count-1 and the bonds between them; ``measure`` rates coordinates for them.

    ``in_front`` lists pairs of bond numbers that the drawing declares to pass over each other. A ring
    system with such a pair is a perspective drawing: its atoms may share a spot and its rings lie flat.
    ``elastic`` are the bond numbers that are often drawn longer than the rest, those of a metal.
    """

    def __init__(self, count: int, pairs: Sequence[tuple[int, int]],
                 in_front: Iterable[tuple[int, int]] = (), elastic: Iterable[int] = ()):
        self.count = count
        self.pairs = np.array(pairs, dtype=int).reshape(-1, 2)
        self.in_front = {frozenset(p) for p in in_front}
        self.elastic = np.zeros(len(self.pairs), dtype=bool)
        self.elastic[list(elastic)] = True
        self.system = np.full(len(self.pairs), -1)
        perspective = np.zeros(count, dtype=bool)
        for number, edges in enumerate(ring_systems(pairs)):
            self.system[list(edges)] = number
            if any(p <= edges for p in self.in_front):
                perspective[self.pairs[list(edges)].ravel()] = True
        self.perspective = perspective
        self.rings = small_rings(count, pairs)
        joined = np.zeros((count, count), dtype=bool)
        joined[self.pairs[:, 0], self.pairs[:, 1]] = joined[self.pairs[:, 1], self.pairs[:, 0]] = True
        self.apart = np.triu(~joined, 1).nonzero()
        around: list[list[int]] = [[] for _ in range(count)]
        for a, b in self.pairs.tolist():
            around[a].append(b)
            around[b].append(a)
        self.angles = np.array([(x, i, y) for i, near in enumerate(around)
                                for k, x in enumerate(near) for y in near[k + 1:]], dtype=int).reshape(-1, 3)

    @classmethod
    def of(cls, mol) -> "Skeleton":
        """The skeleton of an RDKit molecule."""
        return cls(mol.GetNumAtoms(), [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()],
                   elastic=[b.GetIdx() for b in mol.GetBonds()
                            if not {b.GetBeginAtom().GetAtomicNum(), b.GetEndAtom().GetAtomicNum()} <= NONMETALS | {0}])

    def measure(self, points) -> "Measure":
        return Measure(self, np.asarray(points, dtype=float).reshape(-1, np.shape(points)[-1])[:, :2])

    def touching(self, points) -> int:
        """How often an atom comes close to a bond of another ring system or chain without lying on it."""
        xy, pairs = np.asarray(points, dtype=float)[:, :2], self.pairs
        if not len(pairs):
            return 0
        xy = xy / _unit(xy, pairs)
        start, along = xy[pairs[:, 0]], xy[pairs[:, 1]] - xy[pairs[:, 0]]
        part = np.clip(((xy[None] - start[:, None]) * along[:, None]).sum(axis=2)
                       / np.maximum((along ** 2).sum(axis=1), 1e-9)[:, None], 0.0, 1.0)
        near = np.linalg.norm(xy[None] - start[:, None] - part[..., None] * along[:, None], axis=2) < TOUCHING
        near[np.arange(len(pairs)), pairs[:, 0]] = near[np.arange(len(pairs)), pairs[:, 1]] = False
        for number in set(self.system.tolist()) - {-1}:  # a bridge may pass its own ring system
            own = self.system == number
            near[np.ix_(own, np.unique(pairs[own]))] = False
        return int(near.sum())

    def relaxed(self, points, steps: int = 300, disturb: bool = True) -> np.ndarray:
        """``points`` evened out: bonds to one length, small rings to regular ones, other atoms apart.

        Damped springs. The result is in bond lengths and may still have bonds that cross. ``points`` may
        be a stack of drawings. Without ``disturb`` a symmetric drawing stays symmetric.
        """
        xy = np.asarray(points, dtype=float)[..., :2]
        ends = self.pairs[:, 0], self.pairs[:, 1]
        if len(self.pairs):
            lengths = np.linalg.norm(xy[..., ends[0], :] - xy[..., ends[1], :], axis=-1)
            unit = np.sort(lengths, axis=-1)[..., lengths.shape[-1] // 2]
            xy = xy / np.where(unit > 0, unit, 1.0)[..., None, None]
        if disturb:
            # Atoms on one spot have no direction to part in; a small fixed disturbance gives them one.
            xy = xy + np.random.default_rng(3).normal(scale=0.02, size=xy.shape[-2:])
        rest, strength, free = self._springs
        limit = np.where(free, 0.0, np.inf)
        speed = np.zeros_like(xy)
        for _ in range(steps):
            square = (xy * xy).sum(axis=-1)
            gap = square[..., :, None] + square[..., None, :] - 2.0 * (xy @ xy.swapaxes(-1, -2))
            size = np.sqrt(np.maximum(gap, 1e-12))
            pull = strength * np.minimum(size - rest, limit) / size  # an atom moves along the lines to the others
            speed = 0.8 * speed - 0.12 * (pull.sum(axis=-1)[..., None] * xy - pull @ xy)
            xy = xy + speed
        return xy

    @cached_property
    def _springs(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Rest length and strength between every two atoms, and which of them only push."""
        springs = {tuple(sorted(p)): (1.0, 1.0) for p in self.pairs.tolist()}
        for ring in sorted(self.rings, key=len):
            n = len(ring)
            for k in range(n):
                for m in range(k + 2, n):
                    chord = np.sin(np.pi * (m - k) / n) / np.sin(np.pi / n)
                    springs.setdefault(tuple(sorted((ring[k], ring[m]))), (chord, 0.35))
        rest, strength = np.full((self.count, self.count), 1.05), np.full((self.count, self.count), 0.6)
        free = np.ones((self.count, self.count), dtype=bool)
        for (a, b), (length, stiffness) in springs.items():
            rest[a, b] = rest[b, a] = length
            strength[a, b] = strength[b, a] = stiffness
            free[a, b] = free[b, a] = False
        np.fill_diagonal(strength, 0.0)
        return rest, strength, free


def _unit(xy: np.ndarray, pairs: np.ndarray) -> float:
    if not len(pairs):
        return 1.0
    lengths = np.sort(np.linalg.norm(xy[pairs[:, 0]] - xy[pairs[:, 1]], axis=1))
    return float(lengths[len(lengths) // 2]) or 1.0


class Measure:
    """What is wrong with one set of coordinates."""

    def __init__(self, skeleton: Skeleton, xy: np.ndarray):
        pairs, solid = skeleton.pairs, ~skeleton.perspective
        xy = xy / _unit(xy, pairs)
        self.lengths = np.linalg.norm(xy[pairs[:, 0]] - xy[pairs[:, 1]], axis=1)
        free = (skeleton.system < 0) & ~skeleton.elastic
        self.squeezed = int((self.lengths < np.where(free, SQUEEZED_GROUP, SQUEEZED)).sum())
        self.stretched = int((self.lengths > np.where(skeleton.elastic, STRETCHED_ELASTIC, STRETCHED)).sum())

        first, second = skeleton.apart
        gaps = np.linalg.norm(xy[first] - xy[second], axis=1)[solid[first] | solid[second]]
        self.stacked = int((gaps < STACKED).sum())
        self.crowded = int((gaps < CROWDED).sum()) - self.stacked
        tightness = float(np.maximum(0.0, CROWDED - gaps).sum())

        crossed = self._crossed_bonds(skeleton, xy)
        same = [skeleton.system[i] >= 0 and skeleton.system[i] == skeleton.system[j] for i, j in crossed]
        self.bridge_crossings = int(sum(same))              # a bridge drawn over its own ring system
        self.crossings = len(crossed) - int(sum(same))      # anything else drawn across another part

        self.atoms_on_bonds: list[int] = []  # one entry for every bond the atom lies on
        if len(pairs):
            start, along = xy[pairs[:, 0]], xy[pairs[:, 1]] - xy[pairs[:, 0]]
            size = np.maximum(np.linalg.norm(along, axis=1), 1e-6)[:, None]
            offset = xy[None, :, :] - start[:, None, :]
            down = (offset * along[:, None, :]).sum(axis=2) / size
            away = np.abs(offset[..., 0] * along[:, None, 1] - offset[..., 1] * along[:, None, 0]) / size
            hit = (down > STACKED) & (down < size - STACKED) & (away < ON_BOND)
            hit[np.arange(len(pairs)), pairs[:, 0]] = hit[np.arange(len(pairs)), pairs[:, 1]] = False
            hit &= solid[None, :] | solid[pairs].any(axis=1)[:, None]
            self.atoms_on_bonds = hit.nonzero()[1].tolist()

        shapes = []
        for ring in skeleton.rings:
            atoms = list(ring)
            if solid[atoms].any():
                shapes.append(_roundness(xy[atoms]))
        self.flat_rings = sum(q < FLAT_RING for q in shapes)

        a, i, b = skeleton.angles.T
        u, v = xy[a] - xy[i], xy[b] - xy[i]
        size = np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-9)
        degrees = np.degrees(np.arccos(np.clip((u * v).sum(axis=1) / size, -1.0, 1.0)))

        self.faults = (self.stacked + self.crossings + len(self.atoms_on_bonds) + self.squeezed
                       + self.stretched + self.flat_rings)
        off = np.log(np.maximum(self.lengths, 0.05))
        spread = np.maximum(0.0, np.where(skeleton.elastic, -off, np.abs(off)) - 0.1).sum()
        # Rounded, so that equal drawings are equal whatever the last digits of the platform's arithmetic.
        self.penalty = round(float(FAULT * self.faults + 6.0 * tightness + 2.0 * self.crowded
                             + 1.5 * self.bridge_crossings + 2.0 * spread
                             + 2.0 * sum(max(0.0, 0.85 - q) for q in shapes)
                             + np.maximum(0.0, 40.0 - degrees).sum() / 10.0), 3)

    @staticmethod
    def _crossed_bonds(skeleton: Skeleton, xy: np.ndarray) -> list[tuple[int, int]]:
        return [(k, j) for k, j in np.argwhere(crossing_table(xy[None], skeleton.pairs)[0]).tolist()
                if frozenset((k, j)) not in skeleton.in_front]


def crossing_table(views: np.ndarray, pairs: np.ndarray) -> np.ndarray:
    """For a stack of drawings, which bond crosses which: (drawing, bond, later bond)."""
    a, b = views[:, pairs[:, 0]], views[:, pairs[:, 1]]
    line = (b - a)[:, :, None]

    def beside(points):  # on which side of every bond the points lie
        off = points[:, None] - a[:, :, None]
        return line[..., 0] * off[..., 1] - line[..., 1] * off[..., 0]

    parted = beside(a) * beside(b) < -1e-9
    shared = (pairs[:, None, :, None] == pairs[None, :, None, :]).any(axis=(2, 3))
    return np.triu(parted & parted.transpose(0, 2, 1) & ~shared, 1)


def _roundness(corners: np.ndarray) -> float:
    """Area of a polygon as part of the regular one with as many corners and the same outline."""
    x, y = corners.T
    area = abs(float(x @ np.roll(y, -1) - y @ np.roll(x, -1))) / 2.0
    outline = float(np.hypot(x - np.roll(x, -1), y - np.roll(y, -1)).sum())
    n = len(corners)
    return area * 4.0 * n * float(np.tan(np.pi / n)) / max(outline * outline, 1e-9)
