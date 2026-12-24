"""One call from a drawing brief to a checked reaction scheme.

The caller (an agent) turns a request into a brief: the species, the steps and
the conditions the user gave. This module does everything else without a
language model: grounds each structure, checks atom balance, lays the scheme
out, measures the result, re-lays it out once if a check fails, reads the file
back and says what was and was not verified. Nothing is invented: a condition
the brief does not contain is not drawn, and an unresolved name stops the run.
"""
from __future__ import annotations

import itertools
import math
import re

import copy
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

from rdkit import Chem

from .. import drawing_objects
from ..cdxml_utils import drawn_fragment_bbox
from ..chemdraw import mac_automation
from ..chemistry_semantics import (
    has_metal_stereo, is_metal, mol_from_smiles, open_geometry_notes, read_fragments, semantic_key,
    smiles_error,
)
from ..postconditions import check_connected_metal
from ..render import renderer
from ..render import coordination_layout, metal_stereo
from ..render.ligand_labels import (
    ALKYL_LABELS, ALWAYS_LABELS, LIGAND_LABELS, crowding_groups, has_bulky_donor, ligand_groups,
)
from ..render.route_graph import classify_route, drawn_steps, separate_routes
from ..render.schema import (
    ACS_LAYOUT_RULES, DEFAULT_WRAP, VALID_WRAPS, ArrowContent, LayoutRules, SchemeDescriptor,
    StepDescriptor, StructureRef,
)
from ..resolve import stereo_check
from ..resolve.network_policy import network_allowed
from . import figure_lint, metal_templates, official_overrides
from ..runtime_support import artifact_safety
from .report_tools import check_reaction_balance
from ..chemdraw.style_presets import (
    DEFAULT_STYLE_PRESET, STYLE_PRESETS, apply_style_preset, style_preset, style_preset_bond_length,
    style_preset_slug,
)
from ..publication.house_styles import HouseStyle, group_matches, resolve_style
from . import figure_brief, figure_house, scheme_readback

DEFAULT_MAX_WIDTH = 504.0  # a double-column ACS page, 7 in
RELAYOUT_GAP_SCALE = 1.4
RELAYOUT_WIDTH_FACTOR = 0.75
RELAYOUT_MIN_LINE_CHARS = 16
RELAYOUT_ROUNDS = 3  # a drawing that is still too wide is narrowed again
ARROWS = ("solid", "dashed", "failed", "reversible", "resonance", "retrosynthetic")
BRIEF_KEYS = {"kind", "species", "steps", "max_width", "title", "panel_label", "style", "layout",
              "cleanup_reaction", "wrap", "steps_per_row"}
# What one drawn structure may say; a key outside the set is a typo, and it is reported, not ignored.
SPECIES_KEYS = {
    "id", "smiles", "name", "label", "caption", "orientation", "geometry", "template",
    "ring_fills", "atom_halos", "ts_bracket", "repeat_unit", "box", *figure_house.SPECIES_STYLE_KEYS,
}
STEP_KEYS = {"substrates", "products", "above", "below", "yield", "arrow", "ts_bracket"}
DECORATION_KEYS = {
    "ring_fills": {"ring_index", "atoms", "color", "style", "inset"},
    "atom_halos": {"atom", "atoms", "color", "radius"},
}
TS_BRACKET_KEYS = set(drawing_objects.TS_BRACKET_FIELDS)
# A brief may state the layout; the steps decide it, so these are the names a route can have.
LAYOUTS = ("linear", "sequential", "convergent", "divergent", "branched", "catalytic-cycle", "cycle")

JACS_PALETTE = {
    "pastel_blue": "#D6EAF8",
    "pastel_red": "#FADBD8",
    "pastel_green": "#D5F5E3",
    "pastel_yellow": "#FCF3CF",
    "pastel_purple": "#E8DAEF",
    "pastel_orange": "#FDEBD0",
    "pastel_teal": "#D1F2EB",
    "jacs_blue": "#005AB5",
    "jacs_red": "#DC3220",
    "jacs_green": "#008060",
    "jacs_purple": "#6A3D9A",
}


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _numbered_r_groups(smiles: str) -> str:
    """``[*:1]`` as ``[1*]`` (drawn R1), unless real atoms carry maps too and the numbers map a reaction."""
    numbered = re.sub(r"\[\*:(\d+)\]", r"[\1*]", smiles)
    return smiles if re.search(r":\d+\]", numbered) else numbered


def _read_brief(brief: Any) -> tuple[dict | None, list[str]]:
    if isinstance(brief, str):
        try:
            brief = json.loads(brief)
        except ValueError as exc:
            return None, [f"The brief is not valid JSON: {exc}"]
    if not isinstance(brief, dict):
        return None, ["The brief must be an object with species and steps."]
    brief = copy.deepcopy(brief)
    for entry in brief.get("species") if isinstance(brief.get("species"), list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("smiles"), str):
            entry["smiles"] = _numbered_r_groups(entry["smiles"])
    return brief, []


def drawn_species_errors(entry: dict, ident: str) -> list[str]:
    """What a species drawn as a structure is checked for besides its id and source."""
    errors = []
    if entry.get("orientation") not in (None, *renderer.ORIENTATIONS):
        errors.append(f"Species {ident}: orientation must be one of {list(renderer.ORIENTATIONS)}.")
    if entry.get("geometry") is not None:
        try:
            metal_stereo.Request.of(entry["geometry"])
        except ValueError as exc:
            errors.append(f"Species {ident}: {exc}.")
    return errors + figure_house.species_style_errors(entry)


def _validate(brief: dict) -> list[str]:
    errors = figure_brief.header_errors(brief, BRIEF_KEYS, "scheme")
    kind = brief.get("kind", "scheme")
    if kind != "scheme":
        errors.append(f"kind {kind!r} is not supported; choose 'scheme', 'molecule', 'scope' or 'mechanism'.")
    if not isinstance(brief.get("cleanup_reaction", True), bool):
        errors.append("cleanup_reaction must be true or false.")
    errors += figure_brief.max_width_errors(brief)
    errors += figure_house.panel_errors(brief)

    species = brief.get("species")
    if not isinstance(species, list) or not species:
        errors.append("species: list every structure that is drawn, each with an id and a smiles or a name.")
    species_errors, ids = figure_brief.species_errors(species, SPECIES_KEYS, drawn_species_errors)
    errors += species_errors

    steps = brief.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append("steps: give at least one step with substrates and products.")
        steps = []
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            errors.append(f"Step {number} must be an object.")
            continue
        errors += figure_brief.unknown_keys_error(f"Step {number}", step, STEP_KEYS)
        for ident in _step_brackets(step):
            if ident is True:
                errors.append(f"Step {number}: ts_bracket must name the transition-state species id "
                              '(ts_bracket: "<species id>"), not true; or set ts_bracket on that species.')
            elif ident not in ids:
                errors.append(f"Step {number}: ts_bracket names {ident!r}, which is not in species.")
        for side in ("substrates", "products"):
            members = _as_list(step.get(side))
            if not members:
                errors.append(f"Step {number} needs {side}.")
            for member in members:
                if member not in ids:
                    errors.append(f"Step {number} names {member!r} in {side}, which is not in species.")
        if step.get("arrow", "solid") not in ARROWS:
            errors.append(f"Step {number}: arrow must be one of {list(ARROWS)}.")
        for side in ("above", "below"):
            for line in _as_list(step.get(side)):
                if isinstance(line, dict) and "structure" in line:
                    errors += figure_brief.unknown_keys_error(f"Step {number} {side}", line, {"structure"})
                    if line["structure"] not in ids:
                        errors.append(f"Step {number} {side}: structure names {line['structure']!r}, "
                                      "which is not in species.")
                else:
                    errors += figure_house.condition_line_errors(line, f"Step {number} {side}")
    if brief.get("wrap", DEFAULT_WRAP) not in VALID_WRAPS:
        errors.append(f"wrap must be one of {sorted(VALID_WRAPS)}.")
    per_row = brief.get("steps_per_row")
    if per_row is not None and (isinstance(per_row, bool) or not isinstance(per_row, int) or per_row < 1):
        errors.append("steps_per_row must be a whole number of at least 1.")
    if brief.get("layout") not in (None, *LAYOUTS):
        errors.append(f"layout {brief['layout']!r} is not known; leave it out, or use one of {list(LAYOUTS)}.")
    if steps and not errors:
        try:
            descriptors = _step_descriptors(brief)
            if _route_layout(descriptors, brief.get("layout"))[0] == "catalytic-cycle" and any(
                    content and content.structures for d in descriptors for content in (d.above_arrow, d.below_arrow)):
                errors.append("A catalytic cycle writes above and below as text; list a species that enters or leaves "
                              "as a substrate or product of its step to draw its structure.")
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def offline_match(name: str) -> dict | None:
    """What a chemical name resolves to offline with normal confidence, else None."""
    from ..naming.mol_builder import resolve_compound

    try:
        found = resolve_compound(str(name), use_network=False, names=False)
    except Exception:
        return None
    if found.get("ok") and found.get("smiles") and found.get("confidence", "normal") == "normal":
        return found
    return None


def offline_structure(name: str) -> str | None:
    """The SMILES of :func:`offline_match`, so free text gives None rather than a guess."""
    found = offline_match(name)
    return str(found["smiles"]) if found else None


def _same_structure(a: str, b: str) -> bool | None:
    mol_a, mol_b = mol_from_smiles(a), mol_from_smiles(b)
    if mol_a is None or mol_b is None:
        return None
    return semantic_key(mol_a) == semantic_key(mol_b)


def _agreement(name: str, match: dict, smiles: str) -> str:
    """How a SMILES compares with what its name resolves to: same, open, stereo or different.

    ``open`` means that the name lookup does not settle the stereochemistry, ``stereo`` that a lookup
    nobody confirmed gives another stereoisomer.
    """
    if _same_structure(match["smiles"], smiles) is not False:
        return "same"
    verdict = stereo_check.compare(match["smiles"], smiles)
    if verdict in ("same", "tautomer", "ring_chain"):
        return "same"
    status = (match.get("stereo_check") or {}).get("status", stereo_check.CONFIRMED)
    if verdict == "structure" or status in (stereo_check.CONFIRMED, stereo_check.COMPLETED):
        return "different"
    if verdict == "stereo":
        return "stereo"
    # The SMILES adds what the lookup left open; for the name of one stereoisomer that is still a claim.
    return "open" if verdict == "ours_complete" or stereo_check.names_one_stereoisomer(name) else "same"


def _check_user_smiles(name: str, smiles: str) -> tuple[str | None, dict | None]:
    """(error, finding) of a SMILES given together with a name.

    The name is resolved offline; only when that does not settle its stereochemistry, and the network
    may be used, is the name looked up online. The SMILES itself is never sent.
    """
    from ..naming.mol_builder import resolve_compound

    def contradiction(structure: str) -> str:
        return (f"the name {name!r} is {structure}, but the SMILES given is {smiles}. "
                "Correct the name or the SMILES so they describe the same structure.")

    rule = stereo_check.follows_name(name, smiles)
    match = offline_match(name)
    agreement = _agreement(name, match, smiles) if match else "same"
    if rule is False:
        return contradiction(match["smiles"] if match and agreement != "same" else "of the opposite configuration"), None
    if agreement in ("open", "stereo") and network_allowed():
        online = resolve_compound(name, use_network=True, names=False)
        if online.get("ok") and online.get("confidence") == "normal":
            match, agreement = online, _agreement(name, online, smiles)
            if agreement == "same" and (online.get("stereo_check") or {}).get("status") == stereo_check.CONFLICT:
                return None, {"status": stereo_check.UNVERIFIED, "message": (
                    f"The SMILES given for {name!r} agrees with PubChem, but the name converter gives another structure. "
                    "Check it against the source.")}
    if agreement == "different":
        return contradiction(match["smiles"]), None
    if agreement == "stereo":
        return None, {"status": stereo_check.CONFLICT, "message": (
            f"The SMILES given for {name!r} is drawn, but the name lookup gives another stereoisomer, {match['smiles']}, "
            "which it could not confirm. Check the SMILES against the source.")}
    if agreement == "open" and not rule:
        return None, {"status": stereo_check.UNVERIFIED, "message": (
            f"The stereochemistry of the SMILES given for {name!r} was not checked against the name, because the name "
            "lookup leaves it open. Check it against the source.")}
    return None, None


def _ground(species: list[dict]) -> tuple[list[dict], list[str]]:
    """Attach a checked SMILES and its provenance to every species.

    A species that gives both a name and a SMILES is cross-checked: a contradiction
    stops the run, a stereochemistry that could not be confirmed is reported. The
    display label is free text and is never resolved, but the descriptors in it
    ("(R)-BINAP") are held against the SMILES.
    """
    from ..naming.mol_builder import resolve_compound

    grounded: list[dict] = []
    errors: list[str] = []
    for entry in species:
        ident = str(entry["id"])
        record = {"id": ident, "label": entry.get("label"), "name": entry.get("name")}
        smiles = entry.get("smiles")
        geometry = entry.get("geometry")
        name_template = metal_templates.find_template(name=entry.get("name"))
        if smiles:
            source = "user"
            stated = str(entry.get("name") or "")
            if stated and not name_template:
                error, finding = _check_user_smiles(stated, str(smiles))
                if error:
                    errors.append(f"Species {ident}: {error}")
                    continue
                if finding:
                    record["resolution"] = {"stereo_check": finding}
            elif not stated and stereo_check.has_descriptors(str(entry.get("label") or "")):
                stated = str(entry["label"])
            missing = stereo_check.missing_stereo(stated, str(smiles)) if stated else None
            if missing:
                record["resolution"] = {"stereo_check": missing}
            if name_template and metal_templates.find_template(
                    smiles=metal_templates.donor_bonds(smiles)) is not name_template:
                errors.append(
                    f"Species {ident}: the name {entry['name']!r} is {name_template.smiles}, but the SMILES "
                    f"given is {smiles}. Correct the name or the SMILES so they describe the same structure."
                )
                continue
        elif name_template:
            smiles, source = name_template.smiles, "metal_template"
            geometry = geometry or name_template.geometry
        else:
            found = resolve_compound(str(entry["name"]), use_network=network_allowed(), names=False)
            if not found.get("ok") or not found.get("smiles"):
                errors.append(f"Species {ident}: {found.get('error', 'the name could not be resolved.')}")
                continue
            smiles, source = found["smiles"], str(found.get("source") or "resolved")
            record["resolution"] = {key: found[key] for key in
                                    ("source_tier", "confidence", "unspecified_stereocentres", "stereo_check",
                                     "warnings", "alternatives") if key in found}
        written = str(smiles)
        smiles = metal_templates.donor_bonds(written)
        if smiles != written:
            record["donor_bonds"] = True
        problem = smiles_error(smiles)
        if problem:
            errors.append(f"Species {ident}: {problem}")
            continue
        template = metal_templates.template_to_draw(smiles)
        if template is not None:
            # Draw the complex with its metal-ligand bonds instead of a lone metal atom.
            record["template"] = template.id
            record["hapto"] = template.hapto
            smiles = template.smiles
        try:
            geometry = _stated_geometry(entry, smiles, geometry)
            coordination_layout.settle_isomer(metal_stereo.with_hydrides(Chem.MolFromSmiles(smiles)), geometry)
        except ValueError as exc:
            errors.append(f"Species {ident}: {exc}.")
            continue
        if geometry:
            record["geometry"] = geometry
        grounded.append({**record, "smiles": smiles, "source": source, "open_geometry": open_geometry_notes(smiles)})
    return grounded, errors


def _stated_geometry(entry: dict, smiles: str, geometry: str | None) -> str | None:
    """``geometry`` together with the isomer that the name of a complex starts with (fac-, trans-, \u0394-).

    ValueError when the two contradict each other.
    """
    in_name, _ = metal_templates.isomer_in_name(entry.get("name"))
    mol = Chem.MolFromSmiles(smiles)
    if not in_name or not any(is_metal(a) for a in mol.GetAtoms()):
        return geometry
    asked = str(entry.get("geometry") or "")
    try:
        both = " ".join(metal_stereo.Request.of(f"{in_name} {asked}").text.split())
    except ValueError:
        raise ValueError(f"the name {entry['name']!r} and geometry {asked!r} state different isomers") from None
    try:
        coordination_layout.settle_isomer(metal_stereo.with_hydrides(mol), both)
    except ValueError:
        if has_metal_stereo(mol) and not asked:
            raise
        return geometry  # the word belongs to a ligand
    return both


def _isomer_remark(kind: str, text: str, asked: str | None, stated: str) -> str:
    """The rest of a warning on an isomer nobody asked for; ``kind`` and ``text`` as in ``metal_stereo.findings``."""
    if kind == "name":
        both = " It shows one hand; add rac when it stands for both." if metal_stereo.Request.of(text).screw else ""
        return (f"as the {metal_stereo.shown_name(text)} isomer, which {stated}. Check it against the source and give "
                f"the species a geometry (this one is {' '.join(dict.fromkeys(f'{asked or str()} {text}'.split()))!r}).{both}")
    if kind == "trans":
        return (f"with {text}. Its SMILES allows other isomers. Check it against the source; the stereo tag of the "
                "metal in the SMILES (@OH1 to @OH30, @SP1 to @SP3) states one.")
    if kind == "mirror":
        return ("as one of two mirror images, without a word which. The stereo tag of the metal in the SMILES (@OH1 to "
                "@OH30) states one; add rac to the geometry when the drawing stands for both.")
    return (f"without showing which of the possible isomers of {text} it is. Give the species a geometry: "
            f"{metal_stereo.GEOMETRY_HELP}.")


def _check_isomers(report: dict, grounded: list[dict], artifacts: list[Path], drawn_species=None) -> None:
    """Compare the isomer that each metal of the saved file shows with the one asked for, and name an open one."""
    molecules = {g["id"]: Chem.MolFromSmiles(g["smiles"]) for g in grounded}
    saved = next((path for path in artifacts if Path(path).suffix.lower() == ".cdxml"), None)
    if saved is None or not any(is_metal(a) for mol in molecules.values() for a in mol.GetAtoms()):
        return
    if drawn_species is None:
        text = Path(saved).read_text(encoding="utf-8")
        drawn_species = [(ident, element) for ident, element, _ in
                         figure_house._species_fragments(ET.parse(str(saved)).getroot(), text, grounded)]
    asked = {g["id"]: g.get("geometry") for g in grounded}
    # A species that no step uses is not drawn, so it has no isomer to compare.
    wrong = {g["id"] for g in grounded if g.get("uses", True)
             and (g.get("geometry") or has_metal_stereo(molecules[g["id"]]))}
    # The chelate of a sandwich leaves no choice.
    sandwiches = {g["id"] for g in grounded if g.get("hapto")}
    remarks: list[str] = []
    for ident, element in drawn_species:
        right, open_ = metal_stereo.findings(molecules[ident], asked[ident], metal_stereo.read_drawing(element))
        if right:
            wrong.discard(ident)
        stated = "its SMILES does not state" if not asked[ident] else "neither its SMILES nor its geometry states"
        for kind, text in open_ if ident not in sandwiches else ():
            remarks.append(f"Metal complex: {ident} is drawn {_isomer_remark(kind, text, asked[ident], stated)}")
    for ident in sorted(wrong):
        report["checks_passed"] = False
        what = f"the {asked[ident]} isomer that was asked for" if asked[ident] else "the isomer that its stereo tag names"
        report["warnings"].append(f"Metal complex: {ident} is not drawn as {what}.")
    report["warnings"] += dict.fromkeys(remarks)


def finish_figure(report: dict, grounded: list[dict], artifacts: list[Path], drawn_species=None) -> dict:
    """Findings every kind of figure shares: loose metal complexes, rewritten bonds, name resolution.

    ``drawn_species`` are (species id, fragment element) pairs of a figure whose first file does not hold them all.
    """
    problems = report.get("readback", {}).get("metal_connectivity")
    if not problems:  # loose parts can be separate fragments of the file, so ask the species themselves
        problems = [result.message for result in (check_connected_metal(g["smiles"]) for g in grounded
                                                  if not g.get("hapto")) if not result.ok]
    for problem in problems:
        report["checks_passed"] = False
        report["warnings"].append(f"Metal complex: {problem}")
    _check_isomers(report, grounded, artifacts, drawn_species)
    rewritten = [str(entry["id"]) for entry in grounded if entry.get("donor_bonds")]
    if rewritten:
        report["notes"].append(f"Plain metal-ligand bonds in {', '.join(rewritten)} were read as donor bonds "
                               "(ligand atom -> metal); the species' smiles shows the result.")
    by_id = {entry["id"]: entry["resolution"] for entry in grounded if entry.get("resolution")}
    unchecked_stereo = False
    for species in report["species"]:
        resolution = by_id.get(species["id"])
        if not resolution:
            continue
        species["resolution"] = resolution
        if resolution.get("confidence") == "low":
            report["checks_passed"] = False
            report["warnings"].append(
                f"Species {species['id']} ({species['name']!r}) uses a low-confidence name match. "
                + " ".join(resolution.get("warnings") or [])
                + " Verify its identity against the source or supply the confirmed SMILES."
            )
        finding = resolution.get("stereo_check") or {}
        if finding.get("status", stereo_check.CONFIRMED) != stereo_check.CONFIRMED:
            unchecked_stereo = True
            report["warnings"].insert(0, f"Species {species['id']}: {finding['message']}")
            if finding["status"] in stereo_check.UNRESOLVED:
                report["checks_passed"] = False
    for entry in grounded:
        report["notes"] += [f"Species {entry['id']}: {note}" for note in entry.get("open_geometry") or ()]
    review = []
    if not report.get("checks_passed"):
        review.append("drawing_checks")
    if unchecked_stereo:
        review.append("stereochemistry")
    if "balanced" in report and report["balanced"] is not True:
        review.append("balance")
    if (report.get("reaction_cleanup") or {}).get("status") in {"failed", "unavailable", "rejected"}:
        review.append("reaction_cleanup")
    if (report.get("native") or {}).get("status") != "rendered":
        review.append("native_render")
    report["review_required"] = [*review, "visual_review"]
    return artifact_safety.with_artifacts(report, artifacts)


MAX_ARROW_REAGENTS = 6


def _arrow_reagents(brief: dict, step: dict, smiles: dict[str, str]) -> list[tuple[str, str]]:
    """(text, SMILES) of each reagent at the arrow that has a structure: drawn on either side, or written above.

    A reagent has a structure when its text is a species id of the brief or a name
    that resolves offline with normal confidence; other text (temperatures, times,
    "cat.") is not a reagent.
    """
    from ..perception.reaction_parser import split_condition_text

    drawn, lines = figure_house.arrow_content(brief, step, "above")
    drawn = drawn + figure_house.arrow_content(brief, step, "below")[0]
    found: list[tuple[str, str]] = [(ident, smiles[ident]) for ident in drawn]
    for line in lines:
        for token in split_condition_text(figure_house.condition_text(line)):
            structure = smiles.get(token) or offline_structure(token)
            if structure and mol_from_smiles(structure) is not None:
                found.append((token, structure))
    return found[:MAX_ARROW_REAGENTS]


def _missing_atoms(result: dict) -> tuple[int, int]:
    """Atoms of the products that come from nowhere, then atoms that leave in a by-product nobody drew."""
    return tuple(sum(int(n or 1) for n in re.findall(r"[A-Z][a-z]?(\d*)", (result.get(key) or {}).get("formula") or ""))
                 for key in ("missing_from_reactants", "missing_from_products"))


def _balance_step(substrates: list[dict], products: list[dict], reagents: list[tuple[str, str]],
                  mechanism: bool = False) -> tuple[dict, list[str]]:
    """Balance with the arrow reagents that supply every product atom and leave the fewest over.

    Boc2O counts for a carbamate although tert-butanol and CO2 are not drawn. A reagent that supplies
    only some of the missing atoms, as a solvent may by chance, does not count. A mechanism draws what
    leaves as well, so there the fewest atoms unaccounted for on either side decide.
    """
    best: tuple[tuple, int, dict, list[str]] | None = None
    for size in range(len(reagents) + 1):
        for subset in itertools.combinations(reagents, size):
            reaction = {"reactants": substrates + [{"smiles": s, "label": t} for t, s in subset],
                        "agents": [], "products": products}
            result = check_reaction_balance(reaction)["reactions"][0]
            unsupplied, left_over = _missing_atoms(result)
            if mechanism:
                unsupplied, left_over = 0, unsupplied + left_over
            score = ((0,) if result["balanced"] else (2,) if unsupplied else (1, left_over), size)
            if best is None or score < best[:2]:
                best = (*score, result, [t for t, _ in subset])
        if best is not None and best[0] == (0,):
            break
    assert best is not None
    return best[2], best[3]


def _other_isomer(brief: dict, first: dict, second: dict) -> bool:
    """Whether the brief states two different isomers of one metal complex."""
    geometry = {str(sp.get("id")): sp.get("geometry") for sp in brief["species"]}
    a, b = (coordination_layout.stated_isomer(s["smiles"], geometry.get(str(s["label"]))) for s in (first, second))
    return None not in (a, b) and a != b


def _check_balance(brief: dict, smiles: dict[str, str]) -> tuple[list[dict], list[str], list[str]]:
    """Atom balance of every step; reagents above the arrow that have structures are counted.

    This is the one balance verdict: the step reports and the report's ``balanced`` read it.
    Returns (step reports, warnings, notes). Atoms the products gain from nowhere are a
    warning; a by-product that is not drawn, and a generic structure, are notes. Each is
    one line for the whole figure, so that it does not bury the other findings.
    """
    reports: list[dict] = []
    found: dict[str, list[str]] = {"reactants": [], "products": [], "": []}
    unchecked: dict[str, list[int]] = {}
    unchanged: list[str] = []
    for number, step in enumerate(brief["steps"], 1):
        substrates = [{"smiles": smiles[i], "label": i} for i in _as_list(step["substrates"])]
        products = [{"smiles": smiles[i], "label": i} for i in _as_list(step["products"])]
        if step.get("arrow") != "resonance":
            unchanged += [f"step {number}: {a['label']} and {b['label']}" for a in substrates for b in products
                          if _same_structure(a["smiles"], b["smiles"])
                          and not _other_isomer(brief, a, b)]
        if step.get("arrow") == "retrosynthetic":  # drawn from the target to its precursors
            substrates, products = products, substrates
        try:
            result, counted = _balance_step(substrates, products, _arrow_reagents(brief, step, smiles),
                                            brief.get("kind") == "mechanism")
        except Exception as exc:  # generic atoms, unsupported isotopes, ...
            reports.append({"step": number, "balanced": None, "missing": None, "error": str(exc)})
            unchecked.setdefault(str(exc), []).append(number)
            continue
        missing = None
        for key in ("missing_from_products", "missing_from_reactants"):
            if result.get(key):
                missing = {"side": key.rsplit("_", 1)[-1], "formula": result[key]["formula"],
                           "name": result[key].get("common_name")}
        reports.append({"step": number, "balanced": bool(result["balanced"]), "missing": missing,
                        "arrow_reagents_counted": counted})
        if not result["balanced"]:
            what = f"step {number}"
            if missing:
                what += f": {missing['formula']}" + (f" ({missing['name']})" if missing["name"] else "")
            found[missing["side"] if missing else ""].append(what)
    warnings = []
    if unchanged:
        warnings.append(f"A reactant and a product are the same structure ({'; '.join(unchanged)}); check that both "
                        "are what the source shows.")
    if found["reactants"] or found[""]:
        warnings.append(
            "The products hold atoms that no drawn reactant supplies, or the sides differ ("
            + "; ".join(found["reactants"] + found[""]) + "). A reagent written only as text is normal; "
            "if that is not the explanation, check the structures against the source.")
    notes = []
    if found["products"]:
        notes.append("By-products that are not drawn (" + "; ".join(found["products"]) + "); nothing was added.")
    for reason, numbers in unchecked.items():
        notes.append(f"The balance of step {', '.join(map(str, numbers))} could not be checked: {reason}")
    return reports, warnings, notes


def balance_verdict(steps: list[dict]) -> bool | None:
    """True when every step balances, False when one does not, None when one could not be checked."""
    verdicts = [step["balanced"] for step in steps]
    if False in verdicts:
        return False
    return None if None in verdicts else True


def _scheme(brief: dict, grounded: list[dict], max_width: float | None, gap_scale: float,
            line_chars: int | None = None, house: HouseStyle | None = None,
            arrow_bonds: float | None = None, plan: Mapping | None = None, fold: bool = False) -> SchemeDescriptor:
    orientation = {str(sp.get("id")): sp.get("orientation") for sp in brief.get("species") or []
                   if isinstance(sp, dict) and sp.get("orientation")}
    labels = {str(sp.get("id")): species_ligand_labels(sp) for sp in brief.get("species") or [] if isinstance(sp, dict)}
    chains = {str(sp.get("id")): unit["ends"] for sp in brief.get("species") or []
              if isinstance(sp, dict) and (unit := _repeat_unit(sp))}
    structures = {
        g["id"]: StructureRef(id=g["id"], smiles=g["smiles"], label=(str(g["label"]) if g["label"] else None),
                              orientation=orientation.get(g["id"]), ligand_labels=labels.get(g["id"], ()),
                              hapto=g.get("hapto", ()), geometry=g.get("geometry"),
                              chain=chains.get(g["id"], ()),
                              contract=(plan or {}).get(g["id"], ((),))[0])
        for g in grounded
    }
    _reserve_text(structures, brief, house)
    steps = _step_descriptors(brief, line_chars, house)
    layout, order = _route_layout(steps, brief.get("layout"))
    if fold:
        layout = "branched"  # the one layout whose arrows may all point down
    stacked = house is not None and house.convention("substrate_layout") == "stacked_plus"
    return SchemeDescriptor(
        structures=structures, steps=[steps[i] for i in order], layout=layout,
        wrap=brief.get("wrap", DEFAULT_WRAP), steps_per_row=brief.get("steps_per_row"),
        max_row_width=max_width, gap_scale=gap_scale,
        substrate_layout="stacked_plus" if stacked else "inline", rules=_layout_rules(brief, arrow_bonds),
    )


def with_uses(brief: dict, grounded: list[dict], house: HouseStyle | None) -> list[dict]:
    """The species with their ``uses``: (step, side, rank) in the steps as the layout writes them to the file."""
    steps = _step_descriptors(brief, house=house)
    layout, order = _route_layout(steps, brief.get("layout"))
    steps = [steps[i] for i in order]
    uses: dict[str, list[tuple[int, str, int]]] = {}
    for number, (step, _) in enumerate(drawn_steps(steps, layout, brief.get("wrap", DEFAULT_WRAP))):
        at_arrow = [i for content in (step.above_arrow, step.below_arrow) if content for i in content.structures]
        sides = {"in": step.substrates, "out": step.products, "at": at_arrow}
        for side, idents in sides.items():
            for rank, ident in enumerate(idents):
                uses.setdefault(ident, []).append((number, side, rank))
    return [{**item, "uses": uses.get(item["id"], [])} for item in grounded]


def _reserve_text(structures: dict[str, StructureRef], brief: dict, house: HouseStyle | None) -> None:
    """Tell the layout which captions, frames and house-style yields are added under the structures later."""
    for sp in brief["species"]:
        ref = structures[str(sp["id"])]
        ref.framed = bool(sp.get("box"))
        if sp.get("caption") not in (None, "", []):
            ref.under_lines = tuple(figure_house.caption_lines(sp["caption"]))
    if house is None or house.convention("yield_placement", "under_arrow") == "under_arrow":
        return
    for step in brief["steps"]:
        if step.get("yield") in (None, ""):
            continue
        ref = structures[figure_house.yield_product(brief, step)]
        text = figure_house.format_yield(str(step["yield"]), house.convention("yield_format"))
        suffix = figure_house.yield_suffix(text, house)
        if suffix and ref.label:
            ref.label_tail = suffix
        else:
            ref.under_lines = (text, *ref.under_lines)


def _broken_lines(lines: list[str], line_chars: int | None) -> list[str]:
    """Break each condition line longer than ``line_chars``; the text is unchanged.

    A line breaks after a comma or semicolon or before "(", and a part that is still too long between
    two words, but not between a number and its unit.
    """
    if not line_chars:
        return lines
    out: list[str] = []
    for line in lines:
        current = ""
        parts = re.split(r"(?:(?<=[,;]) | (?=\())(?![^{]*\})", line)
        for part in [word for part in parts for word in
                     (re.split(r"(?<=[A-Za-z]) (?=[A-Za-z])(?![^{]*\})", part) if len(part) > line_chars else [part])]:
            candidate = f"{current} {part}" if current else part
            if current and len(candidate) > line_chars:
                out.append(current)
                current = part
            else:
                current = candidate
        out.append(current)
    return out


def _condition_texts(brief: dict, step: dict, side: str) -> list[str]:
    return [figure_house.condition_text(line) for line in figure_house.arrow_content(brief, step, side)[1]]


def _longest_line(brief: dict) -> int:
    return max((len(t) for step in brief["steps"] for side in ("above", "below")
                for t in _condition_texts(brief, step, side)), default=0)


def _step_descriptors(brief: dict, line_chars: int | None = None,
                      house: HouseStyle | None = None) -> list[StepDescriptor]:
    steps = []
    for number, step in enumerate(brief["steps"], 1):
        above, below = figure_house.split_conditions(
            _condition_texts(brief, step, "above"), _condition_texts(brief, step, "below"), house)
        over, under = figure_house.split_conditions(
            *(figure_house.arrow_content(brief, step, side)[0] for side in ("above", "below")), house)
        above = _broken_lines(above, line_chars)
        below = _broken_lines(below, line_chars)
        yield_text = figure_house.step_yield(step, house)
        steps.append(StepDescriptor(
            substrates=[str(i) for i in _as_list(step["substrates"])],
            products=[str(i) for i in _as_list(step["products"])],
            above_arrow=ArrowContent(structures=over, text=above) if over or above else None,
            below_arrow=ArrowContent(structures=under, text=below) if under or below else None,
            carried=figure_house.carried_product(brief, step),
            yield_=yield_text,
            arrow_style=step.get("arrow", "solid"),
            id=str(number),
        ))
    return steps


def _route_layout(steps: list[StepDescriptor], requested_layout: str | None = None) -> tuple[str, list[int]]:
    """Renderer layout name and the order to draw the steps in; ValueError if the route fits none."""
    if requested_layout in ("catalytic-cycle", "cycle"):
        from ..render.route_graph import cycle_order

        return "catalytic-cycle", cycle_order(steps)
    kind, order = classify_route(steps)
    if kind == "linear":
        return ("sequential" if len(steps) > 1 else "linear"), order
    return kind, order


def _fmt_rgb(c: int) -> str:
    if c <= 0:
        return "0"
    if c >= 255:
        return "1"
    return f"{c / 255.0:.4f}".rstrip("0").rstrip(".")


def _curve_points(ring_pts: list[tuple[float, float]], style: str = "polygon", inset: float = 0.0) -> str:
    n = len(ring_pts)
    rcx = sum(p[0] for p in ring_pts) / n
    rcy = sum(p[1] for p in ring_pts) / n
    adjusted: list[tuple[float, float]] = []
    for px, py in ring_pts:
        dx, dy = rcx - px, rcy - py
        dist = math.hypot(dx, dy)
        if inset and dist > 1e-6:
            step = min(float(inset), dist * 0.45)
            px += (dx / dist) * step
            py += (dy / dist) * step
        adjusted.append((px, py))

    if style == "spline" and n >= 3:
        ctrl: list[tuple[float, float]] = []
        for i in range(n):
            p_prev = adjusted[(i - 1) % n]
            p_curr = adjusted[i]
            p_next = adjusted[(i + 1) % n]
            tx = (p_next[0] - p_prev[0]) * 0.16
            ty = (p_next[1] - p_prev[1]) * 0.16
            ctrl.extend([(p_curr[0] - tx, p_curr[1] - ty), p_curr, (p_curr[0] + tx, p_curr[1] + ty)])
        return " ".join(f"{x:.2f} {y:.2f}" for x, y in ctrl)

    poly = [q for p in adjusted for q in (p, p, p)]
    return " ".join(f"{x:.2f} {y:.2f}" for x, y in poly)


def _species_atom_points(frag_mol: Any, src_mol: Any, top_pts: list[tuple[float, float]],
                         sp_id: str) -> list[tuple[float, float]]:
    """Drawn position of each species SMILES atom, by substructure match to the drawn fragment.

    RDKit's CDXML reader keeps node coordinates (scaled by 65536, y flipped); atoms inside
    an abbreviation snap to the visible abbreviation node.
    """
    if src_mol is None or frag_mol is None or not frag_mol.GetNumConformers():
        raise ValueError(f"species {sp_id!r}: cannot map decoration atoms onto the drawn structure")
    match = frag_mol.GetSubstructMatch(src_mol)
    if len(match) != src_mol.GetNumAtoms():
        raise ValueError(
            f"species {sp_id!r}: drawn fragment does not match its SMILES, so ring_fills/atom_halos "
            "atom indices cannot be placed"
        )
    conf = frag_mol.GetConformer()
    pts: list[tuple[float, float]] = []
    for frag_idx in match:
        pos = conf.GetAtomPosition(frag_idx)
        x, y = pos.x / 65536.0, -pos.y / 65536.0
        pts.append(min(top_pts, key=lambda q: (q[0] - x) ** 2 + (q[1] - y) ** 2))
    return pts


def _step_brackets(step: Mapping) -> list:
    """Species ids a step asks to bracket as transition states."""
    asked = step.get("ts_bracket")
    return [] if asked in (None, False) else _as_list(asked)


def _hex_color(spec: Any) -> str | None:
    """``rrggbb`` of a palette name or a hex colour, None for anything else."""
    text = str(spec).strip()
    text = JACS_PALETTE.get(text.lower(), text).lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return text if re.fullmatch(r"[0-9A-Fa-f]{6}", text) else None


def decoration_errors(brief: Mapping, grounded: list[dict]) -> list[str]:
    """Ring fills, halos and brackets that name something the drawn structure does not have."""
    errors: list[str] = []
    smiles = {g["id"]: g["smiles"] for g in grounded}
    for sp in brief.get("species") or []:
        if not isinstance(sp, Mapping) or str(sp.get("id")) not in smiles:
            continue
        mol = mol_from_smiles(smiles[str(sp["id"])])
        rings, last = mol.GetRingInfo().NumRings(), mol.GetNumAtoms() - 1
        if isinstance(sp.get("ts_bracket"), Mapping):
            errors += figure_brief.unknown_keys_error(f"Species {sp['id']} ts_bracket", sp["ts_bracket"], TS_BRACKET_KEYS)
        for key, accepted in DECORATION_KEYS.items():
            where = f"Species {sp['id']} {key}"
            for item in _as_list(sp.get(key)):
                if not isinstance(item, Mapping):
                    errors.append(f"{where}: every entry must be an object with keys from {sorted(accepted)}.")
                    continue
                errors += figure_brief.unknown_keys_error(where, item, accepted)
                if item.get("color") is not None and not str(item["color"]).isdigit() and not _hex_color(item["color"]):
                    errors.append(f"{where}: color must be a hex colour like #D6EAF8 or one of {sorted(JACS_PALETTE)}.")
                atoms = _as_list(item.get("atoms")) + _as_list(item.get("atom"))
                bad = [a for a in atoms if isinstance(a, bool) or not isinstance(a, int) or not 0 <= a <= last]
                if bad:
                    errors.append(f"{where}: atoms {bad} are not in the structure; its atoms are numbered 0 to {last} "
                                  "in SMILES order.")
                if key == "atom_halos" and not atoms:
                    errors.append(f"{where}: give atoms, a list of atom indices from 0 to {last}.")
                if key == "ring_fills" and "atoms" in item:
                    if len(atoms) < 3:
                        errors.append(f"{where}: atoms must list the three or more atoms of the filled ring.")
                elif key == "ring_fills":
                    index = item.get("ring_index", 0)
                    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < rings:
                        errors.append(f"{where}: ring_index {index!r} is not in the structure, which has "
                                      + (f"rings 0 to {rings - 1}." if rings else "no ring."))
    return errors


def _repeat_unit(species: Mapping) -> dict | None:
    """The polymer repeat unit a species asks for, by ``repeat_unit`` or a CXSMILES Sg:n group."""
    written = species.get("smiles")
    mol = mol_from_smiles(str(written)) if written else None
    if mol is None:
        if species.get("repeat_unit"):
            raise ValueError(f"species {species.get('id')!r}: repeat_unit needs the smiles its atoms are counted in")
        return None
    try:
        return drawing_objects.repeat_unit_of(mol, species.get("repeat_unit"))
    except ValueError as exc:
        raise ValueError(f"species {species.get('id')!r}: {exc}") from None


def _apply_decorations(cdxml: str, brief: dict, grounded: list[dict]) -> str:
    """Draw ring_fills, atom_halos, ts_bracket and polymer repeat units around species fragments."""
    raw_species = {str(s["id"]): s for s in brief.get("species", []) if isinstance(s, Mapping) and s.get("id")}
    step_ts_ids: set[str] = set()
    for step in brief.get("steps", []):
        if not isinstance(step, Mapping):
            continue
        for sid in _step_brackets(step):
            if sid is True:
                raise ValueError(
                    'steps[].ts_bracket must name the transition-state species id '
                    '(ts_bracket: "<species id>"), not true; or set ts_bracket on that species'
                )
            step_ts_ids.add(str(sid))

    repeat_units = {i: unit for i, sp in raw_species.items() if (unit := _repeat_unit(sp))}
    has_any = bool(step_ts_ids or repeat_units) or any(
        sp.get("ring_fills") or sp.get("atom_halos") or sp.get("ts_bracket")
        for sp in raw_species.values()
    )
    if not has_any:
        return cdxml

    smiles_by_id = {g["id"]: g["smiles"] for g in grounded}

    root = ET.fromstring(str(cdxml))
    page = root.find("page")
    if page is None:
        return cdxml

    try:
        drawn = figure_house._species_fragments(root, str(cdxml), grounded)
    except Exception:
        return cdxml

    colortable = root.find("colortable")
    base_colors = len(colortable) if colortable is not None else 8
    added_colors: list[str] = []
    color_cache: dict[tuple[int, int, int], str] = {}

    def resolve_color(c_spec: Any) -> str:
        text = str(c_spec or "pastel_blue").strip()
        if text.isdigit():
            return text
        text = _hex_color(text)
        if text is None:
            raise ValueError(f"{c_spec!r} is not a colour")
        rgb = (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
        if rgb in color_cache:
            return color_cache[rgb]
        idx = str(base_colors + 2 + len(added_colors))
        added_colors.append(
            f'<color r="{_fmt_rgb(rgb[0])}" g="{_fmt_rgb(rgb[1])}" b="{_fmt_rgb(rgb[2])}"/>'
        )
        color_cache[rgb] = idx
        return idx

    used_ids = [int(v) for el in root.iter() for v in [el.get("id")] if v and v.isdigit()]
    next_id = max(used_ids, default=0)
    bg_xml: list[str] = []
    fg_xml: list[str] = []
    chain_ends: set[str] = set()

    def new_id() -> int:
        nonlocal next_id
        next_id += 1
        return next_id

    for sp_id, frag_el, frag_mol in drawn:
        sp_cfg = raw_species.get(sp_id, {})
        src_mol = mol_from_smiles(smiles_by_id.get(sp_id, ""))

        node_ids: list[str] = []
        top_pts: list[tuple[float, float]] = []
        for n_el in frag_el.findall("n"):
            if n_el.get("NodeType") == "ExternalConnectionPoint":
                continue
            parts = (n_el.get("p") or "").split()
            if len(parts) >= 2:
                top_pts.append((float(parts[0]), float(parts[1])))
                node_ids.append(n_el.get("id", ""))

        if not top_pts:
            continue

        unit = repeat_units.get(sp_id)
        needs_atoms = bool(sp_cfg.get("ring_fills") or sp_cfg.get("atom_halos") or unit)
        node_pts: list[tuple[float, float]] = []
        if needs_atoms:
            node_pts = _species_atom_points(frag_mol, src_mol, top_pts, sp_id)

        # 1. Ring fills
        ring_fills = sp_cfg.get("ring_fills") or []
        if ring_fills and src_mol is not None:
            atom_rings = list(src_mol.GetRingInfo().AtomRings())
            for rf in ring_fills:
                r_atoms = rf["atoms"] if "atoms" in rf else atom_rings[rf.get("ring_index", 0)]
                r_pts = [node_pts[i] for i in r_atoms]
                c_idx = resolve_color(rf.get("color", "pastel_blue"))
                style = str(rf.get("style", "polygon")).lower()
                inset = float(rf.get("inset", 0.0))
                c_pts = _curve_points(r_pts, style=style, inset=inset)
                rx1, ry1 = min(p[0] for p in r_pts), min(p[1] for p in r_pts)
                rx2, ry2 = max(p[0] for p in r_pts), max(p[1] for p in r_pts)
                next_id += 1
                bg_xml.append(
                    f'<curve id="{next_id}" Closed="yes" FillType="Solid" LineType="None" '
                    f'color="{c_idx}" Z="1" BoundingBox="{rx1:.2f} {ry1:.2f} {rx2:.2f} {ry2:.2f}" '
                    f'CurvePoints="{c_pts}"/>'
                )

        # 2. Atom halos
        atom_halos = sp_cfg.get("atom_halos") or []
        for halo in atom_halos:
            h_atoms = _as_list(halo.get("atoms")) + _as_list(halo.get("atom"))
            r = float(halo.get("radius", 8.0))
            c_idx = resolve_color(halo.get("color", "pastel_yellow"))
            for a_idx in h_atoms:
                ax, ay = node_pts[a_idx]
                next_id += 1
                bg_xml.append(
                    f'<graphic id="{next_id}" GraphicType="Oval" OvalType="Circle Filled" '
                    f'color="{c_idx}" Z="1" '
                    f'BoundingBox="{ax - r:.2f} {ay - r:.2f} {ax + r:.2f} {ay + r:.2f}" '
                    f'Center3D="{ax:.2f} {ay:.2f} 0" '
                    f'MajorAxisEnd3D="{ax + r:.2f} {ay:.2f} 0" '
                    f'MinorAxisEnd3D="{ax:.2f} {ay + r:.2f} 0"/>'
                )

        # 3. Transition-state bracket and polymer repeat unit
        captions: list[dict] = []
        ts_spec = sp_cfg.get("ts_bracket") or (sp_id in step_ts_ids)
        if ts_spec:
            options = dict(ts_spec) if isinstance(ts_spec, Mapping) else {}
            color = resolve_color(options["color"]) if options.get("color") else None
            x1, y1, x2, y2 = drawn_fragment_bbox(frag_el)
            pad = drawing_objects.BRACKET_PAD
            elements, captions = drawing_objects.ts_bracket(
                (x1 - pad, y1 - pad, x2 + pad, y2 + pad), options, new_id, color=color, object_ids=node_ids)
            fg_xml.extend(ET.tostring(el, encoding="unicode") for el in elements)
            for caption in captions:
                caption["color"] = color
        if unit:
            # Atoms inside a contracted group share the node of its label.
            node_of = [node_ids[top_pts.index(p)] for p in node_pts]
            unit_ids = list(dict.fromkeys(node_of[i] for i in unit["atoms"]))
            elements, caption = drawing_objects.repeat_unit_brackets(frag_el, unit_ids, unit["label"], new_id)
            fg_xml.extend(ET.tostring(el, encoding="unicode") for el in elements)
            captions.append(caption)
            chain_ends |= {node_of[a.GetIdx()] for a in src_mol.GetAtoms()
                          if a.GetAtomicNum() == 0 and not a.GetIsotope() and node_of[a.GetIdx()] not in unit_ids}
        for caption in captions:
            x, y, align = caption["x"], caption["y"], caption["align"]
            width = 6.0 * len(caption["text"])
            left = x - width / 2.0 if align == "Center" else x
            t = ET.Element("t", {"id": str(new_id()), "p": f"{x:.2f} {y:.2f}", "InterpretChemically": "no",
                                 "BoundingBox": f"{left:.2f} {y - 7.5:.2f} {left + width:.2f} {y + 1.0:.2f}"})
            if align == "Center":
                t.attrib.update({"Justification": "Center", "CaptionJustification": "Center"})
            ET.SubElement(t, "s", {"font": "3", "size": "10", "face": "0",
                                   "color": caption.get("color") or "0"}).text = caption["text"]
            fg_xml.append(ET.tostring(t, encoding="unicode"))

    if not bg_xml and not fg_xml:
        return cdxml

    if chain_ends:
        for node in page.iter("n"):
            if node.get("id") in chain_ends:
                drawing_objects.star_chain_end(node)
        text_out = str(figure_house._wrap(root, cdxml))
    else:
        text_out = str(cdxml)
    if added_colors and "</colortable>" in text_out:
        text_out = text_out.replace("</colortable>", "\n".join(added_colors) + "\n</colortable>", 1)
    if bg_xml:
        page_match = text_out.find("<page ")
        if page_match >= 0:
            page_end = text_out.find(">", page_match)
            if page_end >= 0:
                text_out = text_out[: page_end + 1] + "\n" + "\n".join(bg_xml) + text_out[page_end + 1 :]
    if fg_xml and "</page>" in text_out:
        text_out = text_out.replace("</page>", "\n".join(fg_xml) + "\n</page>", 1)

    wrapped = renderer._ValidatedCDXML(text_out)
    wrapped.chemistry_validation = getattr(cdxml, "chemistry_validation", None)
    return wrapped


def brief_house(brief: dict) -> HouseStyle | None:
    """The brief's house style, or None when ``style`` is a measurement preset or absent."""
    if not brief.get("style"):
        return None
    kind, value = resolve_style(str(brief["style"]))
    return value if kind == "house" else None


def brief_style(brief: dict) -> tuple[str, float]:
    """The brief's preset slug (a house style's base preset) and the factor from ACS geometry to it."""
    house = brief_house(brief)
    slug = house.base_preset if house else style_preset_slug(brief.get("style") or DEFAULT_STYLE_PRESET)
    return slug, style_preset_bond_length(slug) / renderer.ACS_BOND_LENGTH


def _layout_rules(brief: dict, arrow_bonds: float | None = None) -> LayoutRules:
    """The ACS rules for the plain ACS preset; a house style sets its measured shortest arrow.

    ``arrow_bonds`` replaces the measured arrow when that does not fit the page.
    """
    house = brief_house(brief)
    if house is None and brief_style(brief)[0] == DEFAULT_STYLE_PRESET:
        return ACS_LAYOUT_RULES
    arrow_bonds = arrow_bonds or figure_house.measured_arrow_bonds(house)
    return LayoutRules(min_arrow_bonds=arrow_bonds) if arrow_bonds else LayoutRules()


def styled(cdxml: Any, slug: str) -> Any:
    """Apply a preset to a document laid out at ACS geometry; ACS documents are unchanged."""
    if slug == DEFAULT_STYLE_PRESET:
        return cdxml
    wrapped = renderer._ValidatedCDXML(apply_style_preset(str(cdxml), slug, rescale=True))
    wrapped.chemistry_validation = getattr(cdxml, "chemistry_validation", None)
    return wrapped


def style_report(slug: str, house: HouseStyle | None = None, applied: list[str] | None = None,
                 skipped: list[str] | None = None) -> dict:
    report = {"preset": slug, "bond_length": style_preset_bond_length(slug)}
    if house is not None:
        report.update({"house": house.slug, "applied": list(applied or []), "skipped": list(skipped or [])})
    elif applied:
        report["applied"] = list(applied)
    return report


def bold_arrows(cdxml: Any, slug: str) -> Any:
    """Arrows at 1.5 times the document's line width (the preset's unless a house style measured it)."""
    root = ET.fromstring(str(cdxml).split("?>", 1)[-1])
    width = 1.5 * float(root.get("LineWidth") or style_preset(slug)["attributes"]["LineWidth"])
    for arrow in root.iter("arrow"):
        arrow.set("LineWidth", f"{width:g}")
    wrapped = renderer._ValidatedCDXML('<?xml version="1.0" encoding="UTF-8" ?>\n'
                                       + ET.tostring(root, encoding="unicode"))
    wrapped.chemistry_validation = getattr(cdxml, "chemistry_validation", None)
    return wrapped


def bold_compound_numbers(cdxml: Any, grounded: list[dict], house: HouseStyle | None) -> tuple[Any, list[str]]:
    """Compound numbers in bold, as the journal style sheets set them.

    A house style that states its own compound-number face keeps it.
    """
    if house is not None and house.convention("compound_label_face") in ("bold", "plain"):
        return cdxml, []
    if not any(g.get("label") for g in grounded):
        return cdxml, []
    root = ET.fromstring(str(cdxml).split("?>", 1)[-1] if str(cdxml).lstrip().startswith("<?") else str(cdxml))
    page = root.find("page")
    labels = {g["id"]: (str(g["label"]) if g.get("label") else None) for g in grounded}
    changed = False
    for sp_id, frag_el, _ in figure_house._species_fragments(root, str(cdxml), grounded):
        t = figure_house._label_of(page, frag_el, labels.get(sp_id))
        for s in (t.iter("s") if t is not None else ()):
            s.set("face", str(int(s.get("face") or 0) | 1))
            changed = True
    if not changed:
        return cdxml, []
    wrapped = renderer._ValidatedCDXML('<?xml version="1.0" encoding="UTF-8" ?>\n'
                                       + ET.tostring(root, encoding="unicode"))
    wrapped.chemistry_validation = getattr(cdxml, "chemistry_validation", None)
    # The default face, not a house convention, so nothing is listed as applied.
    return wrapped, []


def _draw(brief: dict, grounded: list[dict], layout_width: float, gap_scale: float, budget: float,
          line_chars: int | None = None, arrow_bonds: float | None = None, fold: bool = False):
    """Lay out with ``layout_width`` but always measure against the requested ``budget``.

    ``fold`` lets the arrows of a linear route point down.

    The layout is made at ACS geometry, so both widths are converted to ACS points
    first and the brief's style preset is applied (with rescaling) afterwards.
    """
    slug, scale = brief_style(brief)
    house = brief_house(brief)
    record: dict = {"applied": [], "skipped": [], "warnings": []}
    formed = {}
    if house is not None and house.convention("new_bond_color"):
        formed = figure_house.formed_bonds(brief, {g["id"]: g["smiles"] for g in grounded}, record["warnings"])
    plan = figure_house.contraction_plan(brief, grounded, house, formed)
    scheme = _scheme(brief, grounded, layout_width / scale, gap_scale, line_chars, house, arrow_bonds, plan, fold)
    # Styling may replace mapped nodes. Check the native pairs against the brief after styling.
    cdxml = renderer.render(scheme, _defer_atom_maps=True)
    cdxml = _apply_decorations(cdxml, brief, grounded)
    if house is not None:
        cdxml, record["applied"], record["skipped"], warnings = figure_house.apply_house_conventions(
            cdxml, brief, grounded, house, formed, plan)
        record["warnings"] += warnings
    cdxml, applied = bold_compound_numbers(cdxml, grounded, house)
    record["applied"] += applied
    cdxml, applied, warnings = figure_house.apply_species_styling(cdxml, brief, grounded, house, plan)
    record["applied"] += applied
    record["warnings"] += warnings
    cdxml, applied, warnings = figure_house.apply_captions_and_title(cdxml, brief, grounded)
    record["applied"] += applied
    record["warnings"] += warnings
    issues = figure_lint.lint_cdxml(cdxml, max_width=budget / scale)
    # Frames go on after the overlap check: a frame is meant to surround its structure.
    cdxml, applied = figure_house.apply_species_boxes(cdxml, brief, grounded)
    record["applied"] += applied
    if applied:
        issues += figure_lint.frame_issues(cdxml)
    cdxml = styled(cdxml, slug)
    if house is not None:
        cdxml, applied, skipped = figure_house.apply_measured_geometry(cdxml, house, slug, arrow_bonds)
        record["applied"] += applied
        record["skipped"] += skipped
    if house is not None and house.convention("arrow_style") == "bold":
        cdxml = bold_arrows(cdxml, slug)
        record["applied"].append("arrow_style=bold")
    if house is not None and _route_layout(_step_descriptors(brief), brief.get("layout"))[0] == "catalytic-cycle":
        cdxml, applied, skipped = figure_house.apply_figure_type_conventions(cdxml, house, "catalytic_cycle", slug)
        record["applied"] += applied
        record["skipped"] += skipped
    from .figure_atom_maps import preserve_input_maps

    cdxml = preserve_input_maps(cdxml, brief)
    return fit_print_width(cdxml), issues, record


def fit_print_width(cdxml):
    """Move a single-page drawing as a unit when a caption could wrap at the print edge."""
    from ..layout.reaction_cleanup import _shift_element

    root = ET.fromstring(cdxml)
    pages = root.findall("page")
    if len(pages) != 1 or pages[0].get("WidthPages", "1") != "1":
        return cdxml
    page = pages[0]
    # ChemDraw's default US Letter printable area is 612 pt less the two margins.
    margins = [float(v) for v in root.get("PrintMargins", "36 36 36 36").split()]
    printable = 612 - margins[0] - margins[2]
    bounds = renderer.content_bounds("".join(ET.tostring(el, encoding="unicode") for el in page))
    if not bounds:
        return cdxml
    left, top, right, bottom = bounds
    if right <= printable or right - left >= printable:
        return cdxml
    dx = (printable - right - left) / 2
    for el in page:
        _shift_element(el, dx, 0)
    root.set("BoundingBox", f"{left + dx:.2f} {top:.2f} {right + dx:.2f} {bottom:.2f}")
    return figure_house._wrap(root, cdxml)


def _line_change(line_chars: int) -> str:
    return f"broke condition lines longer than {line_chars} characters after a comma, before a bracket or between words"


def _excess(issues: list[dict]) -> float:
    """How far a drawing is over its width; infinite when it has another problem as well."""
    if any(issue["kind"] != "too_wide" for issue in issues):
        return math.inf
    return max((issue.get("width", 0) - issue.get("budget", 0) for issue in issues), default=0.0)


def _relayout(issues: list[dict], max_width: float, gap_scale: float, longest_line: int = 0,
              card_arrow: float | None = None,
              rows: bool = True) -> tuple[float, float, list[str], int | None, float | None]:
    """What to change for a second layout: (width budget, gap scale, changes, line length, shortest arrow).

    ``card_arrow`` is the shortest arrow a house style asks for, in bond lengths; ``rows`` is false for a
    cycle, which has none to wrap.
    """
    changed: list[str] = []
    line_chars = arrow_bonds = None
    kinds = {issue["kind"] for issue in issues}
    if "too_wide" in kinds:
        over = max(i.get("width", 0) - i.get("budget", 0) for i in issues if i["kind"] == "too_wide")
        content = longest_line * renderer._CHAR_WIDTH
        if card_arrow:
            # The card's arrow is longer than its text needs: shorten it before anything else.
            bond = renderer.ACS_BOND_LENGTH
            shortest = max(content / bond + 1.0, min(card_arrow, LayoutRules().min_arrow_bonds))
            arrow_bonds = round(max(card_arrow - (over + 2.0) / bond, shortest), 2)
            if arrow_bonds < card_arrow:
                changed.append(f"shortened the shortest arrow from {card_arrow:.3g} to {arrow_bonds:.3g} bond lengths")
                over -= (card_arrow - arrow_bonds) * bond
            else:
                arrow_bonds = None
        if over > 0:
            if rows:
                max_width = round(max_width * RELAYOUT_WIDTH_FACTOR, 1)
                changed.append(f"narrowed the row width budget to {max_width:g} pt so rows wrap sooner")
            # A long condition line sets the arrow length; break it so the arrow shrinks too.
            wanted = longest_line - math.ceil((over + 12.0) / renderer._CHAR_WIDTH)
            if longest_line > RELAYOUT_MIN_LINE_CHARS and wanted < longest_line:
                line_chars = max(RELAYOUT_MIN_LINE_CHARS, wanted)
                changed.append(_line_change(line_chars))
                if arrow_bonds:  # the text no longer sets the arrow length
                    arrow_bonds = max(line_chars * renderer._CHAR_WIDTH / bond + 1.0, LayoutRules().min_arrow_bonds)
                    arrow_bonds = round(min(arrow_bonds, card_arrow), 2)
    if kinds & {"overlap", "frame_crossing"}:
        gap_scale = round(gap_scale * RELAYOUT_GAP_SCALE, 2)
        changed.append(f"widened the gaps between structures and arrows by x{RELAYOUT_GAP_SCALE:g}")
    return max_width, gap_scale, changed, line_chars, arrow_bonds


def _ligand_labels(brief: dict, grounded: list[dict], card_groups, wanted) -> dict[str, list[str]]:
    """Species id -> labels to contract, for the ligands ``wanted(id, label)`` accepts.

    Two tert-butyl groups on one donor atom (PtBu2) always become labels.
    A species whose brief has an ``abbreviate`` list, even an empty one, is left as asked.
    """
    asked = {str(sp.get("id")) for sp in brief["species"] if "abbreviate" in sp}
    found = {g["id"]: [*(name for name in ligand_groups(g["smiles"]) if wanted(g["id"], name)),
                       *(["tBu"] if has_bulky_donor(g["smiles"]) else [])]
             for g in grounded if g["id"] not in asked}
    return {ident: list(dict.fromkeys([*card_groups, *groups])) for ident, groups in found.items() if groups}


def with_usual_labels(brief: dict, grounded: list[dict], card_groups=()) -> dict:
    """The brief with the ligands contracted that are written as a label in every drawing."""
    return with_labels(brief, _ligand_labels(brief, grounded, card_groups, lambda _, name: name in ALWAYS_LABELS))


# Findings that a phosphine, or a CF3 group, written as a label can clear.
LIGAND_TANGLES = ("bond_overlap", "distorted_skeleton", "hidden_bond", "label_bond_clash")
CF3_TANGLES = ("bond_overlap", "label_clash", "label_bond_clash")


def groups_as_labels(brief: dict, grounded: list[dict], issues: list[dict], cdxml: str,
                     card_groups=()) -> dict[str, list[str]]:
    """Labels for the phosphines and CF3 groups of ``cdxml`` that have no clear drawing when drawn out.

    A phosphine written as a label in one species is written so in all of them.
    """
    text = str(cdxml)
    root = ET.fromstring(text.split("?>", 1)[-1])
    owner = {el.get("id"): ident for ident, el, _ in figure_house._species_fragments(root, text, grounded)}

    found: dict[str, set[str]] = {}
    for issue in issues:
        for i in issue["ids"]:
            if i in owner:
                found.setdefault(owner[i], set()).add(issue["kind"])
    return labels_for_tangles(brief, grounded, found, card_groups)


def labels_for_tangles(brief: dict, grounded: list[dict], found: Mapping[str, set[str]],
                       card_groups=()) -> dict[str, list[str]]:
    """Labels that can clear the kinds of findings each species has (``found``: species id -> kinds)."""
    def tangled(kinds) -> set[str]:
        return {ident for ident, has in found.items() if has & set(kinds)}

    asked = {str(sp.get("id")) for sp in brief["species"] if "abbreviate" in sp}
    ligands, small = tangled(LIGAND_TANGLES), tangled(CF3_TANGLES) - asked
    unclear = _ligand_labels(brief, grounded, (), lambda ident, name: ident in ligands or name in ALWAYS_LABELS)
    names = {name for groups in unclear.values() for name in groups}
    labels = _ligand_labels(brief, grounded, card_groups, lambda _, name: name in names)
    for item in grounded:
        if (item["id"] in small and "CF3" not in card_groups
                and group_matches(mol_from_smiles(item["smiles"]), ["CF3"])):
            labels[item["id"]] = [*labels.get(item["id"], card_groups), "CF3"]
    new = {*LIGAND_LABELS, "CF3"} - {*ALWAYS_LABELS, *card_groups}
    for item in grounded:  # a complex without such a ligand: the alkyl groups of a bulky one
        ident = item["id"]
        if ident in ligands - asked and not new & {*labels.get(ident, ())}:
            labels[ident] = list(dict.fromkeys([*labels.get(ident, card_groups), *crowding_groups(item["smiles"])]))
    new |= {"iPr", "Cy"}
    return {ident: groups for ident, groups in labels.items() if new & {*groups}}


# Ligands and end groups that every chemist reads as a label, for a cycle that is wider than the page.
WIDTH_LABELS = (*LIGAND_LABELS, "NHBoc", "Boc", "CO2tBu", "Cbz", "CO2Bn", "Ts", "OTs", "Tf", "OTf", "OTBS", "TIPS",
                "OTIPS", "Bn", "OBn", "Bz", "OBz", "Piv", "PhthN", "Bpin", "Ph")


def labels_for_width(brief: dict, grounded: list[dict], card_groups=()) -> dict[str, list[str]]:
    """Labels that make a catalytic cycle narrower, for the species whose brief has no ``abbreviate``."""
    asked = {str(sp.get("id")) for sp in brief["species"] if "abbreviate" in sp}
    found = {}
    for item in grounded:
        if item["id"] not in asked:
            groups = {name for name, *_ in group_matches(Chem.MolFromSmiles(item["smiles"]), WIDTH_LABELS)}
            if groups - {*card_groups, *ALWAYS_LABELS}:
                found[item["id"]] = [*card_groups, *(g for g in WIDTH_LABELS if g in groups and g not in card_groups)]
    return found


def cycle_width_advice(brief: dict, grounded: list[dict], issues: list[dict], cdxml: str) -> str:
    """What to do about a cycle that is too wide: the width it needs, and the structures that take it up."""
    scale = brief_style(brief)[1]
    needed = max(i["width"] for i in issues if i["kind"] == "too_wide") * scale
    widths: dict[str, float] = {}
    for ident, element, _ in figure_house._species_fragments(ET.fromstring(str(cdxml).split("?>", 1)[-1]), str(cdxml),
                                                             grounded):
        left, _, right, _ = drawn_fragment_bbox(element)
        widths[ident] = max(widths.get(ident, 0.0), right - left)
    widest = sorted(widths, key=lambda i: (-widths[i], i))[:3]
    return (f"The catalytic cycle does not fit {float(brief.get('max_width') or DEFAULT_MAX_WIDTH):g} pt even stretched "
            f"upright. Set max_width to at least {math.ceil(needed)}, or make its widest structures smaller: "
            + ", ".join(f"{i} ({widths[i]:.0f} pt)" for i in widest)
            + ". Contract groups in them with abbreviate, or write entering and leaving species as text in above or "
              "below.")


def with_labels(brief: dict, labels: dict[str, list[str]]) -> dict:
    """The brief with those species' ligands contracted."""
    return {**brief, "species": [{**sp, "abbreviate": labels[str(sp.get("id"))]} if str(sp.get("id")) in labels else sp
                                 for sp in brief["species"]]}


def labels_change(labels: dict[str, list[str]]) -> str:
    names = sorted({g for groups in labels.values() for g in groups
                    if g in (*LIGAND_LABELS, "Cy", "iPr", "CF3") and g not in ALWAYS_LABELS})
    return (f"wrote {', '.join(names)} as a label in {', '.join(labels)}, which had no clear drawing with these "
            "groups drawn out; abbreviate: [] on a species keeps its groups drawn out")


def species_ligand_labels(species: dict) -> tuple[str, ...]:
    return tuple(g for g in species.get("abbreviate") or () if g in (*LIGAND_LABELS, *ALKYL_LABELS))


def _hapto_templates(grounded: list[dict]) -> dict:
    """Structure key -> eta-n metal template, for the grounded species drawn from one."""
    out = {}
    for item in grounded:
        template = metal_templates.find_template(smiles=item["smiles"]) if item.get("template") else None
        if template is not None and template.hapto:
            out[semantic_key(mol_from_smiles(item["smiles"]))] = template
    return out


def _drawn_inventory(target: Path) -> tuple[dict[str, list[str]], list[str]]:
    """Structure keys in a saved file (eta-n attachments set aside) and metal-connectivity findings."""
    root = ET.parse(str(target)).getroot()
    problems: list[str] = []
    for page in root.iter("page"):
        for fragment in page.findall("fragment"):
            result = check_connected_metal(metal_templates.fragment_graph(fragment))
            if not result.ok:
                problems.append(result.message)
    keys: dict[str, list[str]] = {}
    for ident, mol in read_fragments(ET.tostring(root, encoding="unicode")):
        keys.setdefault(ident, []).append(semantic_key(mol))
    return keys, problems


def _readback(target: Path, grounded: list[dict], used: set[str], fragments: dict, *, brief=None) -> dict:
    wanted: dict[str, list[str]] = {}
    for item in grounded:
        if item["id"] in used:
            key = semantic_key(mol_from_smiles(item["smiles"]))
            wanted.setdefault(key, []).append(item["id"])
    fragment_keys, metal_problems = _drawn_inventory(target)
    found = Counter(key for keys in fragment_keys.values() for key in keys)
    missing = [i for key, ids in wanted.items() if key not in found for i in ids]
    extra = sum(1 for key in found if key not in wanted)
    # A species is listed once in the brief; drawing it again is a layout choice to report.
    redrawn = [i for key, ids in wanted.items() if found.get(key, 0) > len(ids) for i in ids]
    report = {
        "status": "matched" if not missing and not extra else "mismatch",
        "structures_drawn": sum(found.values()),
        "missing": missing,
        "unexpected": extra,
        "redrawn": redrawn,
        "fragment_roundtrip": (fragments or {}).get("status", "unknown"),
        "metal_connectivity": metal_problems,
    }
    if brief is not None:
        house = brief_house(brief)
        descriptors = _step_descriptors(brief, house=house)
        layout, order = _route_layout(descriptors, brief.get("layout"))
        if layout != "catalytic-cycle":
            wrap = brief.get("wrap", DEFAULT_WRAP)
            expected = _expected_drawings([descriptors[i] for i in order], layout, wrap)
            copies = {key: sum(expected[i] for i in ids) for key, ids in wanted.items()}
            again = {i for d in descriptors for i in d.products if d.carried == i} if wrap == "repeat" else set()
            # A wrapped "repeat" row starts by drawing the carried intermediate again.
            report["extra_copies"] = [i for key, ids in wanted.items() for i in ids
                                      if found.get(key, 0) > copies[key] + len(again.intersection(ids))]
            short = [i for key, ids in wanted.items() for i in ids if 0 < found.get(key, 0) < copies[key]]
            if short:
                report["missing"] = [*missing, *short]
                report["status"] = "mismatch"
        report["labels_missing"] = [] if layout == "catalytic-cycle" else figure_house.unlabelled_species(
            target.read_text(encoding="utf-8-sig"), grounded)
        input_keys = {ident: [key] for key, identifiers in wanted.items() for ident in identifiers}
        report["scheme"] = scheme_readback.inspect_scheme(
            target, descriptors, brief, input_keys, fragment_keys, preset=brief_style(brief)[0], house=house,
            arrow_yields=layout == "catalytic-cycle" or not _layout_rules(brief).yield_under_product,
            cycle=layout == "catalytic-cycle")
    return report


def _expected_drawings(steps: list[StepDescriptor], layout: str, wrap: str = DEFAULT_WRAP) -> Counter:
    """How often each species is drawn: once per use, but an intermediate or shared starting material once."""
    drawn: Counter = Counter()
    for step, already in drawn_steps(steps, layout, wrap):
        drawn.update(step.products)
        for content in (step.above_arrow, step.below_arrow):
            drawn.update(content.structures if content else ())
        # The step before it drew the intermediate once, so one use of it needs no drawing of its own:
        # a step that takes two molecules of the same species still draws the second.
        carried = [already] if already else []
        for substrate in step.substrates:
            if substrate in carried:
                carried.remove(substrate)
            else:
                drawn[substrate] += 1
    return drawn


def _render_png(cdxml_path: str, png_path: str) -> str:
    result = official_overrides.render_to_png(cdxml_path, png_path)
    if isinstance(result, dict) and result.get("ok") is False:
        raise RuntimeError(result.get("error") or "native render failed")
    return png_path


def _png_destination(target: Path) -> Path:
    candidate, index = target.with_suffix(".png"), 2
    while candidate.exists():
        candidate = target.with_name(f"{target.stem}_{index}.png")
        index += 1
    return candidate


def _failure(errors: list[str], **extra) -> dict:
    return {"ok": False, "operation": "draw_figure", "errors": errors, **extra}


def draw_figure(brief: dict | str, output_path: str | None = None, render: bool = False) -> dict:
    """Draw a reaction scheme, scope panel, mechanism or molecule grid from a brief (its kind field), and check it, in one call.

    brief is an object (or its JSON text) the caller writes from the user's request:
    species [{id, smiles or name, label?, ring_fills?, atom_halos?, ts_bracket?, color?,
    atom_colors?, bond_colors?, abbreviate?, orientation?, caption?, box?}],
    steps [{substrates [ids], products [ids], above [lines], below [lines], yield,
    arrow solid|dashed|failed|reversible|resonance|retrosynthetic, ts_bracket? (a species id)}] (an
    above or below entry {"structure": id} draws that species at the arrow), optional layout
    (e.g. "catalytic-cycle"), max_width (points, default 504, a double-column
    ACS page), wrap (how a route too wide for one row continues: "serpentine", the default,
    turns down with a vertical arrow so each intermediate is drawn once; "repeat" starts
    each row by redrawing the last product; "none" keeps one row) and steps_per_row, title and panel_label (a bold letter before the title, e.g. "a"), both drawn
    above the figure at its left edge; kind defaults to "scheme". style names a built-in style preset
    from ChemDraw's stock style sheets (default "acs1996"; others include "wiley", "rsc",
    "nature"; chemdraw://style-guide/{preset} lists its settings): the scheme is laid out at
    ACS geometry and then rescaled to the preset's bond length, and max_width is the width
    of the styled figure. A plain "acs1996" scheme also follows the ACS layout: arrows are as long
    as their conditions need, structures are straightened, and the yield goes under the
    product (in a catalytic cycle it stays by the arrow); other presets and house styles
    keep their own layout. style may
    instead name a house style (`cdx.py styles` lists them): its drawing conventions
    (compound numbers, yield placement, abbreviated groups, colours, arrows) are applied to
    the scheme and then its base preset; the report's style lists what was applied and skipped.
    Scope panels take the base preset, the compound-number face and colour, the house style's
    abbreviations and its measured geometry; mechanisms and catalytic cycles also
    take the house style's figure_types colours and arrow weights. The steps may
    form any route, linear or with arms that merge (convergent), forks (divergent) or both
    (branched), or a closed catalytic-cycle (a loop of >= 3 steps or
    layout="catalytic-cycle", with single steps attached outside the circle), in any order;
    the report names the layout used. A species may carry ring_fills ([{ring_index, color,
    style, inset}]), atom_halos ([{atoms, color, radius}]) and ts_bracket (true or
    {superscript, bracket_type, lip_size}), a [...] transition-state bracket with a double
    dagger; a step's ts_bracket names the bracketed species id (true is refused). Atom and
    ring indices are RDKit indices of the species SMILES. color (hex) paints the whole
    structure, atom_colors [{atoms [i...], color}] atoms and
    the bonds between them, bond_colors [{bonds [[i, j]...], color}] bonds;
    abbreviate lists groups to contract (e.g. ["OTf", "Bpin"]; it replaces the house style's
    list for that species, and [] keeps it unabbreviated); orientation flip_horizontal,
    flip_vertical or rotate_180 mirrors or turns the structure about its centre, wedges kept
    correct. A condition line may be text, a run {text, color?, bold?, italic?, superscript?,
    subscript?, plain?} or a list of
    runs that make one line, so a catalyst can be coloured or a reagent set in italics; in
    text, ^{...}, _{...} and !{...} set superscript, subscript and characters as typed; the
    title and a species' caption (a line under its compound number) take the same forms. A
    species' box (true, or {color, fill, style solid|dashed, rounded}) frames the structure
    and the text under it, with an optional fill drawn behind it.
    geometry (cis, trans, fac, mer) sets the isomer of a four- or six-coordinate metal.
    Only the conditions in the brief are drawn; a
    step without any is reported, never filled in. SMILES are used as they are; names go
    through the curated reagent table and, when the network is allowed, PubChem; a name
    that cannot be resolved, or that contradicts the SMILES beside it, stops the run.
    Catalysts such as Pd(PPh3)4, Pd(dppf)Cl2, ferrocene and Grubbs II are drawn as
    connected complexes, by name or structure. Each step is checked for atom balance
    (a missing by-product is named, not drawn; checks_passed is about the drawing and does
    not depend on it), the layout is measured
    for overlaps, tiny text and width, and one automatic re-layout is tried if that
    fails; the report says what changed. The saved file is read back
    and its structures compared with the brief. For schemes, cleanup_reaction (default
    true) tries ChemDraw's Clean Up Reaction on eligible layouts; false keeps the
    generated layout, and reaction_cleanup reports what was applied and why.
    render=True also renders a PNG with
    ChemDraw; without ChemDraw the report says native: not_run. An existing output_path is
    refused; without one a fresh name is made in the temp directory.

    kind "scope" draws a substrate-scope panel instead: species [{id, smiles or name,
    label?, group?, values {field: text}, color?, atom_colors?, bond_colors?, abbreviate?}],
    optional fields [{key, label?, unit?}] (default:
    the keys used in values), reaction {species, steps} (the general reaction above the
    compounds, as in a scheme; [*:1] is drawn R1), conditions, footnotes, title, width_mm and height_mm. The
    structures fill as many editable pages as needed, grouped in first-seen order; a
    missing value is drawn as a dash and noted. output_path is then a new folder
    (page-001.cdxml, ...; PNGs in png/ with render=True).

    kind "mechanism" draws the structures of a mechanism with the curved arrows the brief
    lists: species [{id, smiles or name, label?}] and steps [{substrates, products, above?,
    below?, arrow?, moves [{from, to, electrons?}]}] drawn in the order given. A move runs
    from {species, atom} or {species, bond [i, j]} to the same kind of end, in species that
    are substrates of the step; atoms, and hydrogens written [H], are numbered from 0 in SMILES order (the report lists
    them) and electrons is 2 (full head, default) or 1 (half head). Nothing is inferred: a
    step without moves is refused, a two-electron arrow that starts on an atom without a lone
    pair or charge, or that overfills an atom, is drawn and flagged, and the arrows are checked for
    passing through a bond, a label or another arrow (one automatic re-layout). Two copies of a
    reacting species need two ids. Moves that close a ring (a cycloaddition, a [3,3] shift) draw
    their atoms as that ring. A step with one substrate and one product
    continues the same row with the intermediate drawn once; any other step starts a new
    row, with its substrates drawn again. show_atom_numbers=true prints the atom numbers on a
    draft so the moves can be checked.

    kind "molecule" (also "structures" or "structure_panel") draws a single molecule or a
    multi-structure grid without reaction arrows: species [{id?, smiles or name, label?,
    caption?, orientation?, ring_fills?, atom_halos?, ts_bracket?, box?, color?,
    atom_colors?, bond_colors?, abbreviate?}], optional columns (structures per row),
    numbering ("arabic", "roman", "letter", "plain_roman", "int_number", etc.),
    properties (true or ["formula", "mw", "exact_mass"]), max_width, title, panel_label
    and style, checked and rendered like a scheme.
    """
    brief, errors = _read_brief(brief)
    if brief is not None and brief.get("kind") in ("molecule", "structures", "structure_panel"):
        from .figure_molecule import draw_molecule_figure

        return draw_molecule_figure(brief, output_path, render)
    if brief is not None and brief.get("kind") == "scope":
        from .figure_scope import draw_scope

        return draw_scope(brief, output_path, render)
    if brief is not None and brief.get("kind") == "mechanism":
        from .figure_mechanism import draw_mechanism

        return draw_mechanism(brief, output_path, render)
    if brief is not None:
        errors = _validate(brief)
    if errors:
        return _failure(errors)

    grounded, errors = _ground(brief["species"])
    errors += decoration_errors(brief, grounded)
    if errors:
        return _failure(errors)
    smiles = {g["id"]: g["smiles"] for g in grounded}

    balance, warnings, notes = _check_balance(brief, smiles)
    warnings += figure_house.text_warnings(brief)
    for number, step in enumerate(brief["steps"], 1):
        if not _as_list(step.get("above")) and not _as_list(step.get("below")):
            notes.append(f"step {number} has no conditions; none are drawn.")
    layout = _route_layout(_step_descriptors(brief), brief.get("layout"))[0]
    asked = {"linear": "sequential", "cycle": "catalytic-cycle"}
    wanted = brief.get("layout")
    if wanted and asked.get(wanted, wanted) != asked.get(layout, layout):
        notes.append(f"The steps form a {layout} scheme and were drawn as one; layout {wanted!r} does not fit them. "
                     "The layout follows from the steps.")
    makers = Counter(i for step in brief["steps"] for i in dict.fromkeys(_as_list(step["products"])))
    carried = {i for step in brief["steps"] for i in _as_list(step["substrates"])}
    if layout != "catalytic-cycle" and (twice := [i for i, times in makers.items() if times > 1 and i in carried]):
        notes.append(f"{', '.join(twice)} is made by more than one step. The route goes on from one of them, and the "
                     "others end with a copy of it under the same number.")
    if layout == "branched" and (parts := separate_routes(_step_descriptors(brief))) > 1:
        notes.append(f"The steps form {parts} routes that share no species; each is drawn on rows of its own. If they "
                     "belong together, a step between them is missing or one compound has two ids.")
    raw_smiles = sorted({token for step in brief["steps"] for side in ("above", "below")
                         for text in _condition_texts(brief, step, side)
                         for token in figure_house.smiles_in_text(text)})
    ambiguous = sorted({text for step in brief["steps"] for side in ("above", "below")
                        for text in _condition_texts(brief, step, side) if text in smiles})
    if ambiguous:
        notes.append(f"{', '.join(ambiguous)} at an arrow is printed as text, because the species of that id is also "
                     f"a substrate or product. To draw its structure there, write {{\"structure\": \"{ambiguous[0]}\"}}.")
    if raw_smiles:
        warnings.append(f"The conditions print SMILES as text: {', '.join(raw_smiles)}. Write a name or formula "
                        "(NaBH4, MeOH).")
    used = {i for step in brief["steps"] for side in ("substrates", "products") for i in _as_list(step[side])}
    used |= {i for step in brief["steps"] for side in ("above", "below")
             for i in figure_house.arrow_content(brief, step, side)[0]}
    for item in grounded:
        if item["id"] not in used:
            notes.append(f"species {item['id']} is not used in any step, so it is not drawn.")

    max_width = float(brief.get("max_width") or DEFAULT_MAX_WIDTH)
    gap_scale = 1.0
    try:
        house = brief_house(brief)
        grounded = with_uses(brief, grounded, house)
        highlight = figure_house.add_highlight_fills(brief, grounded, house)
        card_groups = house.convention("abbreviate_groups") or () if house else ()
        drawn_brief = with_usual_labels(brief, grounded, card_groups)
        cdxml, issues, house_record = _draw(drawn_brief, grounded, max_width, gap_scale, max_width)
        relayout = None
        cycle = _route_layout(_step_descriptors(brief), brief.get("layout"))[0] == "catalytic-cycle"
        if issues:
            first_issues = issues
            card_arrow = figure_house.measured_arrow_bonds(house)
            new_width, new_gap, changed, line_chars, arrow_bonds = _relayout(
                issues, max_width, gap_scale, _longest_line(brief), card_arrow, rows=not cycle)
            labels = groups_as_labels(brief, grounded, issues, cdxml, card_groups)
            if labels:
                drawn_brief = with_labels(drawn_brief, labels)
                changed.append(labels_change(labels))
            narrower = labels_for_width(drawn_brief, grounded, card_groups) \
                if cycle and any(issue["kind"] == "too_wide" for issue in issues) else {}
            if narrower:
                drawn_brief = with_labels(drawn_brief, narrower)
                names = sorted({g for groups in narrower.values() for g in groups} - {*card_groups})
                changed.append(f"wrote {', '.join(names)} as labels in {', '.join(narrower)} to make the cycle narrower; "
                               "abbreviate: [] on a species keeps its groups drawn out")
            if changed:
                cdxml, issues, house_record = _draw(drawn_brief, grounded, new_width, new_gap, max_width, line_chars,
                                                    arrow_bonds)
                relayout = {"changed": changed, "first_issues": first_issues}
            for _ in range(2, RELAYOUT_ROUNDS):
                # Rows that turned may leave another line as the widest part.
                if not changed or cycle or {issue["kind"] for issue in issues} != {"too_wide"}:
                    break
                again = _relayout(issues, new_width, new_gap, line_chars or _longest_line(brief))
                shorter = again[3]
                if not shorter:
                    break
                attempt = _draw(drawn_brief, grounded, new_width, new_gap, max_width, shorter, arrow_bonds)
                if _excess(attempt[1]) >= _excess(issues):
                    break
                (cdxml, issues, house_record), line_chars = attempt, shorter
                changed.append(_line_change(shorter))
            if (changed and layout == "sequential" and {issue["kind"] for issue in issues} == {"too_wide"}
                    and brief.get("wrap", DEFAULT_WRAP) == "serpentine" and not brief.get("steps_per_row")):
                # Not even one step fits across the page.
                attempt = _draw(drawn_brief, grounded, max_width, new_gap, max_width, line_chars, arrow_bonds, True)
                if _excess(attempt[1]) < _excess(issues):
                    cdxml, issues, house_record = attempt
                    changed.append("let the arrows of the route point down")
    except Exception as exc:
        return _failure([f"The layout failed: {exc}"], warnings=warnings)

    def read_saved_scheme(path):
        return _readback(path, grounded, used, getattr(cdxml, "chemistry_validation", None), brief=brief)

    try:
        target = artifact_safety.resolve_destination(
            source=None, output_path=output_path, tag="figure", suffix=".cdxml")
        from .reaction_cleanup import apply_to_staged_drawing

        with artifact_safety.staging_file(target) as stage:
            stage.write_text(str(cdxml), encoding="utf-8", newline="")
            # Conditions and captions entered as text must stay text when ChemDraw reopens the drawing.
            mac_automation.protect_captions(stage)
            cleanup = apply_to_staged_drawing(stage, brief, house, max_width, brief_style(brief)[0], read_saved_scheme)
            artifact_safety.publish_file(stage, target)
    except ValueError as exc:  # includes OutputExistsError
        return _failure([str(exc)], warnings=warnings)

    if cleanup["status"] == "applied":
        issues = []  # The published native candidate passed the saved-file lint.
    elif cleanup["status"] != "skipped":
        message = f"The initial layout was retained. Native reaction cleanup: {cleanup['reason']}"
        # Only the user can free a ChemDraw that is in the way.
        (warnings if cleanup.get("error_code") == "chemdraw_in_use" else notes).append(message)
    warnings.extend(house_record["warnings"])
    for issue in issues:
        warnings.append(f"Layout check: {issue['message']}")
    if cycle and any(issue["kind"] == "too_wide" for issue in issues):
        warnings.append(cycle_width_advice(brief, grounded, issues, cdxml))
    readback = read_saved_scheme(target)
    preset_comparison = readback["scheme"]["geometry"]["preset_comparison"]
    if preset_comparison["differences"]:
        warnings.append(f"Saved document settings differ from the {preset_comparison['preset']} preset: "
                        + ", ".join(preset_comparison["differences"]) + ".")
    annotation_errors = [row["step"] for row in readback["scheme"]["steps"]
                         if "mismatch" in (row["conditions_status"], row["yield"]["status"])]
    if annotation_errors:
        warnings.append(f"Saved step annotations differ from the brief for steps {annotation_errors}.")
    missing_steps = [row["step"] for row in readback["scheme"]["steps"]
                     if "missing" in (row["saved_step"], row.get("drawn_step"))]
    if missing_steps:
        warnings.append(f"The saved file has no arrow between the substrates and products of steps {missing_steps}: "
                        "the drawing shows a different reaction from the brief.")
    stray_arrows = readback["scheme"]["unexpected_arrows"]
    if stray_arrows:
        warnings.append(f"Arrows {stray_arrows} run between species that no step of the brief connects.")
    unverified = [row["step"] for row in readback["scheme"]["steps"]
                  if row["yield"]["status"] == "unverified" or
                  (row["conditions_status"] == "unverified" and any(row["supplied_conditions"].values()))]
    if unverified:
        notes.append(f"Check conditions or yields manually for steps {unverified}: "
                     "their association with a saved arrow was not fully verified.")
    if readback["status"] != "matched":
        warnings.append(f"The saved file does not match the brief: missing {readback['missing']}, "
                        f"{readback['unexpected']} unexpected structure(s).")

    repeated = readback.get("extra_copies") or []
    if repeated:
        warnings.append(f"Species {repeated} are drawn more often than the steps use them. An intermediate is drawn "
                        "once when one id is the product of a step and a substrate of the next one.")
    if readback["labels_missing"]:
        warnings.append(f"The compound number of {readback['labels_missing']} is missing or not directly under its "
                        "structure.")
    if readback["fragment_roundtrip"] != "preserved":
        warnings.append(f"Per-structure round-trip is {readback['fragment_roundtrip']}: "
                        "a structure may have changed while drawing.")

    native: dict[str, Any]
    produced = [target]
    if not render:
        native = {"status": "not_run", "reason": "native rendering was not requested"}
        notes.append("The drawing has not been rendered natively; look at a render before treating it as final.")
    else:
        png = _png_destination(target)
        try:
            if cleanup["status"] != "skipped" and mac_automation.is_macos() and mac_automation.find_application():
                mac_automation.export_isolated(target, png)
            else:
                _render_png(str(target), str(png))
            native = {"status": "rendered", "png_path": str(png)}
            produced.append(png)
        except Exception as exc:
            native = {"status": "not_run", "reason": str(exc)}
            notes.append("Native rendering did not run, so the drawing is an unrendered draft.")

    report = {
        "ok": True,
        "operation": "draw_figure",
        "output_path": str(target),
        "layout": layout,
        "species": [{k: g[k] for k in ("id", "label", "name", "smiles", "source", "template") if k in g}
                    for g in grounded],
        "steps": balance,
        "reaction_cleanup": cleanup,
        "style": style_report(brief_style(brief)[0], house,
                              house_record["applied"] + ([highlight] if highlight else []),
                              house_record["skipped"]),
        "lint": {"issues": issues, "relayout": relayout, "max_width": max_width},
        "readback": readback,
        "native": native,
        "balanced": balance_verdict(balance),
        "checks_passed": (not issues and not annotation_errors and not raw_smiles and not missing_steps
                          and not stray_arrows
                          and not preset_comparison["differences"]
                          and readback["status"] == "matched" and not repeated
                          and not readback["labels_missing"]
                          and readback["fragment_roundtrip"] == "preserved"),
        "notes": notes,
        "warnings": warnings,
    }
    return finish_figure(report, grounded, produced)
