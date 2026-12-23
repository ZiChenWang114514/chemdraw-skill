"""Catalytic-cycle layout: intermediates on a circle, arcs between them, and what enters or leaves.

Every step's arrow is an arc of the circle. The species that carries on to the next step stands
on the circle; the step's other substrates and products stand outside its arc, joined to it by a
line that merges with the arc (what comes in) or a small arrow that leaves it (what goes out).
Positions are found with the circle centred on (0, 0) and moved onto the page at the end.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..constants import ACS_LINE_WIDTH
from ..text_formatting import normalize_condition_text
from . import renderer as R

Point = Tuple[float, float]
Box = Tuple[float, float, float, float]

CENTRE = (280.0, 240.0)  # page position of a cycle that fits there
PAGE_EDGE = 36.0
ARC_PAD = 8.0            # white space between a structure and an arc's end
MIN_ARC = 28.0
MIN_ARC_WITH_SPECIES = 46.0  # room for a species to join and another to leave
RADIUS_STEP = 8.0
RADIUS_TRIES = 24
TEXT_REACH = 60.0        # a condition further from its arc than this makes the circle grow
JOIN = 16.0              # how far a joining line follows the arc's direction


@dataclass
class _Side:
    """One species that enters (-1) or leaves (1) the cycle at a step."""
    frag: Any
    way: int
    centre: Point = (0.0, 0.0)
    curve: List[Point] = field(default_factory=list)


@dataclass
class _Plan:
    radius: float
    arcs: List[Tuple[float, float]]
    sides: List[List[_Side]]
    texts: List[List[Tuple[str, List[str], float, float]]]
    boxes: List[Box]
    strain: float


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
    control = (mid[0] + along[0] * JOIN, mid[1] + along[1] * JOIN)
    dx, dy = control[0] - centre[0], control[1] - centre[1]
    edge = _padded(box, 3.0)
    reach = min([1.0] + [(limit - at) / d for at, d, low, high in
                         ((centre[0], dx, edge[0], edge[2]), (centre[1], dy, edge[1], edge[3]))
                         if abs(d) > 1e-6 for limit in ((high,) if d > 0 else (low,))])
    end = (centre[0] + dx * reach, centre[1] + dy * reach)
    return [mid, tuple(m + (c - m) * 2 / 3 for m, c in zip(mid, control)),
            tuple(e + (c - e) * 2 / 3 for e, c in zip(end, control)), end]


def _place_side(side: _Side, mid: Point, radius: float, taken: List[Box]) -> float:
    """Find the closest free place outside the arc for one species; returns its distance from the arc."""
    out = (mid[0] / radius, mid[1] / radius)
    travel = (-out[1], out[0])
    best = None
    for outward in range(12, 260, 8):
        for sideways in range(0, 200, 8):
            centre = (mid[0] + out[0] * outward + travel[0] * side.way * sideways,
                      mid[1] + out[1] * outward + travel[1] * side.way * sideways)
            cost = math.hypot(outward, sideways)
            if best is not None and cost >= best[0]:
                continue
            box = _around(side.frag, centre)
            nearest = (min(max(0.0, box[0]), box[2]), min(max(0.0, box[1]), box[3]))
            if math.hypot(*nearest) < radius + 10.0 or any(R._boxes_overlap(_padded(box, 4.0), b) for b in taken):
                continue
            curve = _join(mid, (travel[0] * side.way, travel[1] * side.way), box, centre)
            if math.dist(curve[0], curve[3]) < 16.0:
                continue
            if any(_inside(p, _padded(b, 1.0)) for p in _bezier(curve)[3:] for b in taken):
                continue
            best = (cost, centre, curve)
    if best is None:
        raise ValueError("A species entering or leaving the catalytic cycle has no free place beside its arc.")
    side.centre, side.curve = best[1], best[2]
    return best[0]


def _conditions(step: Any) -> List[Tuple[str, List[str]]]:
    above = [normalize_condition_text(t) for t in (step.above_arrow.text if step.above_arrow else [])]
    below = [normalize_condition_text(t) for t in (step.below_arrow.text if step.below_arrow else [])]
    if step.yield_:
        below.append(step.yield_ if step.yield_.startswith("(") else f"({step.yield_})")
    return [(side, lines) for side, lines in (("above", above), ("below", below)) if lines]


def _plan(radius: float, ring: List[Any], steps: List[Any], sides: List[List[_Side]]) -> Tuple[_Plan, bool]:
    """Everything placed for one radius, and whether the ring itself has room at that radius."""
    count = len(ring)
    angles = [-math.pi / 2.0 + 2.0 * math.pi * k / count for k in range(count + 1)]
    boxes = [_around(frag, _on_circle(radius, a)) for frag, a in zip(ring, angles)]
    fits = not any(R._boxes_overlap(_padded(boxes[i], ARC_PAD), _padded(boxes[j], ARC_PAD))
                   for i in range(count) for j in range(i + 1, count))
    arcs = []
    for k in range(count):
        a, b = _arc_between(radius, angles[k], angles[k + 1], boxes[k], boxes[(k + 1) % count])
        fits = fits and (b - a) * radius >= (MIN_ARC_WITH_SPECIES if sides[k] else MIN_ARC)
        arcs.append((a, b))
    if not fits:
        return _Plan(radius, arcs, sides, [], boxes, math.inf), False

    taken = [_padded(box, 2.0) for box in boxes]
    for a, b in arcs:
        samples = max(int((b - a) * radius / 5.0), 2)
        for i in range(samples + 1):
            x, y = _on_circle(radius, a + (b - a) * i / samples)
            taken.append((x - 5.0, y - 5.0, x + 5.0, y + 5.0))
    strain = 0.0
    for (a, b), group in zip(arcs, sides):
        mid = _on_circle(radius, (a + b) / 2.0)
        near = [box for box in taken if not _inside(mid, _padded(box, 6.0))]
        for side in group:
            strain += max(_place_side(side, mid, radius, near) - 90.0, 0.0)
            added = [_padded(_around(side.frag, side.centre), 2.0)]
            added += [(x - 2.0, y - 2.0, x + 2.0, y + 2.0) for x, y in _bezier(side.curve)[2:]]
            taken += added
            near += added
    texts: List[List[Tuple[str, List[str], float, float]]] = []
    for (a, b), group, step in zip(arcs, sides, steps):
        mid = _on_circle(radius, (a + b) / 2.0)
        out = (mid[0] / radius, mid[1] / radius)
        placed_here = []
        for where, lines in _conditions(step):
            # "above" is outside the circle unless species stand there; "below" is inside.
            inward = where == "below" or bool(group)
            found = None
            for sign in ((-1.0, 1.0) if inward else (1.0, -1.0)):
                limit = radius * 0.62 if sign < 0 else TEXT_REACH
                found = R._place_radial_text(lines, *mid, out[0] * sign, out[1] * sign, taken, max_dist=limit)
                if found:
                    break
            if found is None:
                strain += 100.0
                found = R._place_radial_text(lines, *mid, *out, taken, max_dist=600.0)
            if found is None:
                raise ValueError(f"No free place beside the arc for the conditions {lines}.")
            x, y, box = found
            taken.append(_padded(box, 2.0))
            placed_here.append((where, lines, x, y))
        texts.append(placed_here)
    return _Plan(radius, arcs, sides, texts, taken, strain), True


def _ring_species(steps: List[Any]) -> List[str]:
    """The species each step starts from on the circle: the one the step before it makes."""
    ring = []
    for k, step in enumerate(steps):
        made = steps[k - 1].products
        ring.append(next((s for s in step.substrates if s in made), step.substrates[0] if step.substrates else ""))
    return ring


def layout_catalytic_cycle(scheme: Any, ids: Any, source_data: Optional[Dict[str, Dict]] = None,
                           reference_mol: Optional[Any] = None) -> Tuple[str, float]:
    """Page XML of a catalytic cycle and the y coordinate of its lowest content."""
    from .route_graph import cycle_order

    if not scheme.steps:
        return "", CENTRE[1]
    try:
        steps = [scheme.steps[i] for i in cycle_order(scheme.steps)]
    except ValueError:
        steps = list(scheme.steps)

    def structure(species: str, number: int) -> Any:
        if species not in scheme.structures:
            raise ValueError(f"Catalytic cycle step {number} has no valid structure for {species!r}.")
        return R._resolve_structure(scheme.structures[species], source_data=source_data,
                                    reference_mol=reference_mol, straighten=scheme.rules.straighten)

    names = _ring_species(steps)
    ring = [structure(name, k) for k, name in enumerate(names, 1)]
    sides = []
    for k, step in enumerate(steps):
        after = names[(k + 1) % len(steps)]
        entering = [s for s in step.substrates if s != names[k]]
        leaving = [s for s in step.products if s != after]
        sides.append([_Side(structure(s, k + 1), -1) for s in entering]
                     + [_Side(structure(s, k + 1), 1) for s in leaving])

    gap_scale = max(float(getattr(scheme, "gap_scale", 1.0) or 1.0), 0.5)
    radius = max(90.0, len(steps) * 32.0) * gap_scale
    best = None
    tries = 0
    while tries < RADIUS_TRIES and radius < 2000.0:
        plan, fits = _plan(radius, ring, steps, sides)
        if fits:
            tries += 1
            if best is None or plan.strain < best.strain - 5.0:
                best = plan
            if not plan.strain:
                break
        radius += RADIUS_STEP
    if best is None:
        raise ValueError("The structures of the catalytic cycle are too large to stand on one circle.")
    # Species positions live in the shared side objects, so work the chosen radius out again.
    plan, _ = _plan(best.radius, ring, steps, sides)

    left, top = min(b[0] for b in plan.boxes), min(b[1] for b in plan.boxes)
    centre = (max(CENTRE[0], PAGE_EDGE - left), max(CENTRE[1], PAGE_EDGE - top))
    lowest = centre[1] + max(b[3] for b in plan.boxes)
    parts: List[str] = []

    def put(frag: Any, at: Point) -> int:
        R._shift_atoms(frag.atoms, centre[0] + at[0] - frag.cx, centre[1] + at[1] - frag.cy)
        frag.bbox = R._fragment_bbox(frag.atoms)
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
    for k, (step, (a, b)) in enumerate(zip(steps, plan.arcs)):
        reactants, products = [ring_ids[k]], [ring_ids[(k + 1) % count]]
        for side in plan.sides[k]:
            (reactants if side.way < 0 else products).append(put(side.frag, side.centre))
            points = [(x + centre[0], y + centre[1]) for x, y in side.curve]
            parts.append(_curve_xml(points[::-1] if side.way < 0 else points, side.way > 0, ids))
        (tx, ty), (hx, hy) = _on_circle(plan.radius, a), _on_circle(plan.radius, b)
        arrow, arrow_id = R._build_arrow(
            centre[0] + tx, centre[1] + ty, centre[0] + hx, centre[1] + hy, ids,
            dashed=step.arrow_style == "dashed", nogo=step.arrow_style == "failed",
            kind=R._arrow_kind(step.arrow_style), arc=(*centre, plan.radius, math.degrees(b - a)))
        parts.append(arrow)
        linked: Dict[str, List[int]] = {"above": [], "below": []}
        for where, lines, x, y in plan.texts[k]:
            xml, text_id = R._build_text_element(lines, centre[0] + x, centre[1] + y, ids)
            parts.append(xml)
            linked[where].append(text_id)
        records.append((reactants, products, arrow_id, linked))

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
