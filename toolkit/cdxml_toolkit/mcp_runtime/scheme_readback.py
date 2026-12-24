"""Evidence from the saved drawing for the conditions and yields in a scheme brief."""
from collections import Counter, defaultdict
import math
from statistics import median
import xml.etree.ElementTree as ET

from ..chemdraw.style_presets import STYLE_PRESETS
from ..cdxml_utils import fragment_bbox
from ..text_formatting import drawn_text, normalize_condition_text
from . import figure_house, figure_lint
from .reaction_cleanup_validation import condition_near_arrow, product_yield_binding, resolved_arrow_object


FACING_REACH = 6.0  # pt past the end of an arrow at which its structure is looked for
NUMBER_REACH = 12.0  # pt under a structure in which its number starts


def _geometry(root, preset, house):
    attributes = {"bond_length_pt": "BondLength", "line_width_pt": "LineWidth",
                  "bold_width_pt": "BoldWidth", "margin_width_pt": "MarginWidth",
                  "hash_spacing_pt": "HashSpacing", "bond_spacing_pct": "BondSpacing",
                  "label_size_pt": "LabelSize", "chain_angle_deg": "ChainAngle"}
    defaults = {name: float(root.get(attr)) if root.get(attr) else None
                for name, attr in attributes.items()}
    expected = dict(STYLE_PRESETS[preset]["attributes"])
    if house:
        expected.update(figure_house.measured_geometry_settings(house, float(expected["BondLength"])))
    differences = {}
    for name, attr in attributes.items():
        if attr in expected and defaults[name] != float(expected[attr]):
            differences[name] = {"expected": float(expected[attr]), "actual": defaults[name]}
    lengths = []
    for page in root.iter("page"):
        for obj in figure_lint._page_objects(page):
            if obj.tag == "fragment":
                ink = figure_lint._ink(obj)
                if ink:
                    lengths.extend(math.dist(begin, end) for begin, end in ink[0])
    return {"document_defaults": defaults,
            "bond_lengths_pt": {"count": len(lengths), "median": round(median(lengths), 3) if lengths else None},
            "preset_comparison": {"preset": preset, "house_style": house.slug if house else None,
                                  "status": "mismatch" if differences else "matched",
                                  "differences": differences},
            "journal_compliance": "not_checked"}


def _reactions_as_drawn(objects):
    """What the arrows of a catalytic cycle say by their position: [arrow ids, species before, species after].

    An arrow runs from the structure behind its tail to the one ahead of its head. A curve that joins it
    brings in, or with an arrowhead takes out, the structure at its other end. Two arcs that touch show
    one reaction. The step records of the file are not used.
    """
    boxes = {ident: figure_lint.drawn_fragment_bbox(obj) for ident, obj in objects.items() if obj.tag == "fragment"}
    numbers = {}
    for obj in objects.values():  # an arrow stops short of the number under a structure too
        box = figure_lint._measured_box(obj) if obj.tag == "t" else None
        under = [i for i, (left, _, right, bottom) in boxes.items() if box
                 and left < (box[0] + box[2]) / 2.0 < right and 0.0 < box[1] - bottom < NUMBER_REACH]
        if under:
            numbers[under[0]] = box

    def facing(tip, before):
        length = math.dist(tip, before) or 1.0
        ahead = tuple(t + (t - b) / length * FACING_REACH for t, b in zip(tip, before))

        def away(ident):
            """How far a structure is with its number, and how far the nearer of the two: a small number leaves
            the corners of their common box empty."""
            own = [boxes[ident], numbers.get(ident, boxes[ident])]
            common = min(b[0] for b in own), own[0][1], max(b[2] for b in own), own[1][3]
            return (figure_lint._box_distance(ahead, common)
                    + min(figure_lint._box_distance(ahead, box) for box in own))

        return min(boxes, key=lambda ident: (away(ident), ident))

    drawn = []
    for ident, obj in objects.items():
        ink = figure_lint._arrow_ink(obj) if obj.tag == "arrow" else None
        if not ink or not boxes:
            continue
        path = [ink[0][0][0], *(end for _, end in ink[0])]
        row = [[ident], [facing(path[0], path[1])], [facing(path[-1], path[-2])], ink[0]]
        twin = next((r for r in drawn if len(r[3]) > 1 and len(ink[0]) > 1 and _touch(r[3], ink[0])), None)
        if twin:
            for mine, more in zip(twin, row):
                mine.extend(more)
        else:
            drawn.append(row)
    for obj in objects.values():
        path = figure_lint._curve_path(obj) if obj.tag == "curve" else ()
        if len(path) < 2 or not boxes:
            continue
        leaves = obj.get("ArrowheadHead", "None") != "None"
        joint = path[0] if leaves else path[-1]
        row = min(drawn, key=lambda r: _touch_distance([(joint, joint)], r[3]), default=None)
        if row is None or _touch_distance([(joint, joint)], row[3]) > figure_lint.CURVE_JOIN:
            continue
        ends = path if joint == path[0] else path[::-1]
        row[2 if leaves else 1].append(facing(ends[-1], ends[-2]))
    return [row[:3] for row in drawn]


def _first_arrow(objects, step):
    """The arrow of a step; the first of two arcs that show one reaction on two circles."""
    ids = step.get("ReactionStepArrows", "").split()
    arrows = [resolved_arrow_object(objects, ident) for ident in ids]
    return arrows[0] if arrows and all(arrow is not None for arrow in arrows) else None


def _touch_distance(first, second):
    return min(figure_lint._segment_distance(*a, *b) for a in first for b in second)


def _touch(first, second):
    return _touch_distance(first, second) < figure_lint.CURVE_JOIN


def _linked_lines(step, attr, objects):
    lines = []
    for identifier in step.get(attr, "").split():
        obj = objects.get(identifier)
        if obj is not None and obj.tag == "fragment":
            continue  # a reagent drawn as a structure
        if obj is None or obj.tag != "t":
            return None
        lines.extend(figure_house._text_of(obj).splitlines())
    return lines


def _text_key(lines):
    """A layout may wrap a line across several text runs."""
    return " ".join(" ".join(lines).split())


def _side_keys(identifiers, keys):
    return tuple(sorted(key for ident in identifiers for key in keys[ident]))


def inspect_scheme(path, descriptors, brief, input_keys, fragment_keys, arrow_yields, preset, house, cycle=False):
    """Match each brief step to one saved step by the chemistry of both sides.

    ``saved_step`` is missing when no saved step has the same species on the same sides.
    In a ``cycle``, ``drawn_step`` says whether the arrows stand between those species on the page, and
    ``unexpected_arrows`` lists the arrows that show a reaction the brief does not have.
    An unresolved or ambiguous association stays unverified even when the same
    text appears on another arrow or attached to a product elsewhere on the page.
    """
    root = ET.parse(path).getroot()
    objects = {obj.get("id"): obj for page in root.iter("page") for obj in figure_lint._page_objects(page)}
    bond = float(root.get("BondLength", 14.4))
    steps = list(root.iter("step"))
    single_step = len(descriptors) == len(steps) == 1
    saved = defaultdict(list)
    arrow_uses = Counter()
    for step in steps:
        arrow = _first_arrow(objects, step)
        if arrow is not None:
            arrow_uses[arrow.get("id")] += 1
        sides = [step.get(attr, "").split() for attr in ("ReactionStepReactants", "ReactionStepProducts")]
        if all(ids and all(ident in fragment_keys for ident in ids) for ids in sides):
            saved[tuple(_side_keys(ids, fragment_keys) for ids in sides)].append(step)

    signatures = [(_side_keys(d.substrates, input_keys), _side_keys(d.products, input_keys))
                  for d in descriptors]
    counts = Counter(signatures)
    shown, unexpected = Counter(), []
    for ids, before, after in _reactions_as_drawn(objects) if cycle else ():
        signature = _side_keys(before, fragment_keys), _side_keys(after, fragment_keys)
        shown[signature] += 1
        if signature not in counts:
            unexpected += ids
    rows = []
    for number, (signature, desc, raw) in enumerate(zip(signatures, descriptors, brief["steps"]), 1):
        supplied_yield = raw.get("yield")
        has_yield = supplied_yield not in (None, "")
        supplied = {}
        for side in ("above", "below"):
            structures, lines = figure_house.arrow_content(brief, raw, side)
            supplied[side] = structures + [figure_house.condition_text(line) for line in lines]
        row = {"step": number, "arrow_id": None,
               "saved_step": "matched" if len(saved[signature]) >= counts[signature] else "missing",
               "supplied_conditions": supplied, "above": None, "below": None,
               "conditions_status": "unverified",
               "yield": {"supplied": supplied_yield, "status": "unverified" if has_yield else "not_supplied"}}
        if cycle:
            row["drawn_step"] = "matched" if shown[signature] == counts[signature] else "missing"
        rows.append(row)
        if counts[signature] != 1 or len(saved[signature]) != 1:
            continue
        step = saved[signature][0]
        arrow = _first_arrow(objects, step)
        if arrow is None or arrow_uses[arrow.get("id")] != 1:
            continue
        row["arrow_id"] = arrow.get("id")
        above = row["above"] = _linked_lines(step, "ReactionStepObjectsAboveArrow", objects)
        below = row["below"] = _linked_lines(step, "ReactionStepObjectsBelowArrow", objects)
        if above is None or below is None:
            continue
        near_arrow = {"above": True, "below": True}
        if single_step:
            for side, attr in (("above", "ReactionStepObjectsAboveArrow"),
                               ("below", "ReactionStepObjectsBelowArrow")):
                drawn = [objects[i] for i in step.get(attr, "").split()]
                boxes = [fragment_bbox(obj) for obj in drawn if obj.tag == "fragment"]
                depth = max((box[3] - box[1] + 2 * bond for box in boxes if box), default=0.0)
                near_arrow[side] = all(
                    condition_near_arrow(obj, arrow, side, bond, depth if obj.tag == "t" else 0.0) for obj in drawn)
        for content, attr in ((desc.above_arrow, "ReactionStepObjectsAboveArrow"),
                              (desc.below_arrow, "ReactionStepObjectsBelowArrow")):
            wanted = _side_keys(content.structures if content else (), input_keys)
            if wanted != _side_keys((i for i in step.get(attr, "").split() if i in fragment_keys), fragment_keys):
                near_arrow["above"] = False  # another structure than the brief names stands at the arrow
        wanted_above = [drawn_text(normalize_condition_text(t)) for t in desc.above_arrow.text] if desc.above_arrow else []
        wanted_below = [drawn_text(normalize_condition_text(t)) for t in desc.below_arrow.text] if desc.below_arrow else []
        condition_lines = below
        if arrow_yields and desc.yield_:
            # Only accept the additional final line, never a matching substring in a condition.
            if below and _text_key(below[:-1]) == _text_key(wanted_below):
                condition_lines = below[:-1]
                row["yield"]["status"] = (
                    "verified" if near_arrow["below"] and below[-1] in (desc.yield_, f"({desc.yield_})") else "mismatch")
            elif _text_key(below) == _text_key(wanted_below):
                row["yield"]["status"] = "mismatch"
            if row["yield"]["status"] == "verified":
                row["yield_evidence"] = {"method": "explicit_step_below_arrow", "arrow_id": arrow.get("id")}
        if has_yield and row["yield"]["status"] == "unverified" and single_step:
            # A diagram may put the yield beside the product without an explicit CDXML link.
            # Match only the displayed spelling for this product, never a substring in a condition.
            value = figure_house.format_yield(str(supplied_yield), house.convention("yield_format") if house else None)
            spellings = {value, f"({value})"}
            if house and desc.products:
                labels = {s["id"]: s.get("label") for s in brief.get("species", [])}
                label = labels.get(desc.main_product)
                suffix = figure_house.yield_suffix(value, house)
                if label and suffix:
                    spellings.add(f"{label}{suffix}")
            evidence = product_yield_binding(objects, step, spellings, bond)
            # The brief renderer puts this yield on its main product. XML IDs and
            # ordering can change on save, so use an unambiguous chemical match.
            target_keys = sorted(input_keys[desc.main_product])
            matching = [ident for ident in step.get("ReactionStepProducts", "").split()
                        if sorted(fragment_keys[ident]) == target_keys]
            if evidence and matching == [evidence["product_fragment_id"]]:
                row["yield"]["status"] = evidence.pop("status")
                row["yield_evidence"] = evidence
        if (all(near_arrow.values()) and _text_key(above) == _text_key(wanted_above)
                and _text_key(condition_lines) == _text_key(wanted_below)):
            row["conditions_status"] = "verified" if wanted_above or wanted_below else "not_supplied"
        else:
            row["conditions_status"] = "mismatch"
    return {"compared_to": "supplied_brief", "source_image": "not_checked",
            "geometry": _geometry(root, preset, house), "steps": rows, "unexpected_arrows": unexpected}
