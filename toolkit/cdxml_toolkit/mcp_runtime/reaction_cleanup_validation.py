"""Read back a single reaction before publishing a native layout change."""

from collections import Counter, defaultdict
from itertools import groupby
from math import dist, isfinite
from pathlib import Path
from unicodedata import normalize
from xml.etree import ElementTree as ET

from ..cdxml_utils import fragment_bbox, get_text_content
from ..chemistry_semantics import has_generic_atoms, read_fragments, semantic_key, stereo_smiles
from ..chemdraw.style_presets import STYLE_PRESETS
from ..publication.house_styles import ABBREVIATIONS
from ..rdkit_utils import frag_to_mol
from . import figure_lint

SIDES = {
    "reactants": "ReactionStepReactants",
    "products": "ReactionStepProducts",
    "above": "ReactionStepObjectsAboveArrow",
    "below": "ReactionStepObjectsBelowArrow",
}


def resolved_arrow(objects, step):
    """Resolve one explicit step arrow, including CDXML's legacy graphic reference."""
    ids = step.get("ReactionStepArrows", "").split()
    return resolved_arrow_object(objects, ids[0]) if len(ids) == 1 else None


def resolved_arrow_object(objects, identifier):
    obj = objects.get(identifier)
    if obj is not None and obj.tag == "graphic":
        obj = objects.get(obj.get("SupersededBy"))
    return obj if obj is not None and obj.tag == "arrow" else None


def _text(obj):
    return " ".join(get_text_content(obj).split())


def _text_position(obj):
    box = figure_lint._box(obj.get("BoundingBox"))
    if box:
        return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    pos = obj.get("p", "").split()
    return tuple(map(float, pos[:2])) if len(pos) >= 2 else None


def _yield_targets(objects, item, bond):
    point = _text_position(item)
    if point is None:
        return []
    x, y = point
    targets = []
    for obj in objects.values():
        if obj.tag != "fragment":
            continue
        box = fragment_bbox(obj)
        if box is None:
            continue
        left, _, right, bottom = box
        if left - bond / 2 <= x <= right + bond / 2 and -bond / 4 <= y - bottom <= 3 * bond:
            targets.append(obj.get("id"))
    return targets


def product_yield_binding(objects, step, spellings, bond):
    """A unique matching free caption immediately below exactly one product is positional evidence."""
    linked = {ident for attr in SIDES.values() for ident in step.get(attr, "").split()}
    matches = [obj for obj in objects.values() if obj.tag == "t" and _text(obj) in spellings]
    if len(matches) != 1 or matches[0].get("id") in linked:
        return {}
    targets = _yield_targets(objects, matches[0], bond)
    if len(targets) != 1 or targets[0] not in step.get(SIDES["products"], "").split():
        return {}
    return {
        "status": "verified",
        "method": "unique_text_below_product",
        "product_fragment_id": targets[0],
        "text_id": matches[0].get("id"),
    }


def _point(value):
    coords = [float(x) for x in (value or "").split()]
    if len(coords) < 2 or not all(isfinite(x) for x in coords):
        raise ValueError("invalid_arrow_geometry")
    return coords[:2]


def condition_near_arrow(obj, arrow, side, bond, between=0.0):
    """Check the displayed condition against the segment and its requested side.

    *between* is the height of the structures drawn between the arrow and the text.
    """
    box = fragment_bbox(obj) if obj.tag == "fragment" else figure_lint._box(obj.get("BoundingBox"))
    if box:
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    else:
        point = _text_position(obj)
        if point is None:
            return False
        x, y = point
    tail, head = _point(arrow.get("Tail3D")), _point(arrow.get("Head3D"))
    length = dist(tail, head)
    if not length:
        return False
    ux, uy = (head[0] - tail[0]) / length, (head[1] - tail[1]) / length
    dx, dy = x - tail[0], y - tail[1]
    along = dx * ux + dy * uy
    across = (dy * ux - dx * uy) * (-1 if ux < 0 else 1)
    distance = -across if side == "above" else across
    # A tall reagent or multiline caption can extend further while its near edge
    # is still associated with the shaft. Its center must project onto the arrow.
    half_height = (abs(uy) * (box[2] - box[0]) + abs(ux) * (box[3] - box[1])) / 2 if box else 0
    return -bond <= along <= length + bond and 0 < distance <= 3 * bond + half_height + between


_GROUP_LABELS = {
    spelling: name for name, (_, _, right, left) in ABBREVIATIONS.items() for spelling in (name, right, left)
}


def _atom_label(atom, info):
    node = info["xml"]
    label = node.find("t")
    if label is None:
        return ""
    text = normalize("NFKC", get_text_content(label)).replace("−", "-")
    if info["is_abbrev"]:
        # Only known chemical groups with a saved expansion have reversible aliases.
        return _GROUP_LABELS.get(text, text) if node.find("fragment") is not None else text
    symbol = atom.GetSymbol()
    isotope = atom.GetIsotope()
    hydrogens = atom.GetTotalNumHs()
    hydrogen = ("H" + (str(hydrogens) if hydrogens > 1 else "")) if hydrogens else ""
    element = (str(isotope) if isotope else "") + symbol
    charge = atom.GetFormalCharge()
    magnitude = str(abs(charge)) if abs(charge) > 1 else ""
    sign = "+" if charge > 0 else "-" if charge < 0 else ""
    forms = {element + hydrogen, hydrogen + element}
    if symbol == "H" and isotope in (2, 3) and not hydrogen:
        forms.add("D" if isotope == 2 else "T")
    for formula in forms:
        if text in {formula + magnitude + sign, formula + sign + magnitude}:
            return element + hydrogen + magnitude + sign
    return text


def _atom_labels(objects, keys):
    """Attach visible labels to chemical sites, independent of document IDs."""
    from rdkit import Chem

    labels = []
    for identifier, frag in objects.items():
        if frag.tag != "fragment":
            continue
        mol, atoms = frag_to_mol(frag)
        if mol is None:
            raise ValueError("unreadable_atom_labels")
        ranks = Chem.CanonicalRankAtoms(mol, breakTies=False, includeAtomMaps=False)
        for info in atoms:
            index = info["idx"]
            label = _atom_label(mol.GetAtomWithIdx(index), info)
            if label:
                labels.append((tuple(sorted(keys[identifier])), ranks[index], label))
    return sorted(labels)


# ChemDraw can name a specific font face in its font table as well as setting
# the CDXML bold/italic bits. Match only the standard faces of these families.
_NAMED_FACES = {
    f"{family} {suffix}": (family, bits)
    for family in ("arial", "times new roman", "courier new")
    for suffix, bits in (("regular", 0), ("bold", 1), ("italic", 2), ("bold italic", 3))
}


def _effective_face(name, face):
    family, font_bits = _NAMED_FACES.get(name, (name, 0))
    return family, int(face) | font_bits


def _style(root):
    # IDs are document-local, including font-table IDs.
    fonts = {f.get("id"): f.get("name", "").casefold() for f in root.findall("fonttable/font")}
    style = {
        key: float(root.get(key)) for key in STYLE_PRESETS["acs1996"]["attributes"] if key in root.attrib
    }
    style.setdefault("CaptionFace", 0.0)
    for name in ("LabelFont", "CaptionFont"):
        if root.get(name):
            face = name.replace("Font", "Face")
            font = fonts.get(root.get(name), root.get(name))
            style[name], style[face] = _effective_face(font, style.get(face, 0))
    return style


def _ink_styles(root, objects):
    """Effective caption runs and bond strokes; native saves can renumber font and color tables."""
    fonts = {f.get("id"): f.get("name", "").casefold() for f in root.findall("fonttable/font")}
    colors = {"0": (0, 0, 0), "1": (255, 255, 255)}
    for i, color in enumerate(root.findall("colortable/color"), 2):
        colors[str(i)] = tuple(round(255 * float(color.get(ch, 0))) for ch in "rgb")
    captions, strokes = [], []
    for obj in objects.values():
        if obj.tag == "t" and _text(obj) != "+":
            chars = []
            for run in obj.iter("s"):
                fid = run.get("font", root.get("CaptionFont", ""))
                size = float(run.get("size", root.get("CaptionSize", 10)))
                face = int(run.get("face", root.get("CaptionFace", 0)))
                color = colors[run.get("color", obj.get("color", root.get("color", "0")))]
                font, face = _effective_face(fonts.get(fid, fid), face)
                style = (font, size, face, color)
                chars.extend((c, style) for c in (run.text or "") if not c.isspace())
            captions.append(
                [(style, "".join(c for c, _ in group)) for style, group in groupby(chars, key=lambda x: x[1])]
            )
        if obj.tag == "fragment":
            for bond in obj.findall("b"):
                color = colors[bond.get("color", obj.get("color", root.get("color", "0")))]
                width = float(bond.get("LineWidth", obj.get("LineWidth", root.get("LineWidth", 0.6))))
                strokes.append((width, color))
    return {"caption_runs": sorted(captions), "bond_strokes": sorted(strokes)}


def _measure(root, objects, preset):
    from .scheme_readback import _geometry

    geometry = _geometry(root, preset, None)
    lengths = [
        dist(a, b)
        for obj in objects.values()
        if obj.tag == "fragment"
        for a, b in (figure_lint._ink(obj) or ([], []))[0]
    ]
    if lengths:
        if not all(isfinite(length) for length in lengths):
            raise ValueError("nonfinite_bond_geometry")
        geometry["bond_lengths_pt"].update(min=round(min(lengths), 3), max=round(max(lengths), 3))
    issues = figure_lint.lint_cdxml(ET.tostring(root, encoding="unicode"))
    geometry["collisions"] = dict(
        Counter(i["kind"] for i in issues if i["kind"] in ("overlap", "label_clash"))
    )
    return geometry


def _snapshot(path, preset):
    root = ET.parse(path).getroot()
    pages = list(root.iter("page"))
    steps = list(root.iter("step"))
    if root.tag != "CDXML" or len(pages) != 1 or len(steps) != 1:
        raise ValueError("expected_one_page_and_one_reaction_step")
    step = steps[0]
    page = pages[0]
    objects = {obj.get("id"): obj for obj in figure_lint._page_objects(page) if obj.get("id")}
    ids = [obj.get("id") for obj in page.iter() if obj.get("id")]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate_drawing_ids")
    arrow = resolved_arrow(objects, step)
    if arrow is None or len([obj for obj in objects.values() if obj.tag == "arrow"]) != 1:
        raise ValueError("expected_one_linked_arrow")
    tail, head = _point(arrow.get("Tail3D")), _point(arrow.get("Head3D"))
    length = dist(head, tail)
    if not length:
        raise ValueError("invalid_arrow_geometry")
    ux, uy = (head[0] - tail[0]) / length, (head[1] - tail[1]) / length

    bond = float(root.get("BondLength", "14.4"))
    if not isfinite(bond) or bond <= 0:
        raise ValueError("invalid_bond_length")
    keys = defaultdict(list)
    for ident, mol in read_fragments(Path(path)):
        key = stereo_smiles(mol) if has_generic_atoms(mol) else semantic_key(mol)
        keys[ident].append(key)
    roles, text_roles, role_ids, placements = {}, {}, {}, []
    for kind, attr in SIDES.items():
        refs = step.get(attr, "").split()
        if len(set(refs)) != len(refs) or (kind in ("reactants", "products") and not refs):
            raise ValueError("invalid_step_participants")
        role_ids[kind] = refs
        chemistry, text = [], []
        for ident in refs:
            obj = objects.get(ident)
            if obj is None:
                raise ValueError("dangling_step_reference")
            if ident in keys:
                chemistry.extend(keys[ident])
                box = fragment_bbox(obj)
                if box is None:
                    raise ValueError("missing_fragment_geometry")
                point = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            elif obj.tag == "t" and kind in ("above", "below"):
                text.append(_text(obj))
                point = _text_position(obj)
            else:
                raise ValueError("invalid_step_object")
            if point is None:
                raise ValueError("missing_caption_geometry")
            dx, dy = point[0] - tail[0], point[1] - tail[1]
            along = dx * ux + dy * uy
            if (
                kind == "reactants"
                and along >= length / 2
                or kind == "products"
                and along <= length / 2
                or kind in ("above", "below")
                and not condition_near_arrow(obj, arrow, kind, bond)
            ):
                placements.append(kind)
        roles[kind] = sorted(chemistry)
        text_roles[kind] = " ".join(text)
    if set(role_ids["reactants"]) & set(role_ids["products"]):
        raise ValueError("same_object_on_both_sides")
    linked = {ident for refs in role_ids.values() for ident in refs}
    loose = [
        obj for ident, obj in objects.items() if obj.tag == "t" and ident not in linked and _text(obj) != "+"
    ]
    yields, caption_targets = [], []
    for obj in loose:
        text = _text(obj)
        targets = _yield_targets(objects, obj, bond)
        if len(targets) == 1:
            caption_targets.append((text, tuple(sorted(keys[targets[0]]))))
        if "%" in text:
            binding = product_yield_binding(objects, step, {text}, bond)
            target = binding.get("product_fragment_id")
            yields.append(
                {
                    "text": text,
                    "method": binding.get("method", "unverified"),
                    "product": sorted(keys[target]) if target else None,
                }
            )
    geometry = _measure(root, objects, preset)
    plus_count = sum(
        (obj.tag == "t" and _text(obj) == "+") or (obj.tag == "graphic" and obj.get("SymbolType") == "Plus")
        for obj in objects.values()
    )
    return {
        "atom_labels": _atom_labels(objects, keys),
        "pluses": plus_count,
        "caption_targets": sorted(caption_targets),
        "ink_styles": _ink_styles(root, objects),
        "roles": roles,
        "conditions": text_roles,
        "fragments": sorted(k for group in keys.values() for k in group),
        "free_captions": sorted(_text(o) for o in loose),
        "literal_captions": sorted(
            _text(obj) for obj in objects.values() if obj.tag == "t" and _text(obj) != "+"
            and obj.get("InterpretChemically", root.get("InterpretChemically", "yes")) == "no"
        ),
        "product_yields": sorted(yields, key=lambda r: r["text"]),
        "arrow": {
            "head": arrow.get("ArrowheadHead", "Full"),
            "tail": arrow.get("ArrowheadTail", "None"),
            "type": arrow.get("ArrowheadType", "Solid"),
            "direction": [ux, uy],
        },
        "geometry": geometry,
        "style": _style(root),
        "misplaced_roles": placements,
    }


def validate_reaction_cleanup(source, candidate, *, preset="acs1996"):
    """Compare two saved files without modifying either. A rejected candidate is unsuitable to publish."""
    checks, reasons = {}, []
    for name, path in (("before", source), ("after", candidate)):
        try:
            checks[name] = _snapshot(path, preset)
        except (OSError, ET.ParseError, ValueError, RuntimeError, KeyError, TypeError, OverflowError) as exc:
            reasons.append(f"{name}: {exc}")
    if not reasons:
        a, b = checks["before"], checks["after"]
        for key in (
            "fragments",
            "roles",
            "conditions",
            "free_captions",
            "product_yields",
            "pluses",
            "ink_styles",
            "atom_labels",
        ):
            if a[key] != b[key]:
                reasons.append(key + "_changed")
        if Counter(a["caption_targets"]) - Counter(b["caption_targets"]):
            reasons.append("caption_attachment_changed")
        if Counter(a["literal_captions"]) - Counter(b["literal_captions"]):
            reasons.append("literal_caption_protection_lost")
        if b["misplaced_roles"]:
            reasons.append("roles_or_conditions_on_wrong_side_of_arrow")
        if any(r["method"] == "unverified" for r in b["product_yields"]):
            reasons.append("ambiguous_product_yield")
        if any(a["arrow"][k] != b["arrow"][k] for k in ("head", "tail", "type")):
            reasons.append("arrow_type_changed")
        if sum(x * y for x, y in zip(a["arrow"]["direction"], b["arrow"]["direction"])) <= 0:
            reasons.append("arrow_reversed")
        if any(b["style"].get(k) != v for k, v in a["style"].items()):
            reasons.append("document_style_changed")
        old_lengths = a["geometry"]["bond_lengths_pt"]
        new_lengths = b["geometry"]["bond_lengths_pt"]
        measured = new_lengths["median"]
        target = a["style"].get("BondLength")
        if target and old_lengths["count"] and new_lengths["count"]:
            if (
                new_lengths["max"] > max(1.6 * target, 1.12 * old_lengths["max"])
                or new_lengths["min"] < min(0.55 * target, 0.88 * old_lengths["min"])
                or new_lengths["min"] == 0
            ):
                reasons.append("distorted_bond_geometry")
        if Counter(b["geometry"]["collisions"]) - Counter(a["geometry"]["collisions"]):
            reasons.append("additional_ink_collisions")
        if measured is not None and target and abs(measured - target) > max(0.3, 0.12 * target):
            reasons.append("drawn_bond_length_outside_tolerance")
    return {"ok": not reasons, "reasons": reasons, "checks": checks}
