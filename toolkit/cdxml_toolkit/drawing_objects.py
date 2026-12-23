"""Page objects that ``build_acs_figure``, ``compose_chemical_figure`` and ``draw_figure`` draw alike.

Brackets, orbitals, straight arrows, frames and eta-n bonds: the accepted options and the CDXML
ChemDraw needs are stated here once. Every writer returns new elements; ``next_id`` is a callable
giving an unused object id, ``color`` an index into the document's colour table. Coordinates are
points, y down.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from xml.etree import ElementTree as ET

from .cdxml_utils import label_boxes, segment_hits_box
from .option_errors import unknown_keys_error


def choice(value, allowed, what: str):
    """``value`` if it is one of ``allowed``; otherwise an error that lists them."""
    if value not in allowed:
        raise ValueError(f"Unknown {what}: {value!r}; accepted: {list(allowed)}")
    return value


def _element(tag: str, color=None, **attributes) -> ET.Element:
    node = ET.Element(tag, {key: str(value) for key, value in attributes.items()})
    if color is not None:
        node.set("color", str(color))
    return node


# ---------------------------------------------------------------- brackets
BRACKET_TYPES = {"Square": "Square", "Round": "Round", "Curly": "Curly",
                 "SquarePair": "Square", "RoundPair": "Round", "CurlyPair": "Curly"}
TS_BRACKET_FIELDS = ("superscript", "charge", "label", "bracket_type", "lip_size", "color")
BRACKET_PAD = 5.0  # white space between a structure's ink and its bracket


def _bracket(start, end, next_id, bracket_type, lip_size, color) -> ET.Element:
    """One bracket along start-end. ChemDraw takes BoundingBox as the two ends of the stroke and
    draws the lips on the right-hand side of someone walking from the first to the second."""
    return _element("graphic", color, id=next_id(), GraphicType="Bracket", BracketType=bracket_type,
                    LipSize=f"{lip_size:g}",
                    BoundingBox=f"{start[0]:.2f} {start[1]:.2f} {end[0]:.2f} {end[1]:.2f}")


def _bracketed_group(graphics, next_id, object_ids, **attributes) -> tuple[ET.Element, list[ET.Element]]:
    group = _element("bracketedgroup", id=next_id(), **attributes)
    if object_ids:
        group.set("BracketedObjectIDs", " ".join(str(i) for i in object_ids))
    attachments = [ET.SubElement(group, "bracketattachment", {"id": str(next_id()), "GraphicID": g.get("id")})
                   for g in graphics]
    return group, attachments


def ts_bracket(box, options: Mapping, next_id, *, color=None, object_ids=()) -> tuple[list[ET.Element], list[dict]]:
    """``[ ]`` around ``box`` with a double dagger: (elements, captions as {x, y, text, align}).

    ``superscript`` replaces the dagger, ``charge`` follows it, ``label`` is centred under the bracket.
    """
    unknown = set(options) - set(TS_BRACKET_FIELDS)
    if unknown:
        raise unknown_keys_error(options, TS_BRACKET_FIELDS, "ts_bracket fields")
    if len(box) != 4:
        raise ValueError("ts_bracket needs a box of four numbers [x1, y1, x2, y2] or two corners")
    kind = BRACKET_TYPES[choice(options.get("bracket_type", "Square"), BRACKET_TYPES, "bracket_type")]
    lip = float(options.get("lip_size", 5.0))
    x1, x2 = sorted((float(box[0]), float(box[2])))
    y1, y2 = sorted((float(box[1]), float(box[3])))
    graphics = [_bracket((x1, y2), (x1, y1), next_id, kind, lip, color),
                _bracket((x2, y1), (x2, y2), next_id, kind, lip, color)]
    group, _ = _bracketed_group(graphics, next_id, object_ids, BracketType=kind)
    mark = options.get("superscript", "\u2021")
    mark = ("" if mark is None else str(mark)) + str(options.get("charge") or "").replace("-", "\u2212")
    captions = []
    if mark:
        captions.append({"x": x2 + 3.5, "y": y1 + 4.0, "text": mark, "align": "Left"})
    if options.get("label"):
        captions.append({"x": (x1 + x2) / 2.0, "y": y2 + 13.0, "text": str(options["label"]), "align": "Center"})
    return [*graphics, group], captions


# ---------------------------------------------------------------- polymer repeat units
REPEAT_UNIT_FIELDS = ("atoms", "label")


def repeat_unit_of(mol, given=None) -> dict | None:
    """The repeat unit to draw: ``given`` checked, else the one SRU group of a CXSMILES, else None.

    Returns its ``atoms``, ``label`` and the two chain atoms next to it (``ends``).

    ``given`` without atoms (or true) takes every atom that is not a wildcard chain end.
    Raises for any other substance group, because nothing here draws it.
    """
    from rdkit import Chem

    if given:
        given = {} if given is True else given
        if not isinstance(given, Mapping):
            raise ValueError('repeat_unit is an object such as {"atoms": [1, 2], "label": "n"}')
        if set(given) - set(REPEAT_UNIT_FIELDS):
            raise unknown_keys_error(given, REPEAT_UNIT_FIELDS, "repeat_unit fields")
        atoms, label = given.get("atoms"), given.get("label", "n")
        if atoms is None:
            atoms = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum()]
    else:
        groups = Chem.GetMolSubstanceGroups(mol)
        if not groups:
            return None
        if len(groups) > 1 or not groups[0].HasProp("TYPE") or groups[0].GetProp("TYPE") != "SRU":
            kinds = [g.GetProp("TYPE") if g.HasProp("TYPE") else "?" for g in groups]
            raise ValueError(f"The SMILES holds substance groups {kinds}; one polymer repeat unit (Sg:n) can be "
                             "drawn. Remove the others, or draw them in a native ChemDraw template")
        atoms, label = list(groups[0].GetAtoms()), groups[0].GetProp("LABEL") if groups[0].HasProp("LABEL") else "n"
    if not atoms or any(not isinstance(a, int) or not 0 <= a < mol.GetNumAtoms() for a in atoms):
        raise ValueError(f"repeat_unit atoms must list zero-based atom indices below {mol.GetNumAtoms()}")
    unit = set(atoms)
    leaving = [b for b in mol.GetBonds() if (b.GetBeginAtomIdx() in unit) != (b.GetEndAtomIdx() in unit)]
    if len(leaving) != 2:
        raise ValueError(f"A repeat unit is joined to the rest of the chain by two bonds; atoms {sorted(unit)} "
                         f"have {len(leaving)}. Write the chain ends as '*', for example *CC(*)Cl with atoms 1, 2, 4")
    outside = tuple(b.GetEndAtomIdx() if b.GetBeginAtomIdx() in unit else b.GetBeginAtomIdx() for b in leaving)
    if outside[0] == outside[1]:
        raise ValueError("Both bonds of the repeat unit lead to the same atom; write each chain end as its own '*'")
    return {"atoms": sorted(unit), "label": str(label), "ends": tuple(sorted(outside))}


def undrawn_groups_warning(mol) -> str | None:
    """What a drawing without repeat units leaves out of ``mol``, as a warning; None when nothing is lost."""
    from rdkit import Chem

    if mol is None or not Chem.GetMolSubstanceGroups(mol):
        return None
    return ("The SMILES marks a polymer repeat unit or other substance group, which this drawing does not show. "
            "draw_figure (kind reaction or molecule) and build_acs_figure draw one repeat unit with its brackets.")


def star_chain_end(node: ET.Element) -> None:
    """Label a wildcard atom ``*``, the usual mark for the end of a polymer chain, instead of ``R``."""
    node.set("NodeType", "GenericNickname")
    node.set("GenericNickname", "*")
    for caption in node.findall("t"):
        runs = caption.findall("s")
        for run in runs[1:]:
            caption.remove(run)
        runs[0].text = "*"


def repeat_unit_brackets(fragment: ET.Element, unit_ids, label: str, next_id) -> tuple[list[ET.Element], dict]:
    """Brackets across the two chain bonds of a repeat unit: (elements, caption for the label).

    The brackets stand upright across a horizontal chain and lie flat across a vertical one, and are
    shortened until they clear the labels and other bonds of the structure.
    """
    unit = set(unit_ids)
    points = {n.get("id"): tuple(float(v) for v in n.get("p").split()[:2])
              for n in fragment.findall("n") if n.get("p")}
    bonds = [(b, b.get("B"), b.get("E")) for b in fragment.findall("b") if {b.get("B"), b.get("E")} <= points.keys()]
    crossing = [(b, *((i, o) if i in unit else (o, i))) for b, i, o in bonds if (i in unit) != (o in unit)]
    if len(crossing) != 2:
        raise ValueError("The repeat unit is not joined to the drawn chain by two bonds")
    middles = [tuple((points[i][k] + points[o][k]) / 2.0 for k in (0, 1)) for _, i, o in crossing]
    if middles[0] == middles[1]:
        raise ValueError("The two chain bonds of the repeat unit are drawn on the same spot")
    upright = abs(middles[1][0] - middles[0][0]) >= abs(middles[1][1] - middles[0][1])
    order = sorted((0, 1), key=lambda k: middles[k][0 if upright else 1])
    crossing, middles = [crossing[k] for k in order], [middles[k] for k in order]
    longest = 0.9 * math.dist(points[crossing[0][1]], points[crossing[0][2]])
    boxes = [box for _, box in label_boxes(fragment, glyph=True)]

    def reach(mid, bond, sign, inwards) -> float:
        """How far the bracket can run from the chain bond towards ``sign``, lip (``inwards``) included."""
        length = longest
        while length > 0.35 * longest:
            along, lip = sign * (length + 1.5), 5.0 * inwards
            tip, lip = ((mid[0], mid[1] + along), (mid[0] + lip, mid[1] + along)) if upright else (
                (mid[0] + along, mid[1]), (mid[0] + along, mid[1] + lip))
            thin = (min(mid[0], tip[0]) - 1.0, min(mid[1], tip[1]) - 1.0,
                    max(mid[0], tip[0]) + 1.0, max(mid[1], tip[1]) + 1.0)
            if not any(segment_hits_box(mid, tip, box) or segment_hits_box(tip, lip, box) for box in boxes) and not any(
                    segment_hits_box(points[a], points[b], thin) for other, a, b in bonds if other is not bond):
                break
            length -= 0.5
        return length

    graphics = []
    for (bond, _, _), mid, first in zip(crossing, middles, (True, False)):
        low, high = (reach(mid, bond, sign, 1 if first else -1) for sign in (-1, 1))
        if upright:
            ends = ((mid[0], mid[1] + high), (mid[0], mid[1] - low))
        else:
            ends = ((mid[0] - low, mid[1]), (mid[0] + high, mid[1]))
        graphics.append(_bracket(*(ends if first else ends[::-1]), next_id, "Square", 4.0, None))
    group, attachments = _bracketed_group(graphics, next_id, unit_ids, BracketUsage="SRU", SRULabel=label)
    for attachment, (bond, inner, _) in zip(attachments, crossing):
        ET.SubElement(attachment, "crossingbond", {"id": str(next_id()), "BondID": bond.get("id"),
                                                   "InnerAtomID": inner})
    last = [float(v) for v in graphics[1].get("BoundingBox").split()]
    caption = {"x": max(last[0], last[2]) + 2.0, "y": max(last[1], last[3]) + 3.0, "text": label, "align": "Left"}
    return [*graphics, group], caption


# ---------------------------------------------------------------- orbitals
_LOBE = 7.5 / 18.0  # width of a lobe, as a part of its length
_NATIVE = {"shaded": "Shaded", "filled": "Filled", "unfilled": ""}
SHADINGS = tuple(_NATIVE)
# kind -> (native name per shading or None, overall length / centre-to-tip length)
_ORBITALS = {
    "s": ({"shaded": "sShaded", "filled": "sFilled", "unfilled": "s"}, 2.0),
    "oval": ({"shaded": "ovalShaded", "filled": "ovalFilled", "unfilled": "oval"}, 2.0),
    "lobe": ({"shaded": "lobeShaded", "filled": "lobeFilled", "unfilled": "lobe"}, 1.0),
    "p": ({"shaded": "p", "filled": "pFilled"}, 2.0),
    "sp3": ({"shaded": "hybridMinus", "filled": "hybridMinusFilled"}, 1.4),
    "dz2": ({"shaded": "dz2Minus", "filled": "dz2MinusFilled"}, 2.0),
    "dxy": ({"shaded": "dxy", "filled": "dxyFilled"}, 2.0),
}
_ORBITALS.update({name: _ORBITALS["sp3"] for name in ("sp", "sp2", "hybrid")})
# ChemDraw has no open form of these, so they are drawn from open lobes: (native, turn in degrees,
# length and width as parts of the centre-to-tip length).
_OPEN_FORMS = {
    "p": (("lobe", 0, 1.0, _LOBE), ("lobe", 180, 1.0, _LOBE)),
    "sp3": (("lobe", 0, 1.0, _LOBE), ("lobe", 180, 0.4, _LOBE)),
    "dz2": (("lobe", 0, 1.0, _LOBE), ("lobe", 180, 1.0, _LOBE), ("oval", 90, 0.45, 0.13)),
    "dxy": tuple(("lobe", turn, 1.0, _LOBE) for turn in (0, 90, 180, 270)),
}
_OPEN_FORMS.update({name: _OPEN_FORMS["sp3"] for name in ("sp", "sp2", "hybrid")})
ORBITAL_KINDS = tuple(_ORBITALS)
# "pShaded" is ChemDraw's name for a picture with a hybrid's small back lobe; a shaded p orbital is "p".
NATIVE_ORBITALS = {name: name for base in ("s", "oval", "lobe", "p", "hybridPlus", "hybridMinus", "dz2Plus",
                                          "dz2Minus", "dxy") for name in (base, f"{base}Filled")}
NATIVE_ORBITALS.update({name: name for name in ("sShaded", "ovalShaded", "lobeShaded")}, pShaded="p")
ORBITAL_FIELDS = ("kind", "orbital_type", "shaded", "angle", "angle_deg", "size", "length", "width")


def orbital(center, options: Mapping, next_id, *, color=None) -> tuple[list[ET.Element], tuple]:
    """One orbital centred on ``center`` (a lobe or hybrid starts there): (elements, bounding box).

    ``kind`` with ``shaded``, or a native ``orbital_type``. ``angle`` is where the main lobe points, in
    degrees clockwise from the right (-90, the default, is up). ``size`` is the overall length;
    ``length`` the distance from the centre to the tip.
    """
    for one, other in (("kind", "orbital_type"), ("angle", "angle_deg"), ("size", "length")):
        if options.get(one) is not None and options.get(other) is not None:
            raise ValueError(f"An orbital takes {one} or {other}, not both")
    shading = options.get("shaded")
    if isinstance(shading, bool):
        shading = "shaded" if shading else "unfilled"
    if shading is not None:
        choice(shading, SHADINGS, "orbital shading")
    kind, native = options.get("kind"), options.get("orbital_type")
    if native in NATIVE_ORBITALS and (shading is None or native not in _ORBITALS):
        if shading is not None:
            raise ValueError(f"orbital_type {native!r} already names its shading; give kind and shaded instead")
        names, factor, parts = None, 2.0, ((NATIVE_ORBITALS[native], 0, 1.0, _LOBE),)
        if native.startswith("lobe"):
            factor = 1.0
        elif native.startswith("hybrid"):
            factor = 1.4
        kind = "s" if native.startswith("s") else native
    else:
        if native is not None:
            choice(native, [*NATIVE_ORBITALS, *_ORBITALS], "orbital_type")
        kind = choice(kind or native or "p", ORBITAL_KINDS, "orbital kind")
        names, factor = _ORBITALS[kind]
        shading = shading or "shaded"
        parts = ((names[shading], 0, 1.0, _LOBE),) if shading in names else _OPEN_FORMS[kind]
    angle = options.get("angle", options.get("angle_deg"))
    angle = -90.0 if angle is None else float(angle)
    if options.get("size") is not None:
        length = float(options["size"]) / factor
    else:
        length = float(options.get("length") or (9.0 if kind == "s" else 18.0))
    if not length > 0:
        raise ValueError("An orbital's size must be positive")
    cx, cy = float(center[0]), float(center[1])
    elements, xs, ys = [], [], []
    for name, turn, long_part, wide_part in parts:
        theta = math.radians(angle + turn)
        along = (math.cos(theta), math.sin(theta))
        major = length * long_part
        width = options.get("width")
        minor = major if kind == "s" else float(width) if width is not None and len(parts) == 1 else length * wide_part
        tip = (cx + major * along[0], cy + major * along[1])
        side = (cx - minor * along[1], cy + minor * along[0])
        elements.append(_element(
            "graphic", color, id=next_id(), GraphicType="Orbital", OrbitalType=name,
            BoundingBox=f"{cx:.2f} {cy:.2f} {tip[0]:.2f} {tip[1]:.2f}", Center3D=f"{cx:.2f} {cy:.2f} 0",
            MajorAxisEnd3D=f"{tip[0]:.2f} {tip[1]:.2f} 0", MinorAxisEnd3D=f"{side[0]:.2f} {side[1]:.2f} 0"))
        xs += [tip[0], side[0], 2 * cx - tip[0], 2 * cx - side[0]]
        ys += [tip[1], side[1], 2 * cy - tip[1], 2 * cy - side[1]]
    if len(elements) > 1:
        group = _element("group", id=next_id())
        group.extend(elements)
        elements = [group]
    return elements, (min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------- straight arrows and frames
ARROW_STYLES = ("forward", "dashed", "failed", "resonance", "equilibrium", "retro")
_ARROW_ALIASES = {"solid": "forward", "reversible": "equilibrium", "retrosynthetic": "retro"}
LINE_STYLES = ("line", "solid", "dashed")


def straight_arrow(start, end, style, next_id, *, line_width="0.6", color=None) -> list[ET.Element]:
    """A reaction arrow from ``start`` to ``end``; an equilibrium is two half-headed arrows."""
    style = _ARROW_ALIASES.get(style, style)
    choice(style, (*ARROW_STYLES, *_ARROW_ALIASES), "arrow style")
    length = math.dist(start, end)
    if length == 0:
        raise ValueError("Arrow length must be nonzero")

    def arrow(a, b, head="Full") -> ET.Element:
        return _element("arrow", color, id=next_id(), FillType="None", ArrowheadHead=head, ArrowheadType="Solid",
                        HeadSize="1000", ArrowheadCenterSize="875", ArrowheadWidth="250", LineWidth=line_width,
                        Head3D=f"{b[0]:.2f} {b[1]:.2f} 0", Tail3D=f"{a[0]:.2f} {a[1]:.2f} 0")

    if style == "equilibrium":
        sx, sy = -(end[1] - start[1]) / length * 4, (end[0] - start[0]) / length * 4
        return [arrow(start, end, "HalfLeft"),
                arrow((end[0] + sx, end[1] + sy), (start[0] + sx, start[1] + sy), "HalfLeft")]
    node = arrow(start, end)
    node.attrib.update({
        "dashed": {"LineType": "Dashed"}, "failed": {"NoGo": "Cross"}, "resonance": {"ArrowheadTail": "Full"},
        "retro": {"ArrowShaftSpacing": "300", "ArrowheadType": "Angle", "LineType": "Double"},
    }.get(style, {}))
    return [node]


def straight_line(start, end, style, next_id, *, line_width="0.6", color=None) -> ET.Element:
    """A line without heads; ``dashed`` changes only the stroke."""
    choice(style, LINE_STYLES, "line style")
    node, = straight_arrow(start, end, "dashed" if style == "dashed" else "forward", next_id,
                           line_width=line_width, color=color)
    node.set("ArrowheadHead", "None")
    return node


def frame_style(node: ET.Element, *, rounded: bool = False, dashed: bool = False, filled: bool = False) -> None:
    """Outline of a Rectangle or Oval graphic. ChemDraw reads it from RectangleType/OvalType, not LineType."""
    oval = node.get("GraphicType") == "Oval"
    flags = [name for name, on in (("Circle", oval and filled), ("Filled", oval and filled),
                                   ("RoundEdge", rounded and not oval), ("Dashed", dashed)) if on]
    if flags:
        node.set("OvalType" if oval else "RectangleType", " ".join(flags))


# ---------------------------------------------------------------- eta-n bonds
HAPTO_FIELDS = ("metal_atom", "ligand_atoms", "bond_display", "bond_order")
_HAPTO_ORDERS = ("1", "dative")
BOND_DISPLAYS = ("Solid", "Dash", "Hash", "Bold", "Wavy", "WedgeBegin", "WedgeEnd", "WedgedHashBegin", "WedgedHashEnd",
                 "HollowWedgeBegin", "HollowWedgeEnd", "WavyWedgeBegin", "WavyWedgeEnd", "Dot", "DashDot")


def hapto_bond(options: Mapping, atom_ids, points, next_id) -> tuple[ET.Element, ET.Element]:
    """The centroid node of an eta-n ligand and its bond to the metal.

    The default is a plain line; ``bond_order: "dative"`` draws an arrow from the ligand to the metal.
    """
    if set(options) - set(HAPTO_FIELDS):
        raise unknown_keys_error(options, HAPTO_FIELDS, "multi_attachments fields")
    try:
        metal, ligand = int(options["metal_atom"]), [int(k) for k in options["ligand_atoms"]]
    except KeyError as exc:
        raise ValueError(f"multi_attachments needs {exc.args[0]}") from None
    if not ligand or any(not 0 <= k < len(points) for k in (metal, *ligand)):
        raise ValueError(f"Invalid multi_attachments atom indices; the molecule has atoms 0 to {len(points) - 1}")
    order = str(options.get("bond_order") or "1")
    choice(order, _HAPTO_ORDERS, "multi_attachments bond_order")
    display = options.get("bond_display")
    display = None if display in (None, "", "None") else choice(display, BOND_DISPLAYS, "multi_attachments bond_display")
    if order == "dative" and display:
        raise ValueError("ChemDraw draws a dative bond as an arrow and ignores bond_display; leave out bond_order "
                         f"for a {display} line, or leave out bond_display for the arrow from the ligand to the metal")
    x = sum(points[k][0] for k in ligand) / len(ligand)
    y = sum(points[k][1] for k in ligand) / len(ligand)
    node = _element("n", id=next_id(), p=f"{x:.2f} {y:.2f}", NodeType="MultiAttachment",
                    Attachments=" ".join(str(atom_ids[k]) for k in ligand))
    bond = _element("b", id=next_id(), B=node.get("id"), E=atom_ids[metal])
    if order == "dative":
        bond.set("Order", "dative")
    if display:
        bond.set("Display", display)
    return node, bond
