"""Catalytic-cycle layout: intermediates on a circle, arcs between them, and what enters or leaves.

Every step's arrow is an arc of the circle. The species that carries on to the next step stands
on the circle; the step's other substrates and products stand outside its arc, joined to it by a
line that merges with the arc (what comes in) or a small arrow that leaves it (what goes out).
A step that only touches the circle (a precatalyst that enters it, a resting state beside it) is a
straight arrow pointing outwards from its species.
Positions are found with the circle centred on (0, 0) and moved onto the page at the end.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..cdxml_utils import drawn_fragment_bbox, label_boxes, segment_hits_box
from ..constants import ACS_LINE_WIDTH
from ..text_formatting import normalize_condition_text
from . import renderer as R

Point = Tuple[float, float]
Box = Tuple[float, float, float, float]

CENTRE = (280.0, 240.0)  # page position of a cycle that fits there
PAGE_EDGE = 36.0
ARC_PAD = 8.0            # white space between a structure and an arc's end
MIN_RADIUS = 90.0
MIN_ARC = 28.0
MIN_ARC_WITH_SPECIES = 46.0  # room for a species to join and another to leave
RADIUS_STEP = 8.0
RADIUS_TRIES = 24
TEXT_REACH = 60.0        # a condition further from its arc than this makes the circle grow
JOIN = 16.0              # how far a joining line follows the arc's direction, at most
JOIN_GAP = 5.0           # white space between a joining line and the species it reaches
JOIN_SPREAD = 12.0       # distance along the arc between lines that join it the same way
MIN_BRANCH = 40.0        # shortest arrow of a step beside the circle
BRANCH_HALF = 4.0        # half the width kept free along that arrow
BRANCH_TURNS = (0, 20, -20, 40, -40, 60, -60, 80, -80)  # degrees from straight outwards

# Places tried for a species beside an arrow, nearest first:
# (distance, outwards, along the arrow, angle from the arrow in degrees).
_OFFSETS = sorted((math.hypot(outward, 1.5 * along if along < 0 else along), outward, along,
                   math.degrees(math.atan2(outward, along)))
                  for outward in range(12, 260, 8) for along in range(-80, 200, 8))


@dataclass
class _Side:
    """One species that enters (-1) or leaves (1) the cycle at a step."""
    frag: Any
    way: int
    centre: Point = (0.0, 0.0)
    curve: List[Point] = field(default_factory=list)


@dataclass
class _Branch:
    """A step beside the circle: a straight arrow between a ring species and ``frag``."""
    step: Any
    member: int      # the ring species it is attached to
    outgoing: bool   # whether the arrow leaves the ring species
    frag: Any
    sides: List[_Side]
    centre: Point = (0.0, 0.0)
    near: Point = (0.0, 0.0)  # the arrow's end at the ring species
    far: Point = (0.0, 0.0)


@dataclass
class _Plan:
    radius: float
    arcs: List[Tuple[float, float]]
    sides: List[List[_Side]]
    texts: List[List[Tuple[str, List[str], float, float]]]
    branch_texts: List[List[Tuple[str, List[str], float, float]]]
    boxes: List[Box]
    strain: float


def _measured(frag: Any) -> Any:
    """The structure with ``bbox`` around everything it draws, whole atom labels included."""
    element = R._fragment_element(frag)
    boxes = [drawn_fragment_bbox(element), *(box for _, box in label_boxes(element, glyph=True))]
    frag.bbox = (min(b[0] for b in boxes) - 1.0, min(b[1] for b in boxes) - 1.0,
                 max(b[2] for b in boxes) + 1.0, max(b[3] for b in boxes) + 1.0)
    frag.cx, frag.cy = R._bbox_center(frag.bbox)
    return frag


def _around(frag: Any, centre: Point) -> Box:
    """The box of a structure and its number, the structure centred on ``centre``."""
    half_w, half_h = R._bbox_width(frag.bbox) / 2.0, R._bbox_height(frag.bbox) / 2.0
    label = 14.0 + R._DESCENT if frag.ref.label else 0.0
    return (centre[0] - half_w, centre[1] - half_h, centre[0] + half_w, centre[1] + half_h + label)


def _padded(box: Box, pad: float) -> Box:
    return box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad


def _inside(point: Point, box: Box) -> bool:
    return box[0] < point[0] < box[2] and box[1] < point[1] < box[3]


def _on_circle(radius: float, angle: float) -> Point:
    return radius * math.cos(angle), radius * math.sin(angle)


def _arc_between(radius: float, start: float, end: float, first: Box, last: Box) -> Tuple[float, float]:
    """The angles at which the circle leaves ``first`` and reaches ``last``, travelling clockwise."""
    step = 1.0 / radius
    a, b = start, end
    while a < end and _inside(_on_circle(radius, a), _padded(first, ARC_PAD)):
        a += step
    while b > start and _inside(_on_circle(radius, b), _padded(last, ARC_PAD)):
        b -= step
    return a, b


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


def _place_side(side: _Side, mid: Point, outs: List[Point], along: Point, radius: float,
                taken: List[Box], own: List[Box], steepest: float) -> float:
    """Put one species at the closest free place beside an arrow; returns its distance, inf when there is none.

    ``outs`` are the directions away from the arrow that may be used, ``along`` is its own direction.
    The species stands no further than ``steepest`` degrees from the way it travels.
    """
    travel = (along[0] * side.way, along[1] * side.way)
    in_the_way = [_padded(box, 1.0) for box in taken if box not in own]
    for distance, outward, sideways, angle in _OFFSETS:
        if angle > steepest:
            continue
        for out in outs:
            centre = (mid[0] + out[0] * outward + travel[0] * sideways,
                      mid[1] + out[1] * outward + travel[1] * sideways)
            box = _around(side.frag, centre)
            nearest = (min(max(0.0, box[0]), box[2]), min(max(0.0, box[1]), box[3]))
            if math.hypot(*nearest) < radius + 10.0 or any(R._boxes_overlap(_padded(box, 4.0), b) for b in taken):
                continue
            curve = _join(mid, travel, box, centre)
            if math.dist(curve[0], curve[3]) < 16.0:
                continue
            path = _bezier(curve)[2:]
            if any(segment_hits_box(a, b, box) for a, b in zip(path, path[1:]) for box in in_the_way):
                continue
            side.centre, side.curve = centre, curve
            return distance
    return math.inf


def _samples(a: Point, b: Point, half: float) -> List[Box]:
    """Small boxes along a straight arrow, so that nothing is placed on it."""
    count = max(int(math.dist(a, b) / 5.0), 2)
    points = [(a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count) for i in range(count + 1)]
    return [(x - half, y - half, x + half, y + half) for x, y in points]


def _place_sides(group: List[_Side], mid: Point, outs: List[Point], along: Point, room: float, radius: float,
                 taken: List[Box], own: List[Box]) -> float:
    """Place every species of one step beside its arrow, extending ``taken``; returns the strain.

    ``own`` are the boxes along the arrow itself, which the joining lines may touch.
    """
    strain = 0.0
    # Lines that join the same way fan out: the first one placed joins furthest from the
    # middle and lies closest to the arrow, so that the next has room above it.
    count = {way: sum(side.way == way for side in group) for way in (-1, 1)}
    waiting = dict(count)
    for side in group:
        waiting[side.way] -= 1
        shift = min(waiting[side.way] * JOIN_SPREAD, room) * side.way
        steepest = 90.0 * (count[side.way] - waiting[side.way]) / count[side.way]
        if steepest == 90.0 and not count[-side.way]:
            steepest = 135.0
        at = (mid[0] + along[0] * shift, mid[1] + along[1] * shift)
        strain += max(_place_side(side, at, outs, along, radius, taken, own, steepest) - 90.0, 0.0)
        if math.isinf(strain):
            return strain
        taken.append(_padded(_around(side.frag, side.centre), 2.0))
        taken += [(x - 1.0, y - 1.0, x + 1.0, y + 1.0) for x, y in _bezier(side.curve)[2:]]
    return strain


def _place_branch(branch: _Branch, angle: float, radius: float, member: Box, taken: List[Box]) -> bool:
    """Straight outwards from its ring species, or turned as little as finds a free place."""
    start = _on_circle(radius, angle)
    lines = [line for _, group in _conditions(branch.step) for line in group]
    length = max(MIN_BRANCH, R._estimate_text_width(lines) + 10.0 if abs(math.cos(angle)) > 0.7 else 0.0,
                 2 * MIN_ARC_WITH_SPECIES if branch.sides else 0.0)
    for turn in BRANCH_TURNS:
        out = _on_circle(1.0, angle + math.radians(turn))
        begin = 0.0
        while _inside((start[0] + out[0] * begin, start[1] + out[1] * begin), _padded(member, ARC_PAD / 2)):
            begin += 1.0
        near = (start[0] + out[0] * begin, start[1] + out[1] * begin)
        far = (near[0] + out[0] * length, near[1] + out[1] * length)
        reach = 0.0
        while _inside(far, _padded(_around(branch.frag, (far[0] + out[0] * reach, far[1] + out[1] * reach)),
                                   ARC_PAD / 2)):
            reach += 1.0
        centre = (far[0] + out[0] * reach, far[1] + out[1] * reach)
        added = [_padded(_around(branch.frag, centre), 2.0), *_samples(near, far, BRANCH_HALF)]
        others = [box for box in taken if box != _padded(member, 2.0)]
        if any(R._boxes_overlap(a, b) for a in added for b in others) or \
                any(R._boxes_overlap(added[0], b) for b in taken):
            continue
        branch.centre, branch.near, branch.far = centre, near, far
        taken += added
        return True
    return False


def _place_texts(step: Any, mid: Point, directions: Any, taken: List[Box]) -> Tuple[Any, float]:
    """The step's conditions beside its arrow. ``directions(where)`` lists (direction, reach) to try in turn."""
    placed, strain = [], 0.0
    for where, lines in _conditions(step):
        found = None
        for out, limit in directions(where):
            found = R._place_radial_text(lines, *mid, *out, taken, max_dist=limit)
            if found:
                break
        if found is None:
            strain += 100.0
            found = R._place_radial_text(lines, *mid, *directions("above")[0][0], taken, max_dist=600.0)
        if found is None:
            return [], math.inf
        x, y, box = found
        taken.append(_padded(box, 2.0))
        placed.append((where, lines, x, y))
    return placed, strain


def _conditions(step: Any) -> List[Tuple[str, List[str]]]:
    above = [normalize_condition_text(t) for t in (step.above_arrow.text if step.above_arrow else [])]
    below = [normalize_condition_text(t) for t in (step.below_arrow.text if step.below_arrow else [])]
    if step.yield_:
        below.append(step.yield_ if step.yield_.startswith("(") else f"({step.yield_})")
    return [(side, lines) for side, lines in (("above", above), ("below", below)) if lines]


def _plan(radius: float, ring: List[Any], steps: List[Any], sides: List[List[_Side]],
          branches: List[_Branch]) -> Optional[_Plan]:
    """Everything placed for one radius; None when the ring itself has no room at that radius.

    ``strain`` is how far things stand from their arrows, infinite when one has no free place.
    """
    count = len(ring)
    angles = [-math.pi / 2.0 + 2.0 * math.pi * k / count for k in range(count + 1)]
    boxes = [_around(frag, _on_circle(radius, a)) for frag, a in zip(ring, angles)]
    arcs = [_arc_between(radius, angles[k], angles[k + 1], boxes[k], boxes[(k + 1) % count]) for k in range(count)]
    if any(R._boxes_overlap(_padded(boxes[i], ARC_PAD), _padded(boxes[j], ARC_PAD))
           for i in range(count) for j in range(i + 1, count)):
        return None
    if any((b - a) * radius < (MIN_ARC_WITH_SPECIES if group else MIN_ARC) for (a, b), group in zip(arcs, sides)):
        return None

    crowded = _Plan(radius, arcs, sides, [], [], boxes, math.inf)
    taken = [_padded(box, 2.0) for box in boxes]
    circle = []
    for a, b in arcs:
        samples = max(int((b - a) * radius / 5.0), 2)
        for i in range(samples + 1):
            x, y = _on_circle(radius, a + (b - a) * i / samples)
            circle.append((x - 5.0, y - 5.0, x + 5.0, y + 5.0))
    taken += circle
    for branch in branches:
        if not _place_branch(branch, angles[branch.member], radius, boxes[branch.member], taken):
            return crowded
    strain = 0.0
    for (a, b), group in zip(arcs, sides):
        mid = _on_circle(radius, (a + b) / 2.0)
        out = (mid[0] / radius, mid[1] / radius)
        strain += _place_sides(group, mid, [out], (-out[1], out[0]), (b - a) * radius / 2.0 - 10.0, radius, taken,
                               circle)
    lines = []
    for branch in branches:
        tail, head = (branch.near, branch.far) if branch.outgoing else (branch.far, branch.near)
        length = math.dist(tail, head)
        along = ((head[0] - tail[0]) / length, (head[1] - tail[1]) / length)
        mid = ((tail[0] + head[0]) / 2.0, (tail[1] + head[1]) / 2.0)
        across = [(along[1], -along[0]), (-along[1], along[0])]
        lines.append((mid, sorted(across, key=lambda v: v[1])))  # the side higher on the page first
        strain += _place_sides(branch.sides, mid, across, along, length / 2.0 - 10.0, 0.0, taken,
                               _samples(branch.near, branch.far, BRANCH_HALF))
    if math.isinf(strain):
        return crowded

    texts, branch_texts = [], []
    for (a, b), group, step in zip(arcs, sides, steps):
        mid = _on_circle(radius, (a + b) / 2.0)
        out, back = (mid[0] / radius, mid[1] / radius), (-mid[0] / radius, -mid[1] / radius)

        def beside(where: str) -> List[Tuple[Point, float]]:
            # "above" is outside the circle unless species stand there; "below" is inside.
            outside, inside = (out, TEXT_REACH), (back, radius * 0.62)
            return [inside, outside] if where == "below" or group else [outside, inside]

        placed, more = _place_texts(step, mid, beside, taken)
        strain += more
        texts.append(placed)
    for branch, (mid, across) in zip(branches, lines):
        placed, more = _place_texts(branch.step, mid, lambda where: [
            (v, TEXT_REACH) for v in (across if where == "above" else across[::-1])], taken)
        strain += more
        branch_texts.append(placed)
    if math.isinf(strain):
        return crowded
    return _Plan(radius, arcs, sides, texts, branch_texts, taken, strain)


def _others(species: List[str], *drawn: str) -> List[str]:
    """``species`` without one copy of each of ``drawn``."""
    rest = list(species)
    for name in drawn:
        rest.remove(name)
    return rest


def layout_catalytic_cycle(scheme: Any, ids: Any, source_data: Optional[Dict[str, Dict]] = None,
                           reference_mol: Optional[Any] = None) -> Tuple[str, float]:
    """Page XML of a catalytic cycle and the y coordinate of its lowest content."""
    from .route_graph import catalytic_cycle

    if not scheme.steps:
        return "", CENTRE[1]
    cycle = catalytic_cycle(scheme.steps)

    def structure(species: str, number: int) -> Any:
        if species not in scheme.structures:
            raise ValueError(f"Catalytic cycle step {number} has no valid structure for {species!r}.")
        return _measured(R._resolve_structure(scheme.structures[species], source_data=source_data,
                                              reference_mol=reference_mol, straighten=scheme.rules.straighten))

    def beside(step: Any, number: int, substrates: List[str], products: List[str]) -> List[_Side]:
        """What else enters or leaves at a step; a structure above its arrow enters, one below it leaves."""
        above = step.above_arrow.structures if step.above_arrow else []
        below = step.below_arrow.structures if step.below_arrow else []
        return ([_Side(structure(s, number), -1) for s in (*substrates, *above)]
                + [_Side(structure(s, number), 1) for s in (*products, *below)])

    steps = [scheme.steps[index] for index, _ in cycle.ring]
    names = [name for _, name in cycle.ring]
    ring = [structure(name, index + 1) for index, name in cycle.ring]
    sides = [beside(scheme.steps[index], index + 1, _others(scheme.steps[index].substrates, name),
                    _others(scheme.steps[index].products, names[(k + 1) % len(names)]))
             for k, (index, name) in enumerate(cycle.ring)]
    branches = []
    for index, name, outgoing in cycle.branches:
        step = scheme.steps[index]
        far = (step.products if outgoing else step.substrates)[0]
        start, end = (name, far) if outgoing else (far, name)
        branches.append(_Branch(step, names.index(name), outgoing, structure(far, index + 1), beside(
            step, index + 1, _others(step.substrates, start), _others(step.products, end))))

    gap_scale = max(float(getattr(scheme, "gap_scale", 1.0) or 1.0), 0.5)
    radius = MIN_RADIUS * gap_scale
    best = None
    tries = 0
    while tries < RADIUS_TRIES and radius < 2000.0:
        plan = _plan(radius, ring, steps, sides, branches)
        if plan is not None:
            tries += 1
            if plan.strain < (best.strain - 5.0 if best else math.inf):
                best = plan
            if not plan.strain:
                break
        radius += RADIUS_STEP
    if best is None:
        raise ValueError("The structures of the catalytic cycle are too large to stand on one circle, or one step "
                         "has too many species beside it. Write some of them as text above or below the arrow.")
    # Species positions live in the shared side objects, so work the chosen radius out again.
    plan = _plan(best.radius, ring, steps, sides, branches)

    left, top = min(b[0] for b in plan.boxes), min(b[1] for b in plan.boxes)
    centre = (max(CENTRE[0], PAGE_EDGE - left), max(CENTRE[1], PAGE_EDGE - top))
    lowest = centre[1] + max(b[3] for b in plan.boxes)
    parts: List[str] = []

    def put(frag: Any, at: Point) -> int:
        dx, dy = centre[0] + at[0] - frag.cx, centre[1] + at[1] - frag.cy
        R._shift_atoms(frag.atoms, dx, dy)
        frag.bbox = (frag.bbox[0] + dx, frag.bbox[1] + dy, frag.bbox[2] + dx, frag.bbox[3] + dy)
        frag.cx, frag.cy = R._bbox_center(frag.bbox)
        xml, _, ident = R._build_fragment(frag.atoms, frag.bonds, ids)
        parts.append(xml)
        if frag.ref.label:
            parts.append(R._build_label_element(frag.ref.label, frag.cx, frag.bbox[3] + 14.0, ids)[0])
        return ident

    count = len(steps)
    ring_ids = [put(frag, _on_circle(plan.radius, -math.pi / 2.0 + 2.0 * math.pi * k / count))
                for k, frag in enumerate(ring)]
    records = []

    def emit(step: Any, reactants: List[int], products: List[int], group: List[_Side], texts: Any,
             tail: Point, head: Point, **arc: Any) -> None:
        """A step's arrow with the species and text beside it, and its reaction record."""
        for side in group:
            (reactants if side.way < 0 else products).append(put(side.frag, side.centre))
            points = [(x + centre[0], y + centre[1]) for x, y in side.curve]
            parts.append(_curve_xml(points[::-1] if side.way < 0 else points, side.way > 0, ids))
        arrow, arrow_id = R._build_arrow(
            centre[0] + tail[0], centre[1] + tail[1], centre[0] + head[0], centre[1] + head[1], ids,
            dashed=step.arrow_style == "dashed", nogo=step.arrow_style == "failed",
            kind=R._arrow_kind(step.arrow_style), **arc)
        parts.append(arrow)
        linked: Dict[str, List[int]] = {"above": [], "below": []}
        for where, lines, x, y in texts:
            xml, text_id = R._build_text_element(lines, centre[0] + x, centre[1] + y, ids)
            parts.append(xml)
            linked[where].append(text_id)
        records.append((reactants, products, arrow_id, linked))

    for k, (step, (a, b)) in enumerate(zip(steps, plan.arcs)):
        emit(step, [ring_ids[k]], [ring_ids[(k + 1) % count]], plan.sides[k], plan.texts[k],
             _on_circle(plan.radius, a), _on_circle(plan.radius, b),
             arc=(*centre, plan.radius, math.degrees(b - a)))
    for branch, texts in zip(branches, plan.branch_texts):
        start, end = [ring_ids[branch.member]], [put(branch.frag, branch.centre)]
        if branch.outgoing:
            emit(branch.step, start, end, branch.sides, texts, branch.near, branch.far)
        else:
            emit(branch.step, end, start, branch.sides, texts, branch.far, branch.near)

    parts.append(f'<scheme id="{ids.next()}">')
    for reactants, products, arrow_id, linked in records:
        attrs = [f'id="{ids.next()}"', f'ReactionStepReactants="{" ".join(map(str, reactants))}"',
                 f'ReactionStepProducts="{" ".join(map(str, products))}"', f'ReactionStepArrows="{arrow_id}"']
        for where, name in (("above", "Above"), ("below", "Below")):
            if linked[where]:
                attrs.append(f'ReactionStepObjects{name}Arrow="{" ".join(map(str, linked[where]))}"')
        parts.append(f'<step {" ".join(attrs)}/>')
    parts.append("</scheme>")
    return "\n".join(parts), lowest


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
