"""Catalytic-cycle layout: circles of intermediates that touch, and what stands beside them.

Every step on a circle is an arc of it. The species that carries on to the next step stands on the
circle; the step's other substrates and products stand outside its arc, joined to it by a line that
merges with the arc (what comes in) or a small arrow that leaves it (what goes out).

Two cycles stand side by side or one above the other. A reaction they share is where they touch: an
arc of each, back to back and running the same way. A species they share stands on both circles, and
one that a cycle hands to the other stands between them, joined to both.

A step off the circles is an arrow of its own: straight and pointing outwards for one that only
touches the cycle, a row for a chain of them, a chord or an outer arc between two species of the
cycle, and a loop outside the circle when such a detour has intermediates.

Positions are found with the first circle centred on (0, 0) and moved onto the page at the end.
A cycle too wide for the page is turned, or stretched into an ellipse that stands upright.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np

from ..cdxml_builder import ELEMENT_NUMBERS
from ..cdxml_utils import arc_points, drawn_fragment_bbox, label_boxes, segment_hits_box
from ..constants import ACS_LINE_WIDTH, NONMETALS
from ..text_formatting import broken_lines, normalize_condition_text
from . import renderer as R
from .route_graph import CatalyticCycle, Contact, OffRing, catalytic_cycle, linked_steps

Point = Tuple[float, float]
Box = Tuple[float, float, float, float]
Taken = List[Tuple[Box, Any]]  # what is drawn already, and whose it is
Texts = List[Tuple[str, List[str], float, float]]

CENTRE = (280.0, 240.0)  # page position of a cycle that fits there
PAGE_EDGE = 36.0
ARC_PAD = 8.0            # white space between a structure and an arc's end
ARCS_APART = 12.0        # between the ends of arcs of two circles that meet at a species
MIN_RADIUS = 90.0
MIN_RADIUS_OF_TWO = 60.0  # of a circle with two species that touches another
MIN_ARC = 28.0
MIN_ARC_WITH_SPECIES = 46.0  # room for a species to join and another to leave
RADIUS_STEP = 8.0
RADIUS_TRIES = 24
RATIOS = (1.0, 1.3, 1.7, 2.2)  # height to width of the circles, tried in turn while the drawing is too wide
MIN_BROKEN = 12          # characters; a shorter condition stays on one line
TEXT_REACH = 60.0        # a condition further from its arc than this makes the circle grow
JOIN = 16.0              # how far a joining line follows the arc's direction, at most
JOIN_GAP = 5.0           # white space between a joining line and the species it reaches
JOIN_SPREAD = 14.0       # distance along the arc between lines that join it the same way
TIP_REACH = 7.0          # around the ends of an arrow nothing but its species may stand
MIN_BRANCH = 40.0        # shortest arrow of a step beside the circle
BRANCH_HALF = 4.0        # half the width kept free along that arrow
BRANCH_TURNS = (0, 20, -20, 40, -40, 60, -60, 80, -80)  # degrees from straight outwards
BRANCH_TRIES = 400       # places tried for all the steps beside the circles together
HANDOVER_GAP = 24.0      # between two circles that one species passes between
HANDOVER_TURN = 0.45     # how far its arcs are from the narrowest place, per half step: it stands in the notch
HANDOVER_REACH = 130.0   # how far that species may stand from either arc
BOWS = (0.0, 0.12, 0.25, 0.38, 0.5, 0.65, 0.8, 1.0)  # height of a bowed arrow over the line between its ends, per length
TEXT_SLACK = 6.0         # how much wider lettering may turn out than the layout reckons
PAGE_HEIGHT = 720.0      # printed height of a page
OVERWIDE, OVERTALL = 4.0, 1.0  # what a point beyond the page counts for against a point of strain

# Places tried for a species beside an arrow, nearest first:
# (distance, outwards, along the arrow, angle from the arrow in degrees).
_OFFSETS = sorted((math.hypot(outward, 1.5 * along if along < 0 else along), outward, along,
                   math.degrees(math.atan2(outward, along)))
                  for outward in range(12, 260, 6) for along in range(-80, 200, 6))
_OUTWARDS, _ALONG = np.array([(outward, along) for _, outward, along, _ in _OFFSETS], dtype=float).T


@dataclass
class _Side:
    """One species that enters (-1) or leaves (1) at a step."""
    name: str
    way: int
    centre: Optional[Point] = None
    curve: List[Point] = field(default_factory=list)
    same: Optional["_Side"] = None  # the one drawing of a species that another step hands over


@dataclass
class _Ring:
    """A circle, or an upright ellipse; ``u`` counts radians from its first species the way its arrows run."""
    names: List[str]
    steps: List[int]
    turn: int = 1       # 1 when its arrows run clockwise on the page
    phase: float = 0.0  # where on the page its first species stands
    rx: float = 0.0
    ry: float = 0.0
    centre: Point = (0.0, 0.0)

    def place(self, k: float) -> float:
        """``u`` of species ``k``; k + 0.5 is the middle of the step after it."""
        return 2.0 * math.pi * k / len(self.names)

    def at(self, u: float) -> Point:
        angle = self.phase + self.turn * u
        return self.centre[0] + self.rx * math.cos(angle), self.centre[1] + self.ry * math.sin(angle)

    def out(self, u: float) -> Point:
        angle = self.phase + self.turn * u
        x, y = math.cos(angle) / self.rx, math.sin(angle) / self.ry
        return x / math.hypot(x, y), y / math.hypot(x, y)

    def outside(self, box: Box, by: float = 10.0) -> bool:
        x = min(max(0.0, box[0] - self.centre[0]), box[2] - self.centre[0]) / (self.rx + by)
        y = min(max(0.0, box[1] - self.centre[1]), box[3] - self.centre[1]) / (self.ry + by)
        return math.hypot(x, y) >= 1.0


@dataclass
class _Arrow:
    """A drawn arrow: the way it runs, and what may stand beside it where."""
    step: int
    start: str  # the species at its tail and at its head
    end: str
    path: List[Point]
    circle: Optional[Tuple[float, float, float, float]] = None  # as in renderer._build_arrow, None for a straight one
    ring: Optional[_Ring] = None  # the circle it is an arc of
    inside: bool = False          # runs across a circle, where species may stand beside it
    twins: List["_Arrow"] = field(default_factory=list)  # arcs on other circles that show the same reaction
    second: bool = False          # one of those arcs: the first one has the species and the text
    sides: List[_Side] = field(default_factory=list)
    texts: Texts = field(default_factory=list)

    @property
    def middle(self) -> Point:
        return self.path[len(self.path) // 2]

    def beyond(self, by: float) -> Tuple[Point, Point]:
        """The place ``by`` further along it than its middle, and the way it runs there."""
        if abs(by) < 0.01:
            return self.middle, self.along
        half = len(self.path) // 2
        rest, way = abs(by), self.path[half:] if by >= 0 else self.path[half::-1]
        for a, b in zip(way, way[1:]):
            length = math.dist(a, b)
            if rest <= length:
                return _away(a, _unit(a, b), rest), _unit(a, b) if by >= 0 else _unit(b, a)
            rest -= length
        return self.middle, self.along

    @property
    def along(self) -> Point:
        half = len(self.path) // 2
        return _unit(self.path[half - 1], self.path[half + 1])

    @property
    def across(self) -> List[Point]:
        """Both directions away from it, the one higher on the page first."""
        x, y = self.along
        return sorted([(y, -x), (-y, x)], key=lambda v: v[1])

    @property
    def length(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.path, self.path[1:]))


@dataclass
class _Plan:
    nodes: Dict[str, Point]  # where each species on a circle or at the end of an arrow stands
    arrows: List[_Arrow]
    boxes: List[Box]
    strain: float            # how far things stand from their arrows, infinite when one has no free place

    @property
    def size(self) -> Tuple[float, float]:
        return (max(b[2] for b in self.boxes) - min(b[0] for b in self.boxes),
                max(b[3] for b in self.boxes) - min(b[1] for b in self.boxes))


@dataclass(frozen=True)
class _Shape:
    """One arrangement to try: height to width of the circles, and how far round the first one is turned."""
    ratio: float
    phase: float
    mirrored: bool = False  # circles that share a species run in opposite senses
    growth: str = "all"     # what grows where there is no room: "all" circles, more slowly the ones that touch only
    #                         the "hub", or only the "gap" that a species stands in between two circles


def _measured(frag: Any) -> Any:
    """The structure with ``bbox`` around everything it draws, whole atom labels included."""
    element = R._fragment_element(frag)
    boxes = [drawn_fragment_bbox(element), *(box for _, box in label_boxes(element, glyph=True))]
    frag.bbox = (min(b[0] for b in boxes) - 1.0, min(b[1] for b in boxes) - 1.0,
                 max(b[2] for b in boxes) + 1.0, max(b[3] for b in boxes) + 1.0)
    frag.cx, frag.cy = R._bbox_center(frag.bbox)
    return frag


def _heavy_metals(frag: Any) -> frozenset:
    """The metals in a structure that can carry a catalytic cycle; the cation of a base cannot."""
    symbols = {atom.get("symbol", "C") for atom in frag.atoms}
    return frozenset(s for s in symbols if ELEMENT_NUMBERS.get(s, 0) > 20 and ELEMENT_NUMBERS[s] not in NONMETALS)


def _around(frag: Any, centre: Point) -> Box:
    """The box of a structure and its number, the structure centred on ``centre``."""
    half_w, half_h = R._bbox_width(frag.bbox) / 2.0, R._bbox_height(frag.bbox) / 2.0
    label = 14.0 + R._DESCENT if frag.ref.label else 0.0
    return (centre[0] - half_w, centre[1] - half_h, centre[0] + half_w, centre[1] + half_h + label)


def _padded(box: Box, pad: float) -> Box:
    return box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad


def _inside(point: Point, box: Box) -> bool:
    return box[0] < point[0] < box[2] and box[1] < point[1] < box[3]


def _bezier(points: List[Point], count: int = 12) -> List[Point]:
    p0, p1, p2, p3 = points
    out = []
    for i in range(count + 1):
        t = i / count
        u = 1.0 - t
        out.append(tuple(u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d
                         for a, b, c, d in zip(p0, p1, p2, p3)))
    return out


def _join(mid: Point, along: Point, box: Box, centre: Point) -> List[Point]:
    """Bezier from the arc's middle, leaving along ``along``, to the edge of a structure's box."""
    ahead = (centre[0] - mid[0]) * along[0] + (centre[1] - mid[1]) * along[1]
    follow = min(max(0.6 * ahead, 4.0), JOIN)
    control = (mid[0] + along[0] * follow, mid[1] + along[1] * follow)
    dx, dy = control[0] - centre[0], control[1] - centre[1]
    edge = _padded(box, JOIN_GAP)
    reach = min([1.0] + [(limit - at) / d for at, d, low, high in
                         ((centre[0], dx, edge[0], edge[2]), (centre[1], dy, edge[1], edge[3]))
                         if abs(d) > 1e-6 for limit in ((high,) if d > 0 else (low,))])
    end = (centre[0] + dx * reach, centre[1] + dy * reach)
    return [mid, tuple(m + (c - m) * 2 / 3 for m, c in zip(mid, control)),
            tuple(e + (c - e) * 2 / 3 for e, c in zip(end, control)), end]


def _unit(a: Point, b: Point) -> Point:
    length = math.dist(a, b) or 1.0
    return (b[0] - a[0]) / length, (b[1] - a[1]) / length


def _away(point: Point, direction: Point, by: float) -> Point:
    return point[0] + direction[0] * by, point[1] + direction[1] * by


def _dots(path: Sequence[Point], half: float) -> List[Box]:
    """Small boxes along a path, so that nothing is placed on it."""
    out = []
    for a, b in zip(path, path[1:]):
        count = max(int(math.dist(a, b) / 5.0), 1)
        out += [(a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count) for i in range(count)]
    return [(x - half, y - half, x + half, y + half) for x, y in (*out, path[-1])]


def _tips(arrow: "_Arrow") -> Taken:
    """The places an arrow points from and to: what stood there would read as its substrate or product."""
    path, out = arrow.path, []
    for tip, before, name in ((path[0], path[1], arrow.start), (path[-1], path[-2], arrow.end)):
        x, y = _away(tip, _unit(before, tip), TIP_REACH)
        out.append(((x - TIP_REACH, y - TIP_REACH, x + TIP_REACH, y + TIP_REACH), name))
    return out


def _straight(a: Point, b: Point) -> List[Point]:
    return [(a[0] + (b[0] - a[0]) * i / 24, a[1] + (b[1] - a[1]) * i / 24) for i in range(25)]


def _bow(a: Point, b: Point, height: float) -> Tuple[List[Point], Optional[Tuple[float, float, float, float]]]:
    """The arc from ``a`` to ``b`` that rises ``height`` to the left of the way, as a path and a circle."""
    chord = math.dist(a, b)
    if abs(height) < 0.004 * chord:
        return _straight(a, b), None
    ux, uy = _unit(a, b)
    radius = (chord * chord / 4.0 + height * height) / (2.0 * abs(height))
    down = math.copysign(radius, height) - height  # from the chord's middle to the centre
    centre = ((a[0] + b[0]) / 2.0 - uy * down, (a[1] + b[1]) / 2.0 + ux * down)
    # Clockwise on the page (y points down) when the arc rises on the left.
    circle = (*centre, radius, math.copysign(math.degrees(4.0 * math.atan(2.0 * abs(height) / chord)), height))
    return arc_points(circle, a), circle


def _through(a: Point, middle: Point, b: Point) -> Tuple[List[Point], Optional[Tuple[float, float, float, float]]]:
    """The arc of a circle from ``a`` through ``middle`` to ``b``."""
    ux, uy = _unit(a, b)
    chord, along, rise = math.dist(a, b), _ahead(a, (ux, uy), middle), _ahead(a, (uy, -ux), middle)
    if abs(rise) < 0.004 * chord:
        return _bow(a, b, 0.0)
    centre = (along * along + rise * rise - chord * along) / (2.0 * rise)  # how far it lies to the left of the chord
    return _bow(a, b, centre + math.copysign(math.hypot(chord / 2.0, centre), rise))


def _joined(a: Point, box_a: Box, b: Point, box_b: Box,
            bow: float = 0.0) -> Optional[Tuple[List[Point], Optional[Tuple[float, float, float, float]]]]:
    """The arrow from one structure to another, bowed by ``bow`` of its length; None when they stand too close."""
    path, _ = _bow(a, b, bow * math.dist(a, b))
    path = [p for x, y in zip(path, path[1:]) for p in _straight(x, y)[:-1]] + [path[-1]]
    ahead = next((i for i, p in enumerate(path) if not _inside(p, _padded(box_a, ARC_PAD))), len(path))
    behind = next((i for i in range(len(path) - 1, -1, -1) if not _inside(path[i], _padded(box_b, ARC_PAD))), 0)
    if behind - ahead < 2:
        return None
    path, circle = _through(path[ahead], path[(ahead + behind) // 2], path[behind])
    return (path, circle) if math.dist(path[0], path[-1]) >= MIN_ARC else None


def _hits(path: Sequence[Point], taken: Taken, own: Sequence[Any], pad: float) -> bool:
    """Whether a path runs into something that is not in ``own``."""
    left, top = min(p[0] for p in path) - pad, min(p[1] for p in path) - pad
    right, bottom = max(p[0] for p in path) + pad, max(p[1] for p in path) + pad
    blocks = [_padded(b, pad) for b, owner in taken
              if b[0] <= right and b[2] >= left and b[1] <= bottom and b[3] >= top and owner not in own]
    return any(segment_hits_box(a, b, box) for a, b in zip(path, path[1:]) for box in blocks)


def _free(frag: Any, x: np.ndarray, y: np.ndarray, taken: Taken) -> np.ndarray:
    """At which of the places (x, y) a structure would touch nothing that is drawn already."""
    left, top, right, bottom = _padded(_around(frag, (0.0, 0.0)), 4.0)
    x1, y1, x2, y2 = x.min() + left, y.min() + top, x.max() + right, y.max() + bottom
    blocks = np.array([b for b, _ in taken if b[0] < x2 and b[2] > x1 and b[1] < y2 and b[3] > y1])
    if not len(blocks):
        return np.ones(len(x), dtype=bool)
    x, y = x[:, None], y[:, None]
    return ~((blocks[:, 0] < x + right) & (blocks[:, 2] > x + left)
             & (blocks[:, 1] < y + bottom) & (blocks[:, 3] > y + top)).any(axis=1)


def _place_side(side: _Side, frag: Any, mid: Point, outs: List[Point], along: Point, rings: List[_Ring],
                taken: Taken, own: Sequence[Any], steepest: float) -> float:
    """Put one species at the closest free place beside an arrow; returns its distance, inf when there is none.

    ``outs`` are the directions away from the arrow that may be used, ``along`` is its own direction.
    The species stands outside ``rings`` and no further than ``steepest`` degrees from the way it travels.
    """
    travel = (along[0] * side.way, along[1] * side.way)
    free = [_free(frag, mid[0] + out[0] * _OUTWARDS + travel[0] * _ALONG,
                  mid[1] + out[1] * _OUTWARDS + travel[1] * _ALONG, taken) for out in outs]
    for k, (distance, outward, sideways, angle) in enumerate(_OFFSETS):
        if angle > steepest:
            continue
        for out, clear in zip(outs, free):
            if not clear[k]:
                continue
            centre = (mid[0] + out[0] * outward + travel[0] * sideways,
                      mid[1] + out[1] * outward + travel[1] * sideways)
            if _reach(side, frag, mid, travel, centre, rings, taken, own):
                return distance
    return math.inf


def _reach(side: _Side, frag: Any, mid: Point, travel: Point, centre: Point, rings: List[_Ring],
           taken: Taken, own: Sequence[Any]) -> bool:
    """Join a species at ``centre``, where nothing else stands, to its arrow if the way there is free."""
    box = _around(frag, centre)
    if not all(ring.outside(box) for ring in rings):
        return False
    curve = _join(mid, travel, box, centre)
    way = _bezier(curve)[2:]
    if math.dist(curve[0], curve[3]) < 16.0 or _hits(way, taken, own, 1.0):
        return False
    if any(not ring.outside((*p, *p), 1.0) for ring in rings for p in way[3:]):
        return False  # it would run through a circle that touches this one
    side.centre, side.curve = centre, curve
    return True


def _conditions(step: Any) -> List[Tuple[str, List[str]]]:
    above = [normalize_condition_text(t) for t in (step.above_arrow.text if step.above_arrow else [])]
    below = [normalize_condition_text(t) for t in (step.below_arrow.text if step.below_arrow else [])]
    if step.yield_:
        below.append(step.yield_ if step.yield_.startswith("(") else f"({step.yield_})")
    return [(side, lines) for side, lines in (("above", above), ("below", below)) if lines]


def _beside(lines: List[str], at: Point, way: Point, boxes: List[Box],
            reach: float) -> Optional[Tuple[List[str], float, float, Box]]:
    """The nearest free place for a text on the way out from an arrow, and the lines it has there.

    A wide line, such as "reductive elimination", only clears a bent arrow far from it. It is broken
    between words where that brings it closer.
    """
    longest = max(map(len, lines))
    broken = broken_lines(lines, longest // 2 + 1) if longest >= MIN_BROKEN else lines
    best = None
    for text in (lines, broken) if broken != lines else (lines,):
        found = R._place_radial_text(text, *at, *way, boxes, max_dist=reach)
        if found and (best is None or math.dist(at, found[:2]) < math.dist(at, best[1:3]) - 4.0):
            best = (text, *found)
    return best


def _conditions_beside(arrow: _Arrow, step: Any, taken: Taken) -> float:
    """Place the step's conditions beside its arrow; returns the strain."""
    ring, across, strain = arrow.ring, arrow.across, 0.0
    if ring:
        out = max(across, key=lambda v: v[0] * (arrow.middle[0] - ring.centre[0]) / ring.rx ** 2
                  + v[1] * (arrow.middle[1] - ring.centre[1]) / ring.ry ** 2)
        outside, inside = (out, TEXT_REACH), ((-out[0], -out[1]), min(ring.rx, ring.ry) * 0.62)
    for where, lines in _conditions(step):
        if ring:  # "above" is outside the circle unless species stand there; "below" is inside
            ways = [inside, outside] if where == "below" or arrow.sides else [outside, inside]
        else:
            ways = [(v, TEXT_REACH) for v in (across if where == "above" else across[::-1])]
        boxes = [box for box, _ in taken]
        found = next(filter(None, (_beside(lines, arrow.middle, v, boxes, reach) for v, reach in ways)), None)
        if found is None:
            strain += 100.0
            found = _beside(lines, arrow.middle, (outside if ring else ways[0])[0], boxes, 600.0)
        if found is None:
            return math.inf
        lines, x, y, box = found
        taken.append((_padded(box, 2.0), None))
        arrow.texts.append((where, lines, x, y))
    return strain


def _ahead(origin: Point, direction: Point, point: Point) -> float:
    """How far ``point`` lies from ``origin`` in ``direction``."""
    return (point[0] - origin[0]) * direction[0] + (point[1] - origin[1]) * direction[1]


def _leave(at: Point, way: Point, box: Box) -> Point:
    """The first point on the way out from ``at`` that is outside ``box``."""
    by = 0.0
    while _inside(_away(at, way, by), box):
        by += 1.0
    return _away(at, way, by)


def _arc_between(ring: _Ring, k: int, first: Box, last: Box, shared: Sequence[str] = ()) -> Tuple[float, float]:
    """Where the circle leaves species ``k`` and reaches the next one, as places on it.

    Arcs of two circles that meet at one of the ``shared`` species end where they are clearly apart.
    """
    def held(u: float, end: float, name: str, box: Box) -> bool:
        return _inside(ring.at(u), _padded(box, ARC_PAD)) or (
            name in shared and _ahead(ring.at(u), ring.out(end), ring.at(end)) < ARCS_APART / 2.0)

    a, b = ring.place(k), ring.place(k + 1)
    step, end, start = 1.0 / ring.rx, b, a
    names = ring.names[k], ring.names[(k + 1) % len(ring.names)]
    while a < end and held(a, start, names[0], first):
        a += step
    while b > start and held(b, end, names[1], last):
        b -= step
    return a, b


def _others(species: Sequence[str], *drawn: str) -> List[str]:
    """``species`` without one copy of each of ``drawn``."""
    rest = list(species)
    for name in drawn:
        rest.remove(name)
    return rest


def _sorted_branches(cycle: CatalyticCycle) -> Tuple[List[Tuple[List[str], List[int]]], List[OffRing],
                                                     List[Tuple[int, str, str]]]:
    """The steps off the circles as detours, free branches, and arrows between two species of the circles.

    A detour is (species, steps): a path that leaves a circle, passes at least one other species and
    comes back to the same circle somewhere else.
    """
    made = {b.new: b for b in cycle.branches if b.new and not b.beside}
    on_ring = {name for ring in cycle.rings for _, name in ring}

    def to_ring(name: str) -> Tuple[List[str], List[int]]:
        names, steps = [name], []
        while names[-1] in made:
            branch = made[names[-1]]
            steps.append(branch.step)
            names.append(branch.start if branch.new == branch.end else branch.end)
        return names, steps

    detours, used, chords = [], set(), []
    for branch in cycle.branches:
        if branch.new or branch.beside:
            continue
        if branch.start in on_ring and branch.end in on_ring:
            chords.append((branch.step, branch.start, branch.end))
            used.add(branch.step)
            continue
        (back, before), (ahead, after) = to_ring(branch.start), to_ring(branch.end)
        steps = [*before[::-1], branch.step, *after]
        together = any({back[-1], ahead[-1]} <= {name for _, name in ring} for ring in cycle.rings)
        if together and back[-1] != ahead[-1] and not used & {*steps}:
            detours.append(([*back[::-1], *ahead], steps))
            used |= {*steps}
    return detours, [b for b in cycle.branches if b.step not in used], chords


class _Layout:
    """Places a cycle; ``plan`` tries one shape and size."""

    def __init__(self, steps: List[Any], cycle: CatalyticCycle, frags: Dict[str, Any], budget: float, scale: float):
        self.steps, self.cycle, self.frags = steps, cycle, frags
        self.budget, self.scale = budget, scale
        self.reach = budget  # how wide a row beside the circle may make the drawing
        self.detours, self.branches, self.chords = _sorted_branches(cycle)

    # -- the circles ----------------------------------------------------------------------------

    def shapes(self) -> Iterator[_Shape]:
        """The usual arrangement first, then those that make the drawing narrower."""
        count = len(self.cycle.ring)
        if self.cycle.contacts:
            first = self.cycle.contacts[0]
            place = first.there + (0.0 if first.kind == "species" else 0.5)
            turned = self._notch(first, 1) / count
            # The second circle on the right, or underneath; a third one may fit better on a slant.
            slants = (45, 135, 65, 115, 155) if len(self.cycle.rings) > 2 else ()
            growths = ["all"] + ["gap"] * any(c.kind == "exchange" for c in self.cycle.contacts) + (
                ["hub"] * (len(self.cycle.rings) > 2))
            for ratio in RATIOS:
                for toward in map(math.radians, (0, 90, *slants)):
                    # The ends of an arrow from one circle to the other stand side by side in mirrored circles.
                    for mirrored in (True, False) if self._bridged() else (False,):
                        for growth in growths:
                            yield _Shape(ratio, toward + turned - 2.0 * math.pi * place / count, mirrored, growth)
            return
        anchors = {b.end if b.new == b.start else b.start for b in self.branches}
        tops = [k for k, (_, name) in enumerate(self.cycle.ring) if k and name in anchors]
        for ratio in RATIOS:
            for k in (0.0, *tops, 0.5):
                yield _Shape(ratio, -math.pi / 2.0 - 2.0 * math.pi * k / count)

    def _bridged(self) -> bool:
        """Whether an arrow joins two circles that already share a species."""
        homes = [{name for _, name in ring} for ring in self.cycle.rings]
        return any(c.kind == "species" for c in self.cycle.contacts) and any(
            not any({start, end} <= home for home in homes) for _, start, end in self.chords)

    def rings(self, shape: _Shape, grow: float) -> Optional[List[_Ring]]:
        """The circles, each as small as its own species allow plus ``grow``, moved to where they touch."""
        out: List[_Ring] = []
        for k, steps in enumerate(self.cycle.rings):
            ring = _Ring([name for _, name in steps], [index for index, _ in steps], phase=shape.phase)
            contact = self.cycle.contacts[k - 1] if k else None
            if contact:
                before = out[contact.ring]
                half = 0.0 if contact.kind == "species" else 0.5
                there, here = before.place(contact.there + half), ring.place(contact.here + half)
                # Arcs of one reaction run the same way where they touch, so the circles turn like two gears.
                opposite = contact.kind == "step" or contact.kind == "species" and shape.mirrored
                ring.turn = -before.turn if opposite else before.turn
                toward = before.phase + before.turn * there
                turned = self._notch(contact, before.turn)
                toward -= turned / len(before.names)
                ring.phase = toward + math.pi - ring.turn * here - turned / len(ring.names)
            small = len(steps) == 2 and self.cycle.contacts
            least = (MIN_RADIUS_OF_TWO if small else MIN_RADIUS) * self.scale
            if shape.ratio > 1.0:
                least /= math.sqrt(shape.ratio)
            meets = sum(k in (n, c.ring) for n, c in enumerate(self.cycle.contacts, 1))
            more = 0.0 if shape.growth == "gap" else grow / 3.0 if shape.growth == "hub" and meets < 2 else grow
            while True:
                ring.rx, ring.ry = least + more, (least + more) * shape.ratio
                if self.arcs(ring) is not None:
                    break
                if least > 2000.0:
                    return None
                least += RADIUS_STEP
            if contact:
                gap = 0.0
                if contact.kind == "exchange":
                    gap = HANDOVER_GAP * self.scale + (grow if shape.growth == "gap" else 0.0)
                way = before.turn * (toward - before.phase)
                touch = _away(before.at(way), before.out(way), gap)
                at = ring.at(ring.turn * (toward + math.pi - ring.phase))
                ring.centre = (touch[0] - at[0], touch[1] - at[1])
            out.append(ring)
        return out

    def _notch(self, contact: Contact, turn: int) -> float:
        """Where the species of an exchange stands: past the narrowest place on the way of the circle that makes it."""
        if contact.kind != "exchange":
            return 0.0
        index = self.cycle.rings[contact.ring][contact.there][0]
        return HANDOVER_TURN * math.pi * (turn if contact.name in self.steps[index].products else -turn)

    def arcs(self, ring: _Ring) -> Optional[List[_Arrow]]:
        """The arrows of one circle; None when its species leave them no room."""
        count = len(ring.names)
        boxes = [_around(self.frags[name], ring.at(ring.place(k))) for k, name in enumerate(ring.names)]
        if any(R._boxes_overlap(_padded(boxes[i], ARC_PAD), _padded(boxes[j], ARC_PAD))
               for i in range(count) for j in range(i + 1, count)):
            return None
        numbers = [index for steps in self.cycle.rings for index, _ in steps]
        touching = {index for index in numbers if numbers.count(index) > 1}
        shared = [c.name for c in self.cycle.contacts if c.kind == "species"]
        out = []
        for k, index in enumerate(ring.steps):
            a, b = _arc_between(ring, k, boxes[k], boxes[(k + 1) % count], shared)
            end = ring.names[(k + 1) % count]
            step = self.steps[index]
            beside = len(step.substrates) + len(step.products) > 2
            # An arc of a shared reaction runs through the point where the circles touch.
            path, circle = _through(ring.at(a), ring.at(ring.place(k + 0.5) if index in touching else (a + b) / 2.0),
                                    ring.at(b))
            arrow = _Arrow(index, ring.names[k], end, path, circle, ring)
            if b <= a or arrow.length < (MIN_ARC_WITH_SPECIES if beside else MIN_ARC):
                return None
            out.append(arrow)
        return out

    def _apart(self, rings: List[_Ring], nodes: Dict[str, Point], arrows: List[_Arrow]) -> bool:
        """Whether the circles keep clear of each other except where they touch."""
        if len(rings) == 1:
            return True
        boxes = [(name, _around(self.frags[name], at)) for name, at in nodes.items()]
        if any(R._boxes_overlap(_padded(a, ARC_PAD), _padded(b, ARC_PAD))
               for i, (_, a) in enumerate(boxes) for _, b in boxes[i + 1:]):
            return False
        for arrow in arrows:
            if _hits(arrow.path, [(box, name) for name, box in boxes], (arrow.start, arrow.end), 4.0):
                return False
        touching = {frozenset((k, c.ring)) for k, c in enumerate(self.cycle.contacts, 1)}
        for i, ring in enumerate(rings):
            for j, other in enumerate(rings):
                points = [other.at(2.0 * math.pi * t / 60.0) for t in range(60)]
                if i != j and frozenset((i, j)) not in touching and \
                        not all(ring.outside((*p, *p)) for p in points):
                    return False
        return True

    # -- everything else ------------------------------------------------------------------------

    def plan(self, shape: _Shape, grow: float) -> Optional[_Plan]:
        """Everything placed for one shape and size; None when the circles themselves have no room."""
        rings = self.rings(shape, grow)
        if rings is None:
            return None
        nodes: Dict[str, Point] = {}
        arrows: List[_Arrow] = []
        for ring in rings:
            for k, name in enumerate(ring.names):
                nodes.setdefault(name, ring.at(ring.place(k)))
            for arrow in self.arcs(ring) or ():
                first = next((a for a in arrows if a.step == arrow.step), None)
                if first:
                    arrow.second = True
                    first.twins.append(arrow)
                arrows.append(arrow)
        if not self._apart(rings, nodes, arrows):
            return None
        taken: Taken = [(_padded(_around(self.frags[name], at), 2.0), name) for name, at in nodes.items()]
        for arrow in arrows:
            taken += [*((box, arrow.step) for box in _dots(arrow.path, 5.0)), *_tips(arrow)]
        plan = _Plan(nodes, arrows, [box for box, _ in taken], math.inf)

        def add(arrow: _Arrow) -> None:
            arrows.append(arrow)
            taken.extend([*((box, arrow.step) for box in _dots(arrow.path, BRANCH_HALF)), *_tips(arrow)])

        for index, start, end in self.chords:
            if start in nodes and end in nodes and not self._link(index, start, end, rings, nodes, taken, add):
                return plan
        for names, indices in self.detours:
            if not self._detour(names, indices, rings, nodes, taken, add):
                return plan
        firmly = [b for b in self.branches if not b.beside]
        if not self._branches([b for b in firmly if b.new], nodes, {}, rings, taken, add):
            return plan
        for branch in firmly:
            if not branch.new and not self._link(branch.step, branch.start, branch.end, rings, nodes, taken, add):
                return plan
        strain, done = 0.0, 0
        while True:
            for arrow in arrows[done:]:
                self._list_sides(arrow)
            if not done:
                self._handovers(arrows, rings, taken)
            for arrow in arrows[done:]:
                strain += self._sides(arrow, rings, taken)
                if math.isinf(strain):
                    return plan
            done = len(arrows)
            # Then the chains that lead to or from one of those species.
            sides = {side.name: (side, arrow) for arrow in reversed(arrows) for side in reversed(arrow.sides)
                     if side.name not in nodes}
            waiting = [b for b in self.branches if b.beside and b.step not in {a.step for a in arrows}]
            if not waiting:
                break
            ready, known = [], {*nodes, *sides}
            for branch in waiting:
                if {branch.start, branch.end} - {branch.new} <= known:
                    ready.append(branch)
                    known.add(branch.new or branch.end)
            if not ready or not self._branches([b for b in ready if b.new], nodes, sides, rings, taken, add):
                return plan
            for branch in ready:
                if not branch.new and not self._link(branch.step, branch.start, branch.end, rings, nodes, taken, add):
                    return plan
        for arrow in arrows:
            if not arrow.second:
                strain += _conditions_beside(arrow, self.steps[arrow.step], taken)
        if math.isinf(strain):
            return plan
        return _Plan(nodes, arrows, [box for box, _ in taken], strain)

    def _link(self, index: int, start: str, end: str, rings: List[_Ring], nodes: Dict[str, Point], taken: Taken,
              add: Callable[[_Arrow], None]) -> bool:
        """An arrow between two species that stand already: straight, or bowed as little as passes the rest."""
        a, b = nodes[start], nodes[end]
        boxes = _around(self.frags[start], a), _around(self.frags[end], b)
        home = next((r for r in rings if start in r.names and end in r.names), None)
        middle = home.centre if home else (0.0, 0.0)
        ux, uy = _unit(a, b)
        # Towards the middle of the circle first; a bow rises to the left of the way.
        inward = 1.0 if (middle[0] - a[0]) * uy - (middle[1] - a[1]) * ux > 0 else -1.0
        for bow in (sign * bow for bow in BOWS for sign in ((inward, -inward) if bow else (1.0,))):
            joined = _joined(a, boxes[0], b, boxes[1], bow)
            if joined and not _hits(joined[0], taken, (start, end), 5.0):
                inside = any(not ring.outside((*p, *p), 0.0) for ring in rings for p in [joined[0][12]])
                add(_Arrow(index, start, end, *joined, inside=inside))
                return True
        return False

    def _detour(self, names: List[str], indices: List[int], rings: List[_Ring], nodes: Dict[str, Point],
                taken: Taken, add: Callable[[_Arrow], None]) -> bool:
        """The species between the first and last of ``names`` along the outside of their circle, or one inside it."""
        ring = next(r for r in rings if names[0] in r.names and names[-1] in r.names)
        first, last = (ring.place(ring.names.index(name)) for name in (names[0], names[-1]))
        ways = sorted(((last - first) % (2.0 * math.pi), (last - first) % (2.0 * math.pi) - 2.0 * math.pi),
                      key=lambda way: (abs(way), way))
        between = names[1:-1]
        reaches = [(way, d) for d in range(40, 100, 10) for way in ways]
        if len(between) == 1:
            reaches += [(ways[0], -d) for d in sorted(range(40, int(ring.rx) + 1, 10),
                                                      key=lambda d: abs(d - 0.75 * ring.rx))]
        reaches += [(way, d) for d in range(100, 220, 10) for way in ways]
        for way, d in reaches:
            at = dict(nodes)
            for k, name in enumerate(between, 1):
                u = first + way * k / (len(between) + 1)
                at[name] = _away(ring.at(u), ring.out(u), d)
            boxes = {name: _around(self.frags[name], at[name]) for name in names}
            new = [(_padded(boxes[name], 2.0), name) for name in between]
            if any(R._boxes_overlap(_padded(box, 4.0), b) for box, name in new
                   for b, owner in (*taken, *new) if owner != name):
                continue
            arrows = []
            for a, b, index in zip(names, names[1:], indices):
                joined = _joined(at[a], boxes[a], at[b], boxes[b])
                if not joined or _hits(joined[0], [*taken, *new], (a, b), 5.0):
                    break
                start, end = self._ends(index, a, b)
                if start != a:
                    joined = joined[0][::-1], None
                arrows.append(_Arrow(index, start, end, *joined, inside=d < 0))
            else:
                nodes.update(at)
                taken.extend(new)
                for arrow in arrows:
                    add(arrow)
                return True
        return False

    def _ends(self, index: int, a: str, b: str) -> Tuple[str, str]:
        branch = next(x for x in self.cycle.branches if x.step == index)
        return branch.start, branch.end

    def _branches(self, branches: List[OffRing], nodes: Dict[str, Point], sides: Dict[str, Tuple[_Side, _Arrow]],
                  rings: List[_Ring], taken: Taken, add: Callable[[_Arrow], None]) -> bool:
        """Every step that brings in a new species, as an arrow from what stands already; chains run in rows."""
        budget = [BRANCH_TRIES]
        left, right = min(b[0] for b, _ in taken), max(b[2] for b, _ in taken)
        ways: Dict[str, Point] = {}
        placed: List[Tuple[_Arrow, str, Point, Taken]] = []

        def put(k: int, narrow: bool, left: float, right: float) -> bool:
            if k == len(branches):
                return True
            branch = branches[k]
            outgoing = branch.new == branch.end
            anchor = branch.start if outgoing else branch.end
            at = nodes.get(anchor) or next((p for _, name, p, _ in placed if name == anchor), None)
            owner: Any = anchor
            if at is None:
                side, _ = sides[anchor]
                at, owner = side.centre, id(side.same or side)
            here = [*taken, *(item for *_, more in placed for item in more)]
            leads_on = any(branch.new in (b.start, b.end) for b in branches[k + 1:])
            lines = [line for _, group in _conditions(self.steps[branch.step]) for line in group]
            busy = len(self.steps[branch.step].substrates) + len(self.steps[branch.step].products) > 2
            for way in self._ways(anchor, at, ways.get(anchor), outgoing, leads_on, rings, sides):
                budget[0] -= 1
                if budget[0] < 0:
                    return False
                length = max(MIN_BRANCH, R._estimate_text_width(lines) + 10.0 if abs(way[0]) > 0.7 else 0.0,
                             2 * MIN_ARC_WITH_SPECIES if busy else 0.0)
                member = _around(self.frags[anchor], at)
                near = _leave(at, way, _padded(member, ARC_PAD / 2))
                far = _away(near, way, length)
                frag, reach = self.frags[branch.new], 0.0
                while _inside(far, _padded(_around(frag, _away(far, way, reach)), ARC_PAD / 2)):
                    reach += 1.0
                centre = _away(far, way, reach)
                box = _padded(_around(frag, centre), 2.0)
                reached = min(left, box[0]), max(right, box[2])
                if narrow and reached[1] - reached[0] > self.reach:
                    continue
                shaft = _dots([near, far], BRANCH_HALF)
                if any(R._boxes_overlap(box, b) for b, _ in here) or \
                        any(R._boxes_overlap(a, b) for a in shaft for b, whose in here if whose != owner):
                    continue
                path = _straight(near, far) if outgoing else _straight(far, near)
                arrow = _Arrow(branch.step, branch.start, branch.end, path)
                placed.append((arrow, branch.new, centre, [(box, branch.new), *((s, branch.step) for s in shaft)]))
                ways[branch.new] = way
                if put(k + 1, narrow, *reached):
                    return True
                placed.pop()
            return False

        if not put(0, True, left, right):
            budget[0] = BRANCH_TRIES
            placed.clear()
            if not put(0, False, left, right):
                return False
        for arrow, name, centre, boxes in placed:
            nodes[name] = centre
            taken.append(boxes[0])
            add(arrow)
        return True

    def _ways(self, anchor: str, at: Point, before: Optional[Point], outgoing: bool, leads_on: bool,
              rings: List[_Ring], sides: Dict[str, Tuple[_Side, _Arrow]]) -> List[Point]:
        """Directions for an arrow at ``anchor``, best first: on along a row, else outwards."""
        home = next(((r, k) for r in rings for k, name in enumerate(r.names) if name == anchor), None)
        if before:
            out = before
        elif home:
            out = home[0].out(home[0].place(home[1]))
        elif anchor in sides:
            out = _unit(sides[anchor][1].middle, at)
        else:
            out = _unit(min((r.centre for r in rings), key=lambda c: math.dist(c, at)), at)
        angle = math.atan2(out[1], out[0])
        turned = [(math.cos(angle + math.radians(t)), math.sin(angle + math.radians(t))) for t in BRANCH_TURNS]
        reading = -1.0 if not outgoing else 1.0  # a row that leads to the cycle comes from the left
        level = sorted([(1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)],
                       key=lambda v: (-round(v[0] * out[0] + v[1] * out[1], 1), v[1] != 0.0, -v[0] * reading))
        level = [v for v in level if v[0] * out[0] + v[1] * out[1] > -0.5]
        if before:
            return [out, *(v for v in level if v != out), *turned[1:]]
        if leads_on or anchor in sides:
            rows = [v for v in level if v[1] == 0.0 and v[0] * out[0] > -0.3]
            return [*rows, *(v for v in level if v not in rows), *turned]
        return turned

    def _list_sides(self, arrow: _Arrow) -> None:
        """What else enters or leaves at a step; a structure above its arrow enters, one below it leaves."""
        if arrow.second:
            return
        step = self.steps[arrow.step]
        drawn = [arrow, *arrow.twins]
        above = step.above_arrow.structures if step.above_arrow else []
        below = step.below_arrow.structures if step.below_arrow else []
        arrow.sides = ([_Side(s, -1) for s in (*_others(step.substrates, *(a.start for a in drawn)), *above)]
                       + [_Side(s, 1) for s in (*_others(step.products, *(a.end for a in drawn)), *below)])

    def _handovers(self, arrows: List[_Arrow], rings: List[_Ring], taken: Taken) -> None:
        """Draw what one circle makes and another uses once, between the two, where there is room."""
        for giver in arrows:
            for taker in arrows:
                if not giver.ring or not taker.ring or giver.ring is taker.ring:
                    continue
                for given in giver.sides:
                    used = next((s for s in taker.sides if s.way < 0 and s.name == given.name and not s.centre), None)
                    if given.way < 0 or given.centre or used is None:
                        continue
                    a, b = giver.middle, taker.middle
                    grid = [((a[0] + b[0]) / 2.0 + 6.0 * i, (a[1] + b[1]) / 2.0 + 6.0 * j)
                            for i in range(-24, 25) for j in range(-24, 25)]
                    ahead, back = giver.along, (-taker.along[0], -taker.along[1])
                    grid = [p for p in grid if max(math.dist(p, a), math.dist(p, b)) < HANDOVER_REACH
                            and _ahead(a, ahead, p) > 0 and _ahead(b, back, p) > 0]
                    if not grid:
                        continue
                    frag = self.frags[given.name]
                    free = _free(frag, *np.array(grid).T, taken)
                    for at in sorted((p for p, clear in zip(grid, free) if clear),
                                     key=lambda p: (round(math.dist(p, a) + math.dist(p, b), 3), p)):
                        if _reach(given, frag, a, giver.along, at, rings, taken, (giver.step,)) and \
                                _reach(used, frag, b, back, at, rings, taken, (taker.step,)):
                            used.same = given
                            self._keep(given, taken)
                            taken += [(box, None) for box in _dots(_bezier(used.curve)[2:], 1.0)]
                            break
                        given.centre = used.centre = None

    def _keep(self, side: _Side, taken: Taken) -> None:
        taken.append((_padded(_around(self.frags[side.name], side.centre), 2.0), id(side)))
        taken += [((x - 1.0, y - 1.0, x + 1.0, y + 1.0), None) for x, y in _bezier(side.curve)[2:]]

    def _sides(self, arrow: _Arrow, rings: List[_Ring], taken: Taken) -> float:
        """Place every other species of a step beside its arrow; returns the strain."""
        strain, room = 0.0, arrow.length / 2.0 - 10.0
        shared = bool(arrow.twins)
        outs = arrow.across
        if arrow.ring and not shared:
            outs = [max(outs, key=lambda v: _ahead(arrow.ring.centre, v, arrow.middle))]
        # Lines that join the same way fan out: the first one placed joins furthest from the
        # middle and lies closest to the arrow, so that the next has room above it.
        count = {way: sum(side.way == way for side in arrow.sides) for way in (-1, 1)}
        waiting = dict(count)
        for side in sorted(arrow.sides, key=lambda s: not s.centre):
            waiting[side.way] -= 1
            if side.centre:
                waiting[side.way] += 1
                continue
            shift = min(waiting[side.way] * JOIN_SPREAD, room) * side.way
            steepest = 90.0 * (count[side.way] - waiting[side.way]) / count[side.way]
            if steepest == 90.0 and not count[-side.way]:
                steepest = 135.0
            at, along = arrow.beyond(shift)
            strain += max(_place_side(side, self.frags[side.name], at, outs, along, [] if arrow.inside else rings,
                                      taken, (arrow.step,), steepest) - 90.0, 0.0)
            if math.isinf(strain):
                return strain
            self._keep(side, taken)
        return strain

    def best(self) -> _Plan:
        """The first shape and size with everything in its place on the page, else the one that comes closest."""
        best: Optional[Tuple[float, _Plan]] = None
        for number, shape in enumerate(self.shapes()):
            tries, grow = 0, 0.0
            pace = 1 if number == 0 else 3  # the other shapes in larger steps
            while tries < RADIUS_TRIES // pace and grow < 400.0:
                self.reach = self.budget
                plan = self.plan(shape, grow)
                if plan and self.branches and not math.isinf(plan.strain) and plan.size[0] > self.budget:
                    # What stands beside the rows made it too wide: turn the rows down earlier.
                    self.reach = 2.0 * self.budget - plan.size[0]
                    plan = min(plan, self.plan(shape, grow), key=lambda p: (math.isinf(p.strain), p.size[0]))
                grow += RADIUS_STEP * pace
                if plan is None:
                    continue
                tries += 1
                width, height = plan.size
                over = OVERWIDE * max(width - self.budget, 0.0) + OVERTALL * max(height - PAGE_HEIGHT, 0.0)
                cost = plan.strain + over
                if best is None or cost < best[0] - 5.0:
                    best = cost, plan
                if not plan.strain or best[0] <= over:
                    break  # larger circles would only be wider
            if best and not best[0]:
                break
        if best is None or math.isinf(best[1].strain):
            raise ValueError("The structures of the catalytic cycle leave no room for each other, or one step has "
                             "too many species beside it. Write some of them as text above or below the arrow.")
        return best[1]


def layout_catalytic_cycle(scheme: Any, ids: Any, source_data: Optional[Dict[str, Dict]] = None,
                           reference_mol: Optional[Any] = None) -> Tuple[str, float]:
    """Page XML of a catalytic cycle and the y coordinate of its lowest content."""
    if not scheme.steps:
        return "", CENTRE[1]
    frags: Dict[str, Any] = {}
    metals: Dict[str, frozenset] = {}
    for number, step in enumerate(scheme.steps, 1):
        at_arrow = [s for content in (step.above_arrow, step.below_arrow) if content for s in content.structures]
        for species in (*step.substrates, *step.products, *at_arrow):
            if species not in scheme.structures:
                raise ValueError(f"Catalytic cycle step {number} has no valid structure for {species!r}.")
            if species not in frags:
                frags[species] = _measured(R._resolve_structure(
                    scheme.structures[species], source_data=source_data, reference_mol=reference_mol,
                    straighten=scheme.rules.straighten))
                metals[species] = _heavy_metals(frags[species])
    plan = _Layout(scheme.steps, catalytic_cycle(scheme.steps, metals), frags,
                   (scheme.max_row_width or math.inf) - TEXT_SLACK,
                   max(float(getattr(scheme, "gap_scale", 1.0) or 1.0), 0.5)).best()

    left, top = min(b[0] for b in plan.boxes), min(b[1] for b in plan.boxes)
    dx, dy = max(CENTRE[0], PAGE_EDGE - left), max(CENTRE[1], PAGE_EDGE - top)
    parts: List[str] = []

    def put(name: str, at: Point) -> int:
        frag = frags[name]
        x, y = dx + at[0] - frag.cx, dy + at[1] - frag.cy
        atoms = [dict(atom) for atom in frag.atoms]
        R._shift_atoms(atoms, x, y)
        xml, _, ident = R._build_fragment(atoms, frag.bonds, ids)
        parts.append(xml)
        if frag.ref.label:
            parts.append(R._build_label_element(frag.ref.label, frag.cx + x, frag.bbox[3] + y + R._number_drop(frag), ids)[0])
        return ident

    nodes = {name: put(name, at) for name, at in plan.nodes.items()}
    beside: Dict[int, int] = {}
    drawn: Dict[int, List[Tuple[_Arrow, int]]] = {}
    texts: Dict[int, Dict[str, List[int]]] = {}
    for arrow in plan.arrows:
        for side in arrow.sides:
            if not side.same:
                beside[id(side)] = put(side.name, side.centre)
                nodes.setdefault(side.name, beside[id(side)])  # where a chain beside the cycle is joined to it
            points = [(x + dx, y + dy) for x, y in side.curve]
            parts.append(_curve_xml(points[::-1] if side.way < 0 else points, side.way > 0, ids))
        step, bend = scheme.steps[arrow.step], {}
        if arrow.circle:
            x, y, radius, degrees = arrow.circle
            bend = {"arc": (x + dx, y + dy, radius, degrees)}
        (tail_x, tail_y), (head_x, head_y) = arrow.path[0], arrow.path[-1]
        xml, ident = R._build_arrow(tail_x + dx, tail_y + dy, head_x + dx, head_y + dy, ids,
                                    dashed=step.arrow_style == "dashed", nogo=step.arrow_style == "failed",
                                    kind=R._arrow_kind(step.arrow_style), **bend)
        parts.append(xml)
        drawn.setdefault(arrow.step, []).append((arrow, ident))
        linked = texts.setdefault(arrow.step, {"Above": [], "Below": []})
        for where, lines, x, y in arrow.texts:
            xml, text_id = R._build_text_element(lines, x + dx, y + dy, ids)
            parts.append(xml)
            linked[where.capitalize()].append(text_id)

    parts.append(f'<scheme id="{ids.next()}">')
    for index, step in enumerate(linked_steps(scheme.steps)):
        # Every species of the step where it was drawn, in the order the step names them.
        found: Dict[Tuple[int, str], List[int]] = {}
        for arrow, _ in drawn[index]:
            found.setdefault((-1, arrow.start), []).append(nodes[arrow.start])
            found.setdefault((1, arrow.end), []).append(nodes[arrow.end])
            for side in arrow.sides:
                found.setdefault((side.way, side.name), []).append(beside[id(side.same or side)])
        above = step.above_arrow.structures if step.above_arrow else []
        below = step.below_arrow.structures if step.below_arrow else []
        reactants = [found[-1, name].pop(0) for name in (*step.substrates, *above)]
        products = [found[1, name].pop(0) for name in (*step.products, *below)]
        attrs = [f'id="{ids.next()}"', f'ReactionStepReactants="{" ".join(map(str, reactants))}"',
                 f'ReactionStepProducts="{" ".join(map(str, products))}"',
                 f'ReactionStepArrows="{" ".join(str(ident) for _, ident in drawn[index])}"']
        attrs += [f'ReactionStepObjects{where}Arrow="{" ".join(map(str, found_texts))}"'
                  for where, found_texts in texts[index].items() if found_texts]
        parts.append(f'<step {" ".join(attrs)}/>')
    parts.append("</scheme>")
    return "\n".join(parts), dy + max(b[3] for b in plan.boxes)


def _curve_xml(points: List[Point], head: bool, ids: Any) -> str:
    """A plain or arrow-headed curve in CDXML's anchor/control order."""
    flat = " ".join(f"{x:.2f} {y:.2f}" for x, y in (points[0], *points, points[-1]))
    samples = _bezier(points)
    xs, ys = [p[0] for p in samples], [p[1] for p in samples]
    arrowhead = ('ArrowheadHead="Full" ArrowheadType="Solid" HeadSize="1000" ArrowheadCenterSize="875" '
                 'ArrowheadWidth="250" ') if head else ""
    return (f'<curve id="{ids.next()}" BoundingBox="{min(xs):.2f} {min(ys):.2f} {max(xs):.2f} {max(ys):.2f}" '
            f'Z="{ids.next()}" CurvePoints="{flat}" FillType="None" {arrowhead}LineWidth="{ACS_LINE_WIDTH}"/>')


__all__ = ["layout_catalytic_cycle"]
