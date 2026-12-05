"""After native layout only the positions and layout-generated objects may change."""

from xml.etree import ElementTree as ET

import pytest

from cdxml_toolkit.cdxml_builder import build_reaction_cdxml, mol_to_atom_bond_dicts
from cdxml_toolkit.mcp_runtime.reaction_cleanup_validation import validate_reaction_cleanup


def _mol(smiles, x):
    atoms, bonds = mol_to_atom_bond_dicts(smiles)
    center = sum(a["x"] for a in atoms) / len(atoms)
    for atom in atoms:
        atom["x"] += x - center
    return {"atoms": atoms, "bonds": bonds}


def _document():
    return ET.fromstring(
        build_reaction_cdxml(
            [_mol("F[C@H](Cl)Br", 100), _mol("[13CH3][NH3+]", 160)],
            [_mol("F/C=C/Cl", 320)],
            conditions={"above": ["cat. A"], "below": ["room temperature"]},
            arrow_tail_x=195,
            arrow_head_x=265,
            arrow_y=300,
        )
    )


def _save(path, root):
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return path


def _check(tmp_path, change):
    root = _document()
    source = _save(tmp_path / "source.cdxml", root)
    change(root)
    return validate_reaction_cleanup(source, _save(tmp_path / "candidate.cdxml", root))


def test_candidate_cannot_reenable_chemical_interpretation_of_a_literal_condition(tmp_path):
    root = _document()
    root.set("InterpretChemically", "yes")
    step = root.find(".//step")
    condition = root.find(f".//t[@id='{step.get('ReactionStepObjectsAboveArrow')}']")
    condition.set("InterpretChemically", "no")
    before = _save(tmp_path / "before.cdxml", root)
    del condition.attrib["InterpretChemically"]
    result = validate_reaction_cleanup(before, _save(tmp_path / "after.cdxml", root))
    assert "literal_caption_protection_lost" in result["reasons"]


def test_identical_chemistry_and_legacy_arrow_are_verified(tmp_path):
    def change(root):
        arrow = root.find(".//arrow")
        page = root.find("page")
        ET.SubElement(
            page, "graphic", id="801", GraphicType="Line", ArrowType="FullHead", SupersededBy=arrow.get("id")
        )
        root.find(".//step").set("ReactionStepArrows", "801")

    report = _check(tmp_path, change)
    assert report["ok"], report
    assert report["checks"]["after"]["geometry"]["bond_lengths_pt"]["count"] > 0


@pytest.mark.parametrize(
    "mutation",
    [
        "roles",
        "wedge",
        "isotope",
        "charge",
        "double_bond",
        "conditions",
        "caption",
        "arrow",
        "style",
        "bond_scale",
    ],
)
def test_rejects_nonlayout_changes(tmp_path, mutation):
    def change(root):
        step, arrow = root.find(".//step"), root.find(".//arrow")
        if mutation == "roles":
            left, right = step.get("ReactionStepReactants"), step.get("ReactionStepProducts")
            step.set("ReactionStepReactants", right)
            step.set("ReactionStepProducts", left)
        elif mutation == "wedge":
            bond = next(b for b in root.iter("b") if b.get("Display", "").endswith("Begin"))
            bond.set("Display", "WedgedHashBegin" if bond.get("Display") == "WedgeBegin" else "WedgeBegin")
        elif mutation in ("isotope", "charge"):
            key = "Isotope" if mutation == "isotope" else "Charge"
            del next(n for n in root.iter("n") if key in n.attrib).attrib[key]
        elif mutation == "double_bond":
            product = root.find(".//fragment[@id='" + step.get("ReactionStepProducts") + "']")
            nodes = product.findall("n")
            target, pivot = nodes[-1], nodes[-2]
            x, y = map(float, target.get("p").split())
            px, py = map(float, pivot.get("p").split())
            target.set("p", f"{2 * px - x} {2 * py - y}")
        elif mutation == "conditions":
            above, below = (
                step.get("ReactionStepObjectsAboveArrow"),
                step.get("ReactionStepObjectsBelowArrow"),
            )
            step.set("ReactionStepObjectsAboveArrow", below)
            step.set("ReactionStepObjectsBelowArrow", above)
        elif mutation == "caption":
            next(t for t in root.findall("./page/t") if "cat." in "".join(t.itertext())).find(
                "s"
            ).text = "cat. B"
        elif mutation == "arrow":
            head, tail = arrow.get("Head3D"), arrow.get("Tail3D")
            arrow.set("Head3D", tail)
            arrow.set("Tail3D", head)
        elif mutation == "style":
            root.set("LineWidth", "1.8")
        elif mutation == "bond_scale":
            for frag in root.findall("./page/fragment"):
                for atom in frag.findall("n"):
                    x, y = map(float, atom.get("p").split())
                    atom.set("p", f"{x * 4} {y * 4}")

    result = _check(tmp_path, change)
    assert not result["ok"] and result["reasons"], (mutation, result)


def test_product_yield_needs_unambiguous_geometry_separate_from_conditions(tmp_path):
    from cdxml_toolkit.mcp_runtime import scheme_readback
    from cdxml_toolkit.render.schema import ArrowContent, StepDescriptor
    from cdxml_toolkit.chemistry_semantics import read_fragments, semantic_key

    root = _document()
    step = root.find(".//step")
    pid = step.get("ReactionStepProducts")
    product = root.find(".//fragment[@id='" + pid + "']")
    coords = [list(map(float, n.get("p").split())) for n in product.findall("n")]
    x = (min(p[0] for p in coords) + max(p[0] for p in coords)) / 2
    caption = ET.SubElement(
        root.find("page"), "t", id="901", p=f"{x} {max(p[1] for p in coords) + 14}", Justification="Center"
    )
    ET.SubElement(caption, "s").text = "80%"
    path = tmp_path / "yield.cdxml"

    def yield_status():
        _save(path, root)
        fragment_keys = {k: [semantic_key(m)] for k, m in read_fragments(path)}
        reactants = step.get("ReactionStepReactants").split()
        product_id = step.get("ReactionStepProducts")
        desc = StepDescriptor(
            reactants,
            [product_id],
            ArrowContent(text=["cat. A"]),
            ArrowContent(text=["room temperature"]),
            yield_="80%",
        )
        result = scheme_readback.inspect_scheme(
            path, [desc], {"steps": [{"yield": "80%"}]}, fragment_keys, fragment_keys, False, "acs1996", None
        )
        step_row = result["steps"][0]
        return {**step_row["yield"], **step_row.get("yield_evidence", {})}

    bound = yield_status()
    assert bound["status"] == "verified" and bound["method"] == "unique_text_below_product"
    assert bound["product_fragment_id"] == pid
    duplicate = ET.SubElement(root.find("page"), "t", id="902", p=caption.get("p"))
    ET.SubElement(duplicate, "s").text = "80%"
    assert yield_status()["status"] == "unverified"
    root.find("page").remove(duplicate)
    caption.set("p", "100 330")
    assert yield_status()["status"] == "unverified"


@pytest.mark.parametrize("change", ["caption_size", "caption_bold", "single_bond_geometry", "or_to_and"])
def test_effective_object_style_and_local_geometry_are_checked(tmp_path, change):
    root = _document()
    chiral = next(b for b in root.iter("b") if b.get("Display", "").endswith("Begin"))
    center = root.find(".//n[@id='" + chiral.get("B") + "']")
    if change == "or_to_and":
        center.set("EnhancedStereoType", "Or")
        center.set("EnhancedStereoGroupNum", "1")
    source = _save(tmp_path / "source.cdxml", root)
    if change == "single_bond_geometry":
        start = root.find(".//n[@id='" + chiral.get("B") + "']")
        end = root.find(".//n[@id='" + chiral.get("E") + "']")
        sx, sy = map(float, start.get("p").split())
        x, y = map(float, end.get("p").split())
        end.set("p", f"{sx + 7 * (x - sx)} {sy + 7 * (y - sy)}")
    elif change == "or_to_and":
        center.set("EnhancedStereoType", "And")
    else:
        span = next(t for t in root.findall("./page/t") if "cat." in "".join(t.itertext())).find("s")
        span.set("size" if change == "caption_size" else "face", "4" if change == "caption_size" else "1")
    result = validate_reaction_cleanup(source, _save(tmp_path / "candidate.cdxml", root))
    assert not result["ok"], change


def _read_step(root, path, above=(), below=(), supplied_yield=None, product_order=None):
    from cdxml_toolkit.chemistry_semantics import read_fragments, semantic_key
    from cdxml_toolkit.mcp_runtime.scheme_readback import inspect_scheme
    from cdxml_toolkit.render.schema import ArrowContent, StepDescriptor

    _save(path, root)
    keys = {k: [semantic_key(m)] for k, m in read_fragments(path)}
    step = root.find(".//step")
    desc = StepDescriptor(
        step.get("ReactionStepReactants").split(),
        product_order or step.get("ReactionStepProducts").split(),
        ArrowContent(text=list(above)),
        ArrowContent(text=list(below)),
        yield_=supplied_yield,
    )
    return inspect_scheme(
        path, [desc], {"steps": [{"yield": supplied_yield}]}, keys, keys, False, "acs1996", None
    )["steps"][0]


@pytest.mark.parametrize("dx,dy", [(95, 0), (0, -95)])
def test_condition_must_be_near_its_own_arrow(tmp_path, dx, dy):
    root = _document()
    step = root.find(".//step")
    root.find(".//t[@id='" + step.get("ReactionStepObjectsBelowArrow") + "']/s").text = "rt"
    source = _save(tmp_path / "original.cdxml", root)
    assert _read_step(root, source, ["cat. A"], ["rt"])["conditions_status"] == "verified"
    obj = root.find(".//t[@id='" + step.get("ReactionStepObjectsAboveArrow") + "']")
    for attr in ("p", "BoundingBox"):
        if attr in obj.attrib:
            values = list(map(float, obj.get(attr).split()))
            obj.set(attr, " ".join(str(v + (dx if i % 2 == 0 else dy)) for i, v in enumerate(values)))
    candidate = tmp_path / "moved.cdxml"
    row = _read_step(root, candidate, ["cat. A"], ["rt"])
    assert row["conditions_status"] == "mismatch"
    assert not validate_reaction_cleanup(source, candidate)["ok"]


@pytest.mark.parametrize(
    "original,display,expected",
    [
        ("OH", "S", False),
        ("OH", "HO", True),
        ("OMe", "MeO", True),
        ("OMe", "OEt", False),
        ("Custom", "motsuC", False),
    ],
)
def test_visible_labels_allow_only_known_equivalent_spellings(tmp_path, original, display, expected):
    mol = _mol("CO", 105)
    if original != "OH":
        mol["atoms"][-1].update(is_abbreviation=True, abbrev_label=original, abbrev_smiles="OC")
        mol["atoms"][0]["_source_cxsmiles"] = "COC"
    root = ET.fromstring(
        build_reaction_cdxml([mol], [_mol("CC", 320)], arrow_tail_x=195, arrow_head_x=265, arrow_y=300)
    )
    source = _save(tmp_path / "source.cdxml", root)
    obj = next(s for s in root.findall("./page/fragment/n/t/s") if s.text == original)
    obj.text = display
    result = validate_reaction_cleanup(source, _save(tmp_path / "after.cdxml", root))
    assert result["ok"] == expected, result["reasons"]


def test_yield_below_second_product_does_not_verify_the_first_product(tmp_path):
    from cdxml_toolkit.cdxml_utils import fragment_bbox

    root = ET.fromstring(
        build_reaction_cdxml(
            [_mol("CCO", 90)],
            [_mol("CC=O", 320), _mol("CC", 400)],
            arrow_tail_x=195,
            arrow_head_x=265,
            arrow_y=300,
        )
    )
    step = root.find(".//step")
    products = step.get("ReactionStepProducts").split()
    step.set("ReactionStepProducts", " ".join(reversed(products)))
    caption = ET.SubElement(root.find("page"), "t", id="901")
    ET.SubElement(caption, "s").text = "80%"
    for ident, expected in zip(products, ["verified", "unverified"]):
        left, _, right, bottom = fragment_bbox(root.find(".//fragment[@id='" + ident + "']"))
        caption.set("p", f"{(left + right) / 2} {bottom + 14}")
        row = _read_step(root, tmp_path / "two.cdxml", supplied_yield="80%", product_order=products)
        assert row["yield"]["status"] == expected


def test_equivalent_or_missing_plus_symbol(tmp_path):
    root = _document()
    page = root.find("page")
    plus = ET.SubElement(page, "t", id="950", p="129 302")
    ET.SubElement(plus, "s").text = "+"
    source = _save(tmp_path / "source.cdxml", root)
    page.remove(plus)
    symbol = ET.SubElement(page, "graphic", id=plus.get("id"), GraphicType="Symbol", SymbolType="Plus")
    assert validate_reaction_cleanup(source, _save(tmp_path / "symbol.cdxml", root))["ok"]
    page.remove(symbol)
    assert (
        "pluses_changed"
        in validate_reaction_cleanup(source, _save(tmp_path / "missing.cdxml", root))["reasons"]
    )


def test_cleanup_geometry_reports_the_requested_preset(tmp_path):
    from cdxml_toolkit.chemdraw.style_presets import STYLE_PRESETS

    root = _document()
    root.attrib.update(STYLE_PRESETS["wiley"]["attributes"])
    path = _save(tmp_path / "wiley.cdxml", root)
    result = validate_reaction_cleanup(path, path, preset="wiley")
    for side in ("before", "after"):
        preset = result["checks"][side]["geometry"]["preset_comparison"]
        assert preset["preset"] == "wiley" and preset["status"] == "matched"


@pytest.mark.parametrize(
    "font, face, accepted",
    [
        ("Arial Italic", 2, True),
        ("Arial Italic", 0, True),
        ("Arial", 0, False),
        ("Arial Bold", 0, False),
        ("Arial Bold Italic", 0, False),
        ("Arial Italic", 6, False),
        ("Arial Narrow Italic", 2, False),
        ("Times New Roman Italic", 2, False),
    ],
)
def test_saved_caption_font_face_keeps_family_weight_and_slant(tmp_path, font, face, accepted):
    root = _document()
    run = next(t for t in root.findall("./page/t") if "cat." in "".join(t.itertext())).find("s")
    run.set("face", "2")
    source = _save(tmp_path / "source.cdxml", root)
    ET.SubElement(root.find("fonttable"), "font", id="180", name=font)
    run.set("font", "180")
    run.set("face", str(face))
    result = validate_reaction_cleanup(source, _save(tmp_path / "after.cdxml", root))
    assert result["ok"] == accepted, result["reasons"]
