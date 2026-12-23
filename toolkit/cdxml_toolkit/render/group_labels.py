"""Where a contracted group's label (OMe, CO2Et, Boc) is drawn, before and after contraction.

The layout has to use the size of the label, not of the atoms it replaces. ``collapse_groups``
therefore moves a group's atoms onto the extent of its label while the structure is still
drawn atom by atom; ``figure_house`` replaces them by the label afterwards.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

from ..cdxml_utils import LABEL_ASCENT, LABEL_DESCENT, label_text_width, segment_hits_box
from ..publication.house_styles import ABBREVIATIONS

Point = Tuple[float, float]
Box = Tuple[float, float, float, float]
_CLEAR = 1.0        # white space around the label
_BOND_START = 0.45  # the bond to the label is hidden behind it up to this part of its length


def label_box(head: Point, text: str, rightwards: bool) -> Box:
    """Box of a label whose attachment letter sits on ``head`` and whose rest reads away from it."""
    width = label_text_width(text)
    if rightwards:
        left = head[0] - label_text_width(text[0]) / 2.0
    else:
        left = head[0] + label_text_width(text[-1]) / 2.0 - width
    return left, head[1] - LABEL_ASCENT, left + width, head[1] + LABEL_DESCENT


def label_side(name: str, head: Point, outside: Point, bonds: Iterable[Tuple[Point, Point]],
               atoms: Iterable[Point]) -> Tuple[bool, bool]:
    """``(reads rightwards, is not ChemDraw's own choice)`` for a group's label.

    ChemDraw writes the label away from its bond. On a steep bond that side can be taken by
    another part of the molecule; the label then goes to the other side when that one is free.
    ``bonds`` and lettered ``atoms`` are those outside the group; the bond to it is left out.
    """
    _, _, forward, leftward = ABBREVIATIONS[name]
    start = (head[0] + (outside[0] - head[0]) * _BOND_START, head[1] + (outside[1] - head[1]) * _BOND_START)
    segments = [*bonds, (start, outside)]
    letters = [(x - 4.0, y - LABEL_ASCENT, x + 4.0, y + LABEL_DESCENT) for x, y in atoms]

    def free(rightwards: bool) -> bool:
        x1, y1, x2, y2 = label_box(head, forward if rightwards else leftward, rightwards)
        box = (x1 - _CLEAR, y1, x2 + _CLEAR, y2)
        return not (any(segment_hits_box(a, b, box) for a, b in segments)
                    or any(a[0] < box[2] and box[0] < a[2] and a[1] < box[3] and box[1] < a[3] for a in letters))

    usual = outside[0] <= head[0]
    if free(usual) or not free(not usual):
        return usual, False
    return not usual, True


def collapse_groups(atoms: List[Dict], bonds: List[Dict], groups: Iterable[tuple]) -> None:
    """Move every group's atoms onto the line its label will cover, beside the attachment atom."""
    groups = list(groups)
    by_index = {a["index"]: a for a in atoms}
    order = [a["index"] for a in atoms]
    inside = {order[i] for _, match, _ in groups for i in match}
    kept = [(b["atom1"], b["atom2"]) for b in bonds if not (b["atom1"] in inside or b["atom2"] in inside)]
    segments = [tuple((by_index[i]["x"], by_index[i]["y"]) for i in pair) for pair in kept]
    letters = [(a["x"], a["y"]) for a in atoms if a["index"] not in inside and a.get("symbol", "C") != "C"]
    for name, match, outside in groups:
        head = by_index[order[match[0]]]
        at = (head["x"], head["y"])
        other = by_index[order[outside]]
        rightwards, _ = label_side(name, at, (other["x"], other["y"]), segments, letters)
        x1, _, x2, _ = label_box(at, ABBREVIATIONS[name][2 if rightwards else 3], rightwards)
        # The layout adds half a letter around every atom.
        far = max(x2 - 3.3, at[0]) if rightwards else min(x1 + 3.3, at[0])
        head["in_label"] = True
        for k, i in enumerate(match[1:], 1):
            atom = by_index[order[i]]
            atom["x"], atom["y"] = at[0] + (far - at[0]) * k / (len(match) - 1), at[1]
            atom["in_label"] = True


__all__ = ["collapse_groups", "label_box", "label_side"]
