"""Evidence from the saved drawing for the conditions and yields in a scheme brief."""
from collections import Counter, defaultdict
import math
from statistics import median
import xml.etree.ElementTree as ET

from ..chemdraw.style_presets import STYLE_PRESETS
from ..text_formatting import normalize_condition_text
from . import figure_house, figure_lint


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


def _linked_lines(step, attr, objects):
    lines = []
    for identifier in step.get(attr, "").split():
        obj = objects.get(identifier)
        if obj is None or obj.tag != "t":
            return None
        lines.extend(figure_house._text_of(obj).splitlines())
    return lines


def _text_key(lines):
    """A layout may wrap a line across several text runs."""
    return " ".join(" ".join(lines).split())


def _side_keys(identifiers, keys):
    return tuple(sorted(key for ident in identifiers for key in keys[ident]))


def inspect_scheme(path, descriptors, brief, input_keys, fragment_keys, arrow_yields, preset, house):
    """Match each brief step to one saved step by the chemistry of both sides.

    An unresolved or ambiguous association stays unverified even when the same
    text appears on another arrow or attached to a product elsewhere on the page.
    """
    root = ET.parse(path).getroot()
    objects = {obj.get("id"): obj for page in root.iter("page") for obj in figure_lint._page_objects(page)}
    arrows = {key for key, obj in objects.items() if obj.tag == "arrow"}
    saved = defaultdict(list)
    arrow_uses = Counter()
    for step in root.iter("step"):
        arrow_uses.update(step.get("ReactionStepArrows", "").split())
        sides = [step.get(attr, "").split() for attr in ("ReactionStepReactants", "ReactionStepProducts")]
        if all(ids and all(ident in fragment_keys for ident in ids) for ids in sides):
            saved[tuple(_side_keys(ids, fragment_keys) for ids in sides)].append(step)

    signatures = [(_side_keys(d.substrates, input_keys), _side_keys(d.products, input_keys))
                  for d in descriptors]
    counts = Counter(signatures)
    rows = []
    for number, (signature, desc, raw) in enumerate(zip(signatures, descriptors, brief["steps"]), 1):
        supplied_yield = raw.get("yield")
        has_yield = supplied_yield not in (None, "")
        supplied = {side: [figure_house.condition_text(line) for line in figure_house._as_list(raw.get(side))]
                    for side in ("above", "below")}
        row = {"step": number, "arrow_id": None, "supplied_conditions": supplied, "above": None, "below": None,
               "conditions_status": "unverified",
               "yield": {"supplied": supplied_yield, "status": "unverified" if has_yield else "not_supplied"}}
        rows.append(row)
        if counts[signature] != 1 or len(saved[signature]) != 1:
            continue
        step = saved[signature][0]
        arrow = step.get("ReactionStepArrows", "")
        if arrow not in arrows or arrow_uses[arrow] != 1:
            continue
        row["arrow_id"] = arrow
        above = row["above"] = _linked_lines(step, "ReactionStepObjectsAboveArrow", objects)
        below = row["below"] = _linked_lines(step, "ReactionStepObjectsBelowArrow", objects)
        if above is None or below is None:
            continue
        wanted_above = [normalize_condition_text(t) for t in desc.above_arrow.text] if desc.above_arrow else []
        wanted_below = [normalize_condition_text(t) for t in desc.below_arrow.text] if desc.below_arrow else []
        condition_lines = below
        if arrow_yields and desc.yield_:
            # Only accept the additional final line, never a matching substring in a condition.
            if below and _text_key(below[:-1]) == _text_key(wanted_below):
                condition_lines = below[:-1]
                row["yield"]["status"] = (
                    "verified" if below[-1] in (desc.yield_, f"({desc.yield_})") else "mismatch")
            elif _text_key(below) == _text_key(wanted_below):
                row["yield"]["status"] = "mismatch"
        if _text_key(above) == _text_key(wanted_above) and _text_key(condition_lines) == _text_key(wanted_below):
            row["conditions_status"] = "verified" if wanted_above or wanted_below else "not_supplied"
        else:
            row["conditions_status"] = "mismatch"
    return {"compared_to": "supplied_brief", "source_image": "not_checked",
            "geometry": _geometry(root, preset, house), "steps": rows}
