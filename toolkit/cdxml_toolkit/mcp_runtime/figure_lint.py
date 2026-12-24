"""Headless geometry checks for a drawn figure.

Reads the saved CDXML and reports problems that need no ChemDraw: objects
that overlap, text too small to read, an empty page, a drawing wider than
a requested budget, a "+" that is not between two species or crowds one, and
atom labels or unconnected parts of one structure that run into each other.
Every object is measured by its ``BoundingBox`` (or, when the file stores none,
from its atoms, arrow ends or text anchor); a structure also includes the
atom labels that overhang its own box.  When a structure's box meets another
object, only its ink counts: its bonds and atom labels, so a caption in the
empty corner of a bent molecule is not an overlap.  Two structures whose bonds
cross, and a text label over a bond or atom, are overlaps by this rule.
Objects inside a group are checked like any other.  A curved arrow (a
``<curve>`` with an arrowhead) is sampled as a polyline and reported when it
runs through a structure's bonds or atom labels, other than the atom or bond
that each end belongs to.  In a catalytic cycle the lines and arrows that join
an arc have to stop short of every structure.
A bracket is checked along its stroke and may cross only the bonds it is
attached to (the chain bonds of a polymer repeat unit).
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from itertools import combinations
from typing import Any, Dict, List, Optional, Tuple

from ..cdxml_utils import (  # noqa: F401  (label_issues is part of this module's checks)
    arc_points,
    crossing_issues, drawn_fragment_bbox, label_boxes, label_issues, pad_box as _pad, electron_dots,
    segment_hits_box as _segment_hits_box, line_pitch, text_line_widths, unmarked_radicals,
)

MIN_FONT_SIZE = 6.0
# A "+" between two species: at least this much white space on each side,
# and no further than this from either (three ACS bond lengths).
PLUS_MIN_CLEARANCE = 3.0  # the renderer leaves about 3.5 pt
PLUS_MAX_GAP = 43.2
# Half a bond's line width and a little white space: ink closer than this touches.
INK_CLEARANCE = 1.0
# Half the width of an arrowhead whose size the arrow does not give.
ARROW_HALF_WIDTH = 4.0
# Text measured from its anchor (the first baseline), per point of font size:
# ink above and below the baseline, line pitch.
TEXT_ASCENT = 0.75
TEXT_DESCENT = 0.25
# A text box already includes line spacing, so text gets no clearance, and
# boxes that meet a text box by no more than this (pt) only share that spacing.
TEXT_SLACK = 1.0
# Curved arrows: samples per Bezier segment, and how far from either end the
# atom or bond that end belongs to is looked for.
CURVE_SAMPLES = 16
CURVE_END_REACH = 6.0
# A curve that starts or ends this close to an arc arrow joins it.
CURVE_JOIN = 1.5

Box = Tuple[float, float, float, float]
Point = Tuple[float, float]


def _box(value: Optional[str]) -> Optional[Box]:
    if not value:
        return None
    try:
        x1, y1, x2, y2 = (float(part) for part in value.split()[:4])
    except ValueError:
        return None
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _union(boxes: List[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _overlaps(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _segment_distance(a: Point, b: Point, c: Point, d: Point) -> float:
    """Shortest distance between segments a-b and c-d."""
    def cross(o: Point, p: Point, q: Point) -> float:
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    if (cross(a, b, c) * cross(a, b, d) < 0) and (cross(c, d, a) * cross(c, d, b) < 0):
        return 0.0

    def to_segment(p: Point, s: Point, e: Point) -> float:
        dx, dy = e[0] - s[0], e[1] - s[1]
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - s[0]) * dx + (p[1] - s[1]) * dy) / length))
        return math.hypot(p[0] - s[0] - t * dx, p[1] - s[1] - t * dy)

    return min(to_segment(a, c, d), to_segment(b, c, d), to_segment(c, a, b), to_segment(d, a, b))


def _ink(fragment: ET.Element, glyph: bool = False,
         without=frozenset()) -> Optional[Tuple[List[Tuple[Point, Point]], List[Box]]]:
    """A structure's bonds (segments, less the ids in ``without``) and atom labels (boxes); None if it has no atoms.

    ``glyph`` measures the labels from their atoms, as in ``label_boxes``.
    """
    points: Dict[str, Point] = {}
    for n in fragment.findall("n"):
        parts = n.get("p", "").split()
        if n.get("NodeType") != "ExternalConnectionPoint" and len(parts) >= 2:
            points[n.get("id", "")] = (float(parts[0]), float(parts[1]))
    if not points:
        return None
    segments = [(points[b.get("B")], points[b.get("E")]) for b in fragment.findall("b")
                if b.get("B") in points and b.get("E") in points and b.get("id") not in without]
    boxes = [box for _, box in label_boxes(fragment, glyph=glyph)]
    boxes += [(x - 1.0, y - 1.0, x + 1.0, y + 1.0) for x, y in electron_dots(fragment)]
    bonded = {p for segment in segments for p in segment}
    boxes += [(x, y, x, y) for x, y in points.values() if (x, y) not in bonded]
    return segments, boxes


def _arrow_ink(arrow: ET.Element) -> Optional[Tuple[List[Tuple[Point, Point]], List[Box]]]:
    """An arrow's shaft (segments, more than one for an arc) and a box around each head."""
    if any(arrow.get(name) for name in ("Center3D", "MajorAxisEnd3D", "AngularSize")):
        return _arc_ink(arrow)
    ends = [arrow.get(name, "").split() for name in ("Tail3D", "Head3D")]
    if any(len(end) < 2 for end in ends):
        return None
    tail, head = ((float(end[0]), float(end[1])) for end in ends)
    boxes = [] if arrow.get("ArrowheadHead") == "None" else [_arrowhead(arrow, tail, head)]
    if arrow.get("ArrowheadTail", "None") != "None":
        boxes.append(_arrowhead(arrow, head, tail))
    return [(tail, head)], boxes


def _arc_ink(arrow: ET.Element) -> Optional[Tuple[List[Tuple[Point, Point]], List[Box]]]:
    """The ink of an arrow bent along a circle; None when the circle cannot be read."""
    try:
        cx, cy = (float(v) for v in arrow.get("Center3D", "").split()[:2])
        tail = tuple(float(v) for v in arrow.get("Tail3D", "").split()[:2])
        degrees = -float(arrow.get("AngularSize", ""))
        path = arc_points((cx, cy, math.hypot(tail[0] - cx, tail[1] - cy), degrees), tail)
    except (ValueError, IndexError):
        return None
    boxes = [] if arrow.get("ArrowheadHead") == "None" else [_arrowhead(arrow, path[-2], path[-1])]
    if arrow.get("ArrowheadTail", "None") != "None":
        boxes.append(_arrowhead(arrow, path[1], path[0]))
    return list(zip(path, path[1:])), boxes


def _arrowhead(arrow: ET.Element, start: Point, tip: Point) -> Box:
    """Box around the head at ``tip`` of an arrow drawn from ``start``.

    ``ArrowheadWidth`` (half the head's width) and ``HeadSize`` (its length)
    are hundredths of ``LineWidth``.
    """
    try:
        line = float(arrow.get("LineWidth", "0.6"))
        half = float(arrow.get("ArrowheadWidth")) / 100.0 * line
        length = float(arrow.get("HeadSize", "1000")) / 100.0 * line
    except (TypeError, ValueError):
        return _pad((*tip, *tip), ARROW_HALF_WIDTH)
    shaft = math.hypot(tip[0] - start[0], tip[1] - start[1]) or 1.0
    ux, uy = (tip[0] - start[0]) / shaft, (tip[1] - start[1]) / shaft
    base = (tip[0] - ux * length, tip[1] - uy * length)
    corners = [tip, (base[0] - uy * half, base[1] + ux * half), (base[0] + uy * half, base[1] - ux * half)]
    return (min(x for x, _ in corners), min(y for _, y in corners),
            max(x for x, _ in corners), max(y for _, y in corners))


def _ink_meets_box(ink: Tuple[List[Tuple[Point, Point]], List[Box]], box: Box,
                   clearance: float = INK_CLEARANCE) -> bool:
    segments, boxes = ink
    padded = _pad(box, clearance)
    return (any(_overlaps(label, padded) for label in boxes)
            or any(_segment_hits_box(a, b, padded) for a, b in segments))


def _inks_meet(first: Tuple[List[Tuple[Point, Point]], List[Box]],
               second: Tuple[List[Tuple[Point, Point]], List[Box]]) -> bool:
    if any(_ink_meets_box(first, box) for box in second[1]) \
            or any(_ink_meets_box(second, box) for box in first[1]):
        return True
    return any(_segment_distance(a, b, c, d) < 2 * INK_CLEARANCE
               for a, b in first[0] for c, d in second[0])


def _stroke(node: ET.Element) -> bool:
    """An arrow with no head at either end: a line drawn as part of a structure."""
    return node.tag == "arrow" and node.get("ArrowheadHead") == "None" \
        and node.get("ArrowheadTail", "None") == "None"


def _collide(first: Dict[str, Any], second: Dict[str, Any]) -> bool:
    if not _overlaps(first["box"], second["box"]):
        return False
    tags = (first["tag"], second["tag"])
    if "fragment" in tags and (_stroke(first["node"]) or _stroke(second["node"])):
        return False
    first_ink, second_ink = first.get("ink"), second.get("ink")
    if first_ink and second_ink:
        return _inks_meet(first_ink, second_ink)
    if first_ink or second_ink:
        ink, other = (first_ink, second) if first_ink else (second_ink, first)
        return _ink_meets_box(ink, other["box"], 0.0 if other["tag"] == "t" else INK_CLEARANCE)
    if "t" in (first["tag"], second["tag"]):
        return _overlaps(_pad(first["box"], -TEXT_SLACK / 2.0), _pad(second["box"], -TEXT_SLACK / 2.0))
    return True


def _measured_box(node: ET.Element) -> Optional[Box]:
    """A box for an object whose CDXML stores none (ChemDraw computes it on open)."""
    if node.tag == "fragment":
        return drawn_fragment_bbox(node)
    if node.tag == "arrow":
        ends = [node.get(name, "").split() for name in ("Tail3D", "Head3D")]
        if any(len(end) < 2 for end in ends):
            return None
        (x1, y1), (x2, y2) = ((float(end[0]), float(end[1])) for end in ends)
        length = math.hypot(x2 - x1, y2 - y1) or 1.0
        # The arrowhead widens the shaft sideways only.
        across_x = ARROW_HALF_WIDTH * abs(y2 - y1) / length
        across_y = ARROW_HALF_WIDTH * abs(x2 - x1) / length
        return (min(x1, x2) - across_x, min(y1, y2) - across_y,
                max(x1, x2) + across_x, max(y1, y2) + across_y)
    anchor = node.get("p", "").split()
    if len(anchor) < 2:
        return None
    x, y = float(anchor[0]), float(anchor[1])
    sizes = [float(run.get("size")) for run in node.iter("s") if run.get("size")]
    size = max(sizes, default=10.0)
    widths = text_line_widths(node, size)
    lines = len(widths)
    width = max(widths)
    justification = node.get("CaptionJustification", node.get("Justification", "Left"))
    left = x - width / 2.0 if justification == "Center" else x - width if justification == "Right" else x
    return (left, y - TEXT_ASCENT * size,
            left + width, y + (lines - 1) * line_pitch((run.get("face") for run in node.iter("s")), size) + TEXT_DESCENT * size)


def _page_objects(page: ET.Element):
    """Children of the page, with the members of groups in place of the group."""
    for child in page:
        if child.tag == "group":
            yield from _page_objects(child)
        else:
            yield child


def _bezier(points: List[Point], per_segment: int = CURVE_SAMPLES) -> List[Point]:
    """Sample a CDXML curve (anchor, control, control, anchor, ...) as a polyline."""
    if len(points) < 4:
        return points
    # ChemDraw stores a leading and trailing control point around the anchors.
    pts = points[1:-1] if (len(points) - 4) % 3 == 2 else points
    out: List[Point] = [pts[0]]
    for i in range(0, len(pts) - 3, 3):
        p0, p1, p2, p3 = pts[i:i + 4]
        for k in range(1, per_segment + 1):
            t = k / per_segment
            u = 1 - t
            out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                        u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _curve_path(node: ET.Element) -> List[Point]:
    values = [float(v) for v in node.get("CurvePoints", "").split()]
    return _bezier(list(zip(values[0::2], values[1::2])))


def _box_distance(point: Point, box: Box) -> float:
    return math.hypot(max(box[0] - point[0], point[0] - box[2], 0.0), max(box[1] - point[1], point[1] - box[3], 0.0))


def _joins_arc(path: List[Point], arcs: List[List[Tuple[Point, Point]]]) -> bool:
    """Whether a curve starts or ends on an arc: a species entering or leaving a catalytic cycle."""
    return any(_segment_distance(end, end, a, b) < CURVE_JOIN
               for end in (path[0], path[-1]) for arc in arcs for a, b in arc)


def _curve_issues(page: ET.Element, objects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    arrowheads = ("ArrowheadHead", "ArrowheadTail", "ArrowheadType")
    arcs = [obj["ink"][0] for obj in objects if obj["tag"] == "arrow" and obj["ink"] and len(obj["ink"][0]) > 1]
    # Every bond and label of every structure: (structure id, distance from a point, whether a segment meets it).
    ink = []
    for obj in objects:
        measured = _ink(obj["node"], glyph=True) if obj["tag"] == "fragment" else None
        for begin, end in measured[0] if measured else ():
            ink.append((obj["id"], lambda p, b=begin, e=end: _segment_distance(p, p, b, e),
                        lambda p, q, b=begin, e=end: _segment_distance(p, q, b, e) < INK_CLEARANCE))
        for box in measured[1] if measured else ():
            ink.append((obj["id"], lambda p, b=box: _box_distance(p, b),
                        lambda p, q, b=box: _segment_hits_box(p, q, _pad(b, INK_CLEARANCE))))
    for curve in (c for c in _page_objects(page) if c.tag == "curve" and c.get("Closed") != "yes"):
        path = _curve_path(curve)
        if len(path) < 2:
            continue
        joins = _joins_arc(path, arcs)
        if not joins and all(curve.get(a, "None") == "None" for a in arrowheads):
            continue
        own = set()
        if not joins:  # an electron arrow starts and ends on its own atoms or bonds
            for end in (path[0], path[-1]):
                distances = [distance(end) for _, distance, _ in ink]
                nearest = min(distances, default=math.inf)
                if nearest <= CURVE_END_REACH:
                    own |= {i for i, d in enumerate(distances) if d <= nearest + 0.5}
        hit = {ident for i, (ident, _, meets) in enumerate(ink)
               if i not in own and any(meets(a, b) for a, b in zip(path, path[1:]))}
        for obj in objects:
            if obj["id"] in hit and obj["tag"] == "fragment":
                issues.append({
                    "kind": "curve_collision",
                    "ids": [curve.get("id", ""), obj["id"]],
                    "message": f"Curved arrow {curve.get('id', '')} runs through fragment {obj['id']}.",
                })
    return issues


def _bracket_issues(page: ET.Element, objects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Brackets whose stroke runs through a structure, an arrow or a text."""
    crossed: Dict[str, set] = {}
    for attachment in page.iter("bracketattachment"):
        crossed.setdefault(attachment.get("GraphicID", ""), set()).update(
            bond.get("BondID", "") for bond in attachment.findall("crossingbond"))
    issues: List[Dict[str, Any]] = []
    for node in _page_objects(page):
        if node.get("GraphicType") != "Bracket" or len(node.get("BoundingBox", "").split()) < 4:
            continue
        x1, y1, x2, y2 = (float(v) for v in node.get("BoundingBox").split()[:4])
        stroke = ([((x1, y1), (x2, y2))], [])
        allowed = crossed.get(node.get("id", ""), set())
        for obj in objects:
            if obj["tag"] == "fragment":
                ink = _ink(obj["node"], without=allowed)
                hit = ink is not None and _inks_meet(stroke, ink)
            elif obj.get("ink"):
                hit = _inks_meet(stroke, obj["ink"])
            else:
                hit = _ink_meets_box(stroke, _pad(obj["box"], -TEXT_SLACK / 2.0), 0.0)
            if hit:
                issues.append({
                    "kind": "bracket_collision",
                    "ids": [node.get("id", ""), obj["id"]],
                    "message": f"Bracket {node.get('id', '')} runs through {obj['tag']} {obj['id']}.",
                })
    return issues


def _objects(page: ET.Element) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for child in _page_objects(page):
        if child.tag not in ("fragment", "arrow", "t"):
            continue
        box = _box(child.get("BoundingBox")) or _measured_box(child)
        if box is None:
            continue
        if child.tag == "fragment":
            labels = [b for b in (_box(t.get("BoundingBox")) for t in child.iter("t")) if b]
            box = _union([box, *labels])
        ink = _ink(child) if child.tag == "fragment" else _arrow_ink(child) if child.tag == "arrow" else None
        found.append({"id": child.get("id", ""), "tag": child.tag, "box": box, "node": child, "ink": ink})
    return found


def _text_of(node: ET.Element) -> str:
    return "".join("".join(node.itertext()).split())


def _partners(root: ET.Element) -> List[set]:
    """The ids on each side of every saved reaction step."""
    return [set((step.get(side) or "").split()) for step in root.iter("step")
            for side in ("ReactionStepReactants", "ReactionStepProducts")]


def _plus_issues(objects: List[Dict[str, Any]], partners: List[set]) -> List[Dict[str, Any]]:
    """A "+" must sit on the line of two species, one either side, close to both.

    Two structures that one step has on one side may stand further from it.
    """
    species = []
    for obj in objects:
        if obj["tag"] == "arrow" or (obj["tag"] == "t" and _text_of(obj["node"]) in ("", "+")):
            continue
        box = obj["box"]
        if obj["tag"] == "fragment":
            # A label box often names only its first letter: count the whole label.
            drawn = drawn_fragment_bbox(obj["node"])
            box = _union([box, drawn]) if drawn else box
        species.append((obj, box))
    issues: List[Dict[str, Any]] = []
    for plus in (o for o in objects if o["tag"] == "t" and _text_of(o["node"]) == "+"):
        x1, y1, x2, y2 = plus["box"]
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        # A linear molecule has a flat box, so its line only has to pass through the "+".
        level = [(obj, box) for obj, box in species if box[1] <= y2 and box[3] >= y1]
        left = max((box[2] for _, box in level if (box[0] + box[2]) / 2.0 < cx), default=None)
        right = min((box[0] for _, box in level if (box[0] + box[2]) / 2.0 > cx), default=None)
        inline = not (left is None or right is None or x1 - left > PLUS_MAX_GAP or right - x2 > PLUS_MAX_GAP)
        # Stacked substrates: the "+" sits in a column, one species above and one below.
        column = [box for _, box in species if box[0] <= cx <= box[2]]
        above = max((box[3] for box in column if (box[1] + box[3]) / 2.0 < cy), default=None)
        below = min((box[1] for box in column if (box[1] + box[3]) / 2.0 > cy), default=None)
        stacked = (above is not None and below is not None
                   and y1 - above <= PLUS_MAX_GAP and below - y2 <= PLUS_MAX_GAP)
        row = sorted((box[0], obj["id"]) for obj, box in level if obj["tag"] == "fragment")
        pile = sorted((box[1], obj["id"]) for obj, box in species
                      if obj["tag"] == "fragment" and box[0] <= cx <= box[2])
        joined = any({before, after} <= side for line, at in ((row, cx), (pile, cy))
                     for (start, before), (end, after) in zip(line, line[1:]) if start < at < end
                     for side in partners)
        if not inline and not stacked and not joined:
            issues.append({
                "kind": "stray_plus",
                "ids": [plus["id"]],
                "message": f"The + {plus['id']} is not between two species on its line.",
            })
        elif inline and 0 <= min(x1 - left, right - x2) < PLUS_MIN_CLEARANCE:
            issues.append({
                "kind": "crowded_plus",
                "ids": [plus["id"]],
                "clearance": round(min(x1 - left, right - x2), 1),
                "message": f"The + {plus['id']} has less than {PLUS_MIN_CLEARANCE:g} pt "
                           "of space beside a species.",
            })
    return issues


def frame_issues(cdxml_text: str) -> List[Dict[str, Any]]:
    """Frames whose border runs through text, an arrow, a structure or another frame."""
    page = ET.fromstring(cdxml_text.split("?>", 1)[-1]).find("page")
    frames = {}
    for node in page.iter("graphic"):
        if node.get("GraphicType") == "Rectangle" and _box(node.get("BoundingBox")):
            frames.setdefault(_box(node.get("BoundingBox")), node.get("id", ""))
    others = _objects(page)
    borders = {}
    for (x1, y1, x2, y2), ident in frames.items():
        corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        borders[ident] = list(zip(corners, corners[1:] + corners[:1]))
    issues: List[Dict[str, Any]] = []

    def report(ident: str, other: str, what: str) -> None:
        issues.append({"kind": "frame_crossing", "ids": [ident, other],
                       "message": f"The border of frame {ident} runs through {what} {other}."})

    for ident, border in borders.items():
        for obj in others:
            ink = obj["ink"] or ([], [_pad(obj["box"], -TEXT_SLACK / 2.0)])
            if _inks_meet((border, []), ink):
                report(ident, obj["id"], {"t": "text"}.get(obj["tag"], obj["tag"]))
    for (first, a), (second, b) in combinations(borders.items(), 2):
        if _inks_meet((a, []), (b, [])):
            report(first, second, "frame")
    return issues


def lint_cdxml(cdxml_text: str, max_width: Optional[float] = None) -> List[Dict[str, Any]]:
    """Return a list of issues; an empty list means the geometry checks passed."""
    root = ET.fromstring(cdxml_text)
    page = root.find("page")
    objects = _objects(page) if page is not None else []
    if not objects:
        return [{"kind": "empty", "ids": [], "message": "The page has no drawn objects."}]

    issues: List[Dict[str, Any]] = []
    for first, second in combinations(objects, 2):
        if first["tag"] == second["tag"] == "arrow":
            continue
        if _collide(first, second):
            issues.append({
                "kind": "overlap",
                "ids": [first["id"], second["id"]],
                "message": f"{first['tag']} {first['id']} overlaps {second['tag']} {second['id']}.",
            })

    for obj in objects:
        for run in obj["node"].iter("s"):
            try:
                size = float(run.get("size", ""))
            except ValueError:
                continue
            if size < MIN_FONT_SIZE:
                issues.append({
                    "kind": "small_text",
                    "ids": [obj["id"]],
                    "size": size,
                    "message": f"Text in {obj['tag']} {obj['id']} is {size:g} pt, below {MIN_FONT_SIZE:g} pt.",
                })
                break

    for node in unmarked_radicals(root):
        issues.append({
            "kind": "radical_not_shown",
            "ids": [node.get("id")],
            "message": f"Atom {node.get('id')} is stored as a radical, but no electron dot is drawn beside it.",
        })

    disks = [((x1 + x2) / 2.0, (y1 + y2) / 2.0, abs(x2 - x1) / 2.0)
             for g in page.iter("graphic") if g.get("OvalType") == "Circle Filled"
             for x1, y1, x2, y2 in [[float(v) for v in g.get("BoundingBox", "0 0 0 0").split()[:4]]]]
    for obj in objects:
        if obj["tag"] == "fragment":
            issues.extend(label_issues(obj["node"], obj["id"]))
            issues.extend(crossing_issues(obj["node"], obj["id"], disks))

    issues.extend(_plus_issues(objects, _partners(root)))
    issues.extend(_curve_issues(page, objects))
    issues.extend(_bracket_issues(page, objects))

    if max_width is not None:
        left, _, right, _ = _union([o["box"] for o in objects])
        width = right - left
        if width > max_width:
            issues.append({
                "kind": "too_wide",
                "ids": [],
                "width": round(width, 1),
                "budget": max_width,
                "message": f"The drawing is {width:.0f} pt wide; the budget is {max_width:g} pt.",
            })
    return issues
