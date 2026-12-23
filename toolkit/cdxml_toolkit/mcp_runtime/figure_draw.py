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

from ..chemdraw import mac_automation
from ..chemistry_semantics import is_metal, read_fragments, semantic_key, smiles_error, stereo_remarks
from ..postconditions import check_connected_metal
from ..render import renderer
from ..render import coordination_layout
from ..render.ligand_labels import ALWAYS_LABELS, LIGAND_LABELS, ligand_groups
from ..render.route_graph import classify_route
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
ARROWS = ("solid", "dashed", "failed", "reversible", "resonance", "retrosynthetic")
BRIEF_KEYS = {"kind", "species", "steps", "max_width", "title", "panel_label", "style", "layout",
              "cleanup_reaction", "wrap", "steps_per_row"}
# What one drawn structure may say; a key outside the set is a typo, and it is reported, not ignored.
SPECIES_KEYS = {
    "id", "smiles", "name", "label", "caption", "orientation", "geometry", "template",
    "ring_fills", "atom_halos", "ts_bracket", "box", *figure_house.SPECIES_STYLE_KEYS,
}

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
    if entry.get("geometry") not in (None, *coordination_layout.GEOMETRIES):
        errors.append(f"Species {ident}: geometry must be one of {list(coordination_layout.GEOMETRIES)}.")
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
                errors += figure_house.condition_line_errors(line, f"Step {number} {side}")
    if brief.get("wrap", DEFAULT_WRAP) not in VALID_WRAPS:
        errors.append(f"wrap must be one of {sorted(VALID_WRAPS)}.")
    per_row = brief.get("steps_per_row")
    if per_row is not None and (isinstance(per_row, bool) or not isinstance(per_row, int) or per_row < 1):
        errors.append("steps_per_row must be a whole number of at least 1.")
    if steps and not errors:
        try:
            _route_layout(_step_descriptors(brief), brief.get("layout"))
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def offline_match(name: str) -> dict | None:
    """What a chemical name resolves to offline with normal confidence, else None."""
    from ..naming.mol_builder import resolve_compound

    try:
        found = resolve_compound(str(name), use_network=False)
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
    mol_a, mol_b = Chem.MolFromSmiles(a), Chem.MolFromSmiles(b)
    if mol_a is None or mol_b is None:
        return None
    return semantic_key(mol_a) == semantic_key(mol_b)


def _name_against_smiles(match: dict, smiles: str) -> str:
    """same, unchecked (only stereochemistry nobody confirmed for the name differs) or different."""
    if _same_structure(match["smiles"], smiles) is not False:
        return "same"
    if (match.get("stereo_check") or {}).get("status", stereo_check.CONFIRMED) == stereo_check.CONFIRMED:
        return "different"
    verdict = stereo_check.compare(match["smiles"], smiles)
    if verdict in ("same", "theirs_complete"):  # the SMILES only adds what the name lookup left open
        return "same"
    return "different" if verdict == "structure" else "unchecked"


def _ground(species: list[dict]) -> tuple[list[dict], list[str]]:
    """Attach a checked SMILES and its provenance to every species.

    A species that gives both a name and a SMILES is cross-checked: when the name
    resolves offline to a different structure the run stops, unless they differ only
    in stereochemistry that the name lookup could not confirm. The display label is
    free text and is never resolved.
    """
    from ..naming.mol_builder import resolve_compound

    grounded: list[dict] = []
    errors: list[str] = []
    for entry in species:
        ident = str(entry["id"])
        record = {"id": ident, "label": entry.get("label"), "name": entry.get("name")}
        smiles = entry.get("smiles")
        geometry = entry.get("geometry")
        if smiles:
            try:
                smiles, tagged = coordination_layout.read_geometry_tag(str(smiles))
            except ValueError as exc:
                errors.append(f"Species {ident}: {exc}.")
                continue
            if geometry and tagged and geometry != tagged:
                errors.append(f"Species {ident}: geometry is {geometry!r}, but the stereo tag in the SMILES says "
                              f"{tagged!r}. Give one of them.")
                continue
            geometry = geometry or tagged
        name_template = metal_templates.find_template(name=entry.get("name"))
        if smiles:
            source = "user"
            match = offline_match(entry["name"]) if entry.get("name") and not name_template else None
            named = str(match["smiles"]) if match else None
            agreement = _name_against_smiles(match, smiles) if match else "same"
            if agreement == "unchecked":
                record["resolution"] = {"stereo_check": {
                    "status": stereo_check.UNVERIFIED,
                    "message": f"The SMILES given for {entry['name']!r} is drawn. An offline name lookup gives other "
                               "stereochemistry, which it could not confirm; check the SMILES against the source."}}
            elif agreement == "different":
                errors.append(
                    f"Species {ident}: the name {entry['name']!r} is {named}, but the SMILES given is "
                    f"{smiles}. Correct the name or the SMILES so they describe the same structure."
                )
                continue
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
            found = resolve_compound(str(entry["name"]), use_network=network_allowed())
            if not found.get("ok") or not found.get("smiles"):
                errors.append(
                    f"Species {ident}: could not resolve the name {entry['name']!r} "
                    f"({found.get('error', 'no match')}). Give a SMILES instead."
                )
                continue
            smiles, source = found["smiles"], str(found.get("source") or "resolved")
            record["resolution"] = {key: found[key] for key in
                                    ("source_tier", "confidence", "unspecified_stereocentres", "stereo_check") if key in found}
        written = str(smiles)
        smiles = metal_templates.donor_bonds(written)
        if smiles != written:
            record["donor_bonds"] = True
        problem = smiles_error(smiles)
        if problem:
            errors.append(f"Species {ident}: {problem}")
            continue
        template = name_template or metal_templates.find_template(smiles=smiles)
        if template is not None:
            # Draw the complex with its metal-ligand bonds instead of a lone metal atom.
            record["template"] = template.id
            smiles = template.smiles
        if geometry:
            try:
                coordination_layout.check_geometry(Chem.MolFromSmiles(smiles), geometry)
            except ValueError as exc:
                errors.append(f"Species {ident}: {exc}.")
                continue
            record["geometry"] = geometry
        grounded.append({**record, "smiles": smiles, "source": source, "stereo_remarks": stereo_remarks(smiles)})
    return grounded, errors


def _check_isomers(report: dict, grounded: list[dict], artifacts: list[Path]) -> None:
    """Compare the cis/trans or fac/mer isomer of each metal in the saved file with the one asked for."""
    asked = {entry["id"]: entry.get("geometry") for entry in grounded}
    saved = next((path for path in artifacts if Path(path).suffix.lower() == ".cdxml"), None)
    if saved is None or not any(is_metal(a) for g in grounded for a in Chem.MolFromSmiles(g["smiles"]).GetAtoms()):
        return
    text = Path(saved).read_text(encoding="utf-8")
    wrong = set(asked) - {ident for ident, geometry in asked.items() if not geometry}
    assumed = {}
    for ident, _, mol in figure_house._species_fragments(ET.parse(str(saved)).getroot(), text, grounded):
        drawn = [name for _, name in coordination_layout.drawn_isomers(mol, bool(asked[ident]))]
        if asked[ident]:
            if drawn == [asked[ident]]:
                wrong.discard(ident)
        elif drawn:
            assumed[ident] = ", ".join(drawn)
    for ident in sorted(wrong):
        report["checks_passed"] = False
        report["warnings"].append(f"Metal complex: {ident} is not drawn as the {asked[ident]} isomer that was asked for.")
    for ident, name in assumed.items():
        report["warnings"].append(
            f"Metal complex: {ident} is drawn as the {name} isomer, which its SMILES does not state. Check it "
            f"against the source and give the species a geometry ({', '.join(coordination_layout.GEOMETRIES)}).")


def finish_figure(report: dict, grounded: list[dict], artifacts: list[Path]) -> dict:
    """Findings every kind of figure shares: loose metal complexes, rewritten bonds, name resolution."""
    problems = report["readback"].get("metal_connectivity")
    if problems is None:  # a panel of loose parts is read back by its parts, so ask the species themselves
        problems = [result.message for result in (check_connected_metal(g["smiles"]) for g in grounded) if not result.ok]
    for problem in problems:
        report["checks_passed"] = False
        report["warnings"].append(f"Metal complex: {problem}")
    _check_isomers(report, grounded, artifacts)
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
                "Verify its identity against the source or supply the confirmed SMILES."
            )
        finding = resolution.get("stereo_check") or {}
        if finding.get("status", stereo_check.CONFIRMED) != stereo_check.CONFIRMED:
            unchecked_stereo = True
            report["warnings"].insert(0, f"Species {species['id']}: {finding['message']}")
            if finding["status"] in stereo_check.UNRESOLVED:
                report["checks_passed"] = False
    for entry in grounded:
        notes, warnings = entry.get("stereo_remarks") or ([], [])
        report["notes"] += [f"Species {entry['id']}: {note}" for note in notes]
        report["warnings"] += [f"Species {entry['id']}: {warning}" for warning in warnings]
        if warnings:
            report["checks_passed"] = False
            unchecked_stereo = True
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


ARROW_REAGENT_SPLIT = re.compile(r"\s*[,;]\s*")
MAX_ARROW_REAGENTS = 6


def _arrow_reagents(step: dict, smiles: dict[str, str]) -> list[tuple[str, str]]:
    """(text, SMILES) of each reagent written above the arrow that has a structure.

    A reagent has a structure when its text is a species id of the brief or a name
    that resolves offline with normal confidence; other text (temperatures, times,
    "cat.") is not a reagent.
    """
    found: list[tuple[str, str]] = []
    for line in _as_list(step.get("above")):
        for token in ARROW_REAGENT_SPLIT.split(figure_house.condition_text(line)):
            token = token.strip()
            if not token:
                continue
            structure = smiles.get(token) or offline_structure(token)
            if structure and Chem.MolFromSmiles(structure) is not None:
                found.append((token, structure))
    return found[:MAX_ARROW_REAGENTS]


def _missing_atoms(result: dict) -> int:
    total = 0
    for key in ("missing_from_products", "missing_from_reactants"):
        if result.get(key):
            total += sum(int(n or 1) for n in re.findall(r"[A-Z][a-z]?(\d*)", result[key]["formula"]))
    return total


def _balance_step(substrates: list[dict], products: list[dict], reagents: list[tuple[str, str]]) -> tuple[dict, list[str]]:
    """Balance with the subset of arrow reagents that leaves the fewest atoms unaccounted for."""
    best: tuple[int, int, dict, list[str]] | None = None
    for size in range(len(reagents) + 1):
        for subset in itertools.combinations(reagents, size):
            reaction = {"reactants": substrates + [{"smiles": s, "label": t} for t, s in subset],
                        "agents": [], "products": products}
            result = check_reaction_balance(reaction)["reactions"][0]
            score = (0 if result["balanced"] else 1 + _missing_atoms(result), size)
            if best is None or score < best[:2]:
                best = (*score, result, [t for t, _ in subset])
        if best is not None and best[0] == 0:
            break
    assert best is not None
    return best[2], best[3]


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
    for number, step in enumerate(brief["steps"], 1):
        substrates = [{"smiles": smiles[i], "label": i} for i in _as_list(step["substrates"])]
        products = [{"smiles": smiles[i], "label": i} for i in _as_list(step["products"])]
        if step.get("arrow") == "retrosynthetic":  # drawn from the target to its precursors
            substrates, products = products, substrates
        try:
            result, counted = _balance_step(substrates, products, _arrow_reagents(step, smiles))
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
            line_chars: int | None = None, house: HouseStyle | None = None) -> SchemeDescriptor:
    orientation = {str(sp.get("id")): sp.get("orientation") for sp in brief.get("species") or []
                   if isinstance(sp, dict) and sp.get("orientation")}
    labels = {str(sp.get("id")): species_ligand_labels(sp) for sp in brief.get("species") or [] if isinstance(sp, dict)}
    structures = {
        g["id"]: StructureRef(id=g["id"], smiles=g["smiles"], label=(str(g["label"]) if g["label"] else None),
                              orientation=orientation.get(g["id"]), ligand_labels=labels.get(g["id"], ()),
                              hapto=metal_templates.hapto_rings(g["smiles"]), geometry=g.get("geometry"))
        for g in grounded
    }
    steps = _step_descriptors(brief, line_chars, house)
    layout, order = _route_layout(steps, brief.get("layout"))
    stacked = house is not None and house.convention("substrate_layout") == "stacked_plus"
    return SchemeDescriptor(
        structures=structures, steps=[steps[i] for i in order], layout=layout,
        wrap=brief.get("wrap", DEFAULT_WRAP), steps_per_row=brief.get("steps_per_row"),
        max_row_width=max_width, gap_scale=gap_scale, title=brief.get("title"),
        substrate_layout="stacked_plus" if stacked else "inline", rules=_layout_rules(brief),
    )


def _broken_lines(lines: list[str], line_chars: int | None) -> list[str]:
    """Break each condition line longer than ``line_chars`` after its commas; the text is unchanged."""
    if not line_chars:
        return lines
    out: list[str] = []
    for line in lines:
        current = ""
        for part in line.split(", "):
            candidate = f"{current}, {part}" if current else part
            if current and len(candidate) > line_chars:
                out.append(current + ",")
                current = part
            else:
                current = candidate
        out.append(current)
    return out


def _longest_line(brief: dict) -> int:
    return max((len(str(t)) for step in brief["steps"] for side in ("above", "below")
                for t in _as_list(step.get(side))), default=0)


def _step_descriptors(brief: dict, line_chars: int | None = None,
                      house: HouseStyle | None = None) -> list[StepDescriptor]:
    steps = []
    for number, step in enumerate(brief["steps"], 1):
        above, below = figure_house.split_conditions(
            [figure_house.condition_text(t) for t in _as_list(step.get("above"))],
            [figure_house.condition_text(t) for t in _as_list(step.get("below"))], house)
        above = _broken_lines(above, line_chars)
        below = _broken_lines(below, line_chars)
        yield_text = figure_house.step_yield(step, house)
        steps.append(StepDescriptor(
            substrates=[str(i) for i in _as_list(step["substrates"])],
            products=[str(i) for i in _as_list(step["products"])],
            above_arrow=ArrowContent(text=above) if above else None,
            below_arrow=ArrowContent(text=below) if below else None,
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


def _apply_decorations(cdxml: str, brief: dict, grounded: list[dict]) -> str:
    """Inject ring_fills, atom_halos, and ts_bracket decorations around species fragments."""
    raw_species = {str(s["id"]): s for s in brief.get("species", []) if isinstance(s, Mapping) and s.get("id")}
    step_ts_ids: set[str] = set()
    for step in brief.get("steps", []):
        if not isinstance(step, Mapping):
            continue
        ts_val = step.get("ts_bracket")
        if ts_val is None or ts_val is False:
            continue
        if isinstance(ts_val, bool):
            raise ValueError(
                'steps[].ts_bracket must name the transition-state species id '
                '(ts_bracket: "<species id>"), not true; or set ts_bracket on that species'
            )
        if isinstance(ts_val, str):
            step_ts_ids.add(ts_val)
        elif isinstance(ts_val, (list, tuple)):
            for sid in ts_val:
                step_ts_ids.add(str(sid))

    has_any = bool(step_ts_ids) or any(
        sp.get("ring_fills") or sp.get("atom_halos") or sp.get("ts_bracket")
        for sp in raw_species.values()
    )
    if not has_any:
        return cdxml

    smiles_by_id = {g["id"]: g["smiles"] for g in grounded}
    key_to_ids: dict[str, list[str]] = {}
    for g in grounded:
        mol = Chem.MolFromSmiles(g["smiles"])
        if mol is not None:
            key_to_ids.setdefault(semantic_key(mol), []).append(g["id"])

    root = ET.fromstring(str(cdxml))
    page = root.find("page")
    if page is None:
        return cdxml

    frag_elem_by_id = {f.get("id", ""): f for f in page.findall("fragment")}
    try:
        parsed_frags = read_fragments(str(cdxml))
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
        lower = text.lower()
        if lower in JACS_PALETTE:
            text = JACS_PALETTE[lower]
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        if len(text) != 6:
            return "4"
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
    key_seen: dict[str, int] = {}
    bg_xml: list[str] = []
    fg_xml: list[str] = []

    for frag_id_str, frag_mol in parsed_frags:
        frag_el = frag_elem_by_id.get(str(frag_id_str))
        if frag_el is None:
            continue
        f_key = semantic_key(frag_mol)
        cand_ids = key_to_ids.get(f_key, [])
        if not cand_ids:
            continue
        # Species sharing a structure are consumed in document order, one fragment each.
        seen = key_seen.get(f_key, 0)
        key_seen[f_key] = seen + 1
        sp_id = cand_ids[min(seen, len(cand_ids) - 1)]
        sp_cfg = raw_species.get(sp_id, {})
        src_mol = Chem.MolFromSmiles(smiles_by_id.get(sp_id, ""))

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

        needs_atoms = bool(sp_cfg.get("ring_fills") or sp_cfg.get("atom_halos"))
        node_pts: list[tuple[float, float]] = []
        if needs_atoms:
            node_pts = _species_atom_points(frag_mol, src_mol, top_pts, sp_id)

        # 1. Ring fills
        ring_fills = sp_cfg.get("ring_fills") or []
        if ring_fills and src_mol is not None:
            atom_rings = list(src_mol.GetRingInfo().AtomRings())
            for rf in ring_fills:
                if not isinstance(rf, Mapping):
                    continue
                if "atoms" in rf:
                    r_atoms = [int(x) for x in rf["atoms"]]
                else:
                    r_idx = int(rf.get("ring_index", 0))
                    if 0 <= r_idx < len(atom_rings):
                        r_atoms = list(atom_rings[r_idx])
                    else:
                        continue
                r_pts = [node_pts[i] for i in r_atoms if 0 <= i < len(node_pts)]
                if len(r_pts) < 3:
                    continue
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
            if not isinstance(halo, Mapping):
                continue
            h_atoms = halo.get("atoms")
            if h_atoms is None and "atom" in halo:
                h_atoms = [halo["atom"]]
            if not h_atoms:
                continue
            r = float(halo.get("radius", 8.0))
            c_idx = resolve_color(halo.get("color", "pastel_yellow"))
            for a_idx in h_atoms:
                idx_i = int(a_idx)
                if 0 <= idx_i < len(node_pts):
                    ax, ay = node_pts[idx_i]
                    next_id += 1
                    bg_xml.append(
                        f'<graphic id="{next_id}" GraphicType="Oval" OvalType="Circle Filled" '
                        f'color="{c_idx}" Z="1" '
                        f'BoundingBox="{ax - r:.2f} {ay - r:.2f} {ax + r:.2f} {ay + r:.2f}" '
                        f'Center3D="{ax:.2f} {ay:.2f} 0" '
                        f'MajorAxisEnd3D="{ax + r:.2f} {ay:.2f} 0" '
                        f'MinorAxisEnd3D="{ax:.2f} {ay + r:.2f} 0"/>'
                    )

        # 3. Transition-state bracket
        ts_spec = sp_cfg.get("ts_bracket") or (sp_id in step_ts_ids)
        if ts_spec:
            ts_dict = ts_spec if isinstance(ts_spec, Mapping) else {}
            superscript = str(ts_dict.get("superscript", "\u2021"))
            bracket_type = str(ts_dict.get("bracket_type", "Square"))
            lip = float(ts_dict.get("lip_size", 5.0))
            fx1, fy1 = min(p[0] for p in top_pts), min(p[1] for p in top_pts)
            fx2, fy2 = max(p[0] for p in top_pts), max(p[1] for p in top_pts)
            bx1, by1, bx2, by2 = fx1 - 5.0, fy1 - 4.0, fx2 + 5.0, fy2 + 4.0
            next_id += 1
            left_id = next_id
            next_id += 1
            right_id = next_id
            next_id += 1
            bg_id = next_id
            next_id += 1
            att1_id = next_id
            next_id += 1
            att2_id = next_id
            next_id += 1
            tid = next_id
            tx = bx2 + 2.5
            ty = by1 - 2.0
            fg_xml.append(
                f'<graphic id="{left_id}" BoundingBox="{bx1:.2f} {by1:.2f} {bx1 + lip:.2f} {by2:.2f}" '
                f'GraphicType="Bracket" BracketType="{bracket_type}" LipSize="{lip:g}"/>'
            )
            fg_xml.append(
                f'<graphic id="{right_id}" BoundingBox="{bx2:.2f} {by1:.2f} {bx2 - lip:.2f} {by2:.2f}" '
                f'GraphicType="Bracket" BracketType="{bracket_type}" LipSize="{lip:g}"/>'
            )
            bracketed_ids = " ".join(node_ids)
            fg_xml.append(
                f'<bracketedgroup id="{bg_id}" BracketedObjectIDs="{bracketed_ids}" BracketType="{bracket_type}">'
                f'<bracketattachment id="{att1_id}" GraphicID="{left_id}"/>'
                f'<bracketattachment id="{att2_id}" GraphicID="{right_id}"/>'
                f'</bracketedgroup>'
            )
            fg_xml.append(
                f'<t id="{tid}" p="{tx:.2f} {ty:.2f}" '
                f'BoundingBox="{tx:.2f} {ty - 7.5:.2f} {tx + 5.5:.2f} {ty + 1.0:.2f}" '
                f'InterpretChemically="no">'
                f'<s font="3" size="10" color="0" face="0">{superscript}</s></t>'
            )

    if not bg_xml and not fg_xml:
        return cdxml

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


def _layout_rules(brief: dict) -> LayoutRules:
    """The ACS rules for the plain ACS preset; a house style sets its measured shortest arrow."""
    house = brief_house(brief)
    if house is None and brief_style(brief)[0] == DEFAULT_STYLE_PRESET:
        return ACS_LAYOUT_RULES
    arrow_bonds = figure_house.measured_arrow_bonds(house)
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
          line_chars: int | None = None):
    """Lay out with ``layout_width`` but always measure against the requested ``budget``.

    The layout is made at ACS geometry, so both widths are converted to ACS points
    first and the brief's style preset is applied (with rescaling) afterwards.
    """
    slug, scale = brief_style(brief)
    house = brief_house(brief)
    scheme = _scheme(brief, grounded, layout_width / scale, gap_scale, line_chars, house)
    # Styling may replace mapped nodes. Check the native pairs against the brief after styling.
    cdxml = renderer.render(scheme, _defer_atom_maps=True)
    cdxml = metal_templates.apply_hapto_templates(cdxml, _hapto_templates(grounded))
    cdxml = _apply_decorations(cdxml, brief, grounded)
    record: dict = {"applied": [], "skipped": [], "warnings": []}
    if house is not None:
        cdxml, record["applied"], record["skipped"], record["warnings"] = figure_house.apply_house_conventions(
            cdxml, brief, grounded, house)
    cdxml, applied = bold_compound_numbers(cdxml, grounded, house)
    record["applied"] += applied
    cdxml, applied, warnings = figure_house.apply_species_styling(cdxml, brief, grounded, house)
    record["applied"] += applied
    record["warnings"] += warnings
    cdxml, applied, warnings = figure_house.apply_captions_and_title(cdxml, brief, grounded)
    record["applied"] += applied
    record["warnings"] += warnings
    issues = figure_lint.lint_cdxml(cdxml, max_width=budget / scale)
    # Frames go on after the overlap check: a frame is meant to surround its structure.
    cdxml, applied = figure_house.apply_species_boxes(cdxml, brief, grounded)
    record["applied"] += applied
    cdxml = styled(cdxml, slug)
    if house is not None:
        cdxml, applied, skipped = figure_house.apply_measured_geometry(cdxml, house, slug)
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


def _relayout(issues: list[dict], max_width: float, gap_scale: float,
              longest_line: int = 0) -> tuple[float, float, list[str], int | None]:
    changed: list[str] = []
    line_chars = None
    kinds = {issue["kind"] for issue in issues}
    if "too_wide" in kinds:
        max_width = round(max_width * RELAYOUT_WIDTH_FACTOR, 1)
        changed.append(f"narrowed the row width budget to {max_width:g} pt so rows wrap sooner")
        # A long condition line sets the arrow length; break it so the arrow shrinks too.
        over = max(i.get("width", 0) - i.get("budget", 0) for i in issues if i["kind"] == "too_wide")
        wanted = longest_line - math.ceil((over + 12.0) / renderer._CHAR_WIDTH)
        if longest_line > RELAYOUT_MIN_LINE_CHARS and wanted < longest_line:
            line_chars = max(RELAYOUT_MIN_LINE_CHARS, wanted)
            changed.append(f"broke condition lines longer than {line_chars} characters after a comma")
    if "overlap" in kinds:
        gap_scale = round(gap_scale * RELAYOUT_GAP_SCALE, 2)
        changed.append(f"widened the gaps between structures and arrows by x{RELAYOUT_GAP_SCALE:g}")
    return max_width, gap_scale, changed, line_chars


def _ligand_labels(brief: dict, grounded: list[dict], card_groups, wanted) -> dict[str, list[str]]:
    """Species id -> labels to contract, for the ligands ``wanted(id, label)`` accepts.

    A species whose brief has an ``abbreviate`` list, even an empty one, is left as asked.
    """
    asked = {str(sp.get("id")) for sp in brief["species"] if "abbreviate" in sp}
    found = {g["id"]: [name for name in ligand_groups(g["smiles"]) if wanted(g["id"], name)]
             for g in grounded if g["id"] not in asked}
    return {ident: list(dict.fromkeys([*card_groups, *groups])) for ident, groups in found.items() if groups}


def with_usual_labels(brief: dict, grounded: list[dict], card_groups=()) -> dict:
    """The brief with the ligands contracted that are written as a label in every drawing."""
    return with_labels(brief, _ligand_labels(brief, grounded, card_groups, lambda _, name: name in ALWAYS_LABELS))


# Findings that a phosphine, or a CF3 group, written as a label can clear.
LIGAND_TANGLES = ("bond_overlap", "hidden_bond", "label_bond_clash")
CF3_TANGLES = ("bond_overlap", "label_clash", "label_bond_clash")


def groups_as_labels(brief: dict, grounded: list[dict], issues: list[dict], cdxml: str,
                     card_groups=()) -> dict[str, list[str]]:
    """Labels for the phosphines and CF3 groups of ``cdxml`` that have no clear drawing when drawn out."""
    text = str(cdxml)
    root = ET.fromstring(text.split("?>", 1)[-1])
    owner = {el.get("id"): ident for ident, el, _ in figure_house._species_fragments(root, text, grounded)}

    def tangled(kinds) -> set[str]:
        return {owner[i] for issue in issues if issue["kind"] in kinds for i in issue["ids"] if i in owner}

    asked = {str(sp.get("id")) for sp in brief["species"] if "abbreviate" in sp}
    ligands, small = tangled(LIGAND_TANGLES), tangled(CF3_TANGLES) - asked
    labels = _ligand_labels(brief, grounded, card_groups,
                            lambda ident, name: ident in ligands or name in ALWAYS_LABELS)
    for item in grounded:
        if (item["id"] in small and "CF3" not in card_groups
                and group_matches(Chem.MolFromSmiles(item["smiles"]), ["CF3"])):
            labels[item["id"]] = [*labels.get(item["id"], card_groups), "CF3"]
    new = {*LIGAND_LABELS, "CF3"} - {*ALWAYS_LABELS, *card_groups}
    return {ident: groups for ident, groups in labels.items() if new & {*groups}}


def with_labels(brief: dict, labels: dict[str, list[str]]) -> dict:
    """The brief with those species' ligands contracted."""
    return {**brief, "species": [{**sp, "abbreviate": labels[str(sp.get("id"))]} if str(sp.get("id")) in labels else sp
                                 for sp in brief["species"]]}


def labels_change(labels: dict[str, list[str]]) -> str:
    names = sorted({g for groups in labels.values() for g in groups
                    if g in (*LIGAND_LABELS, "CF3") and g not in ALWAYS_LABELS})
    return (f"wrote {', '.join(names)} as a label in {', '.join(labels)}, which had no clear drawing with these "
            "groups drawn out; abbreviate: [] on a species keeps its groups drawn out")


def species_ligand_labels(species: dict) -> tuple[str, ...]:
    return tuple(g for g in species.get("abbreviate") or () if g in LIGAND_LABELS)


def _hapto_templates(grounded: list[dict]) -> dict:
    """Structure key -> eta-n metal template, for the grounded species drawn from one."""
    out = {}
    for item in grounded:
        template = metal_templates.find_template(smiles=item["smiles"]) if item.get("template") else None
        if template is not None and template.hapto:
            out[semantic_key(Chem.MolFromSmiles(item["smiles"]))] = template
    return out


def _drawn_inventory(target: Path) -> tuple[dict[str, list[str]], list[str]]:
    """Structure keys in a saved file (eta-n attachments set aside) and metal-connectivity findings."""
    root = ET.parse(str(target)).getroot()
    problems: list[str] = []
    for page in root.iter("page"):
        for k, fragment in enumerate(list(page)):
            if fragment.tag != "fragment":
                continue
            result = check_connected_metal(metal_templates.fragment_graph(fragment))
            if not result.ok:
                problems.append(result.message)
            page.remove(fragment)
            page.insert(k, metal_templates.strip_hapto(fragment))
    keys: dict[str, list[str]] = {}
    for ident, mol in read_fragments(ET.tostring(root, encoding="unicode")):
        keys.setdefault(ident, []).append(semantic_key(mol))
    return keys, problems


def _readback(target: Path, grounded: list[dict], used: set[str], fragments: dict, *, brief=None) -> dict:
    wanted: dict[str, list[str]] = {}
    for item in grounded:
        if item["id"] in used:
            key = semantic_key(Chem.MolFromSmiles(item["smiles"]))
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
        layout, _ = _route_layout(descriptors, brief.get("layout"))
        input_keys = {ident: [key] for key, identifiers in wanted.items() for ident in identifiers}
        report["scheme"] = scheme_readback.inspect_scheme(
            target, descriptors, brief, input_keys, fragment_keys, preset=brief_style(brief)[0], house=house,
            arrow_yields=layout == "catalytic-cycle" or not _layout_rules(brief).yield_under_product)
    return report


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
    arrow solid|dashed|failed|reversible|resonance|retrosynthetic, ts_bracket? (a species id)}], optional layout
    (e.g. "catalytic-cycle"), max_width (points, default 504, the width of a double-column
    ACS page), wrap (how a route too wide for one row continues: "serpentine", the default,
    turns down with a vertical arrow so each intermediate is drawn once; "repeat" starts
    each row by redrawing the last product; "none" keeps one row) and steps_per_row, title and panel_label (a bold letter before the title, e.g. "a"), both drawn
    above the figure at its left edge; kind defaults to "scheme". style names a built-in style preset
    from ChemDraw's stock style sheets (default "acs1996"; others include "wiley", "rsc",
    "nature"; chemdraw://style-guide/{preset} lists its settings): the scheme is laid out at
    ACS geometry and then rescaled to the preset's bond length, and max_width is the width
    of the styled figure. A plain "acs1996" scheme also follows the ACS layout: each arrow is
    centred on its conditions with one bond length to spare at each end (2.5 bond lengths
    at least), structures are straightened before their shared scaffolds are aligned, and
    the yield goes under the step's first product, below its number (in a catalytic cycle
    it stays by the arrow); other presets and house styles keep their own layout. style may
    instead name a house style (`cdx.py styles` lists them): its drawing conventions
    (bold compound numbers, yield placement, stacked substrates,
    abbreviated groups, substrate and new-bond colours, bold arrows) are applied to the
    scheme and then its base preset; the report's style lists what was applied and skipped.
    Scope panels take the base preset, the compound-number face and colour, the house style's
    abbreviations and its measured geometry; mechanisms and catalytic cycles also
    take the house style's figure_types colours and arrow weights. The steps may
    form a linear route, a convergent route (arms that merge), one starting material with
    several products (divergent), or a closed catalytic-cycle (a loop of >= 3 steps or
    layout="catalytic-cycle"), in any order; the report names the layout used, and steps
    that fit none of these are refused. Species entries may also specify optional visual
    decorations: ring_fills ([{ring_index, color, style, inset}]), atom_halos ([{atoms,
    color, radius}]), or ts_bracket (true or {superscript, bracket_type, lip_size}) to
    wrap the species fragment in a [...] transition-state bracket with a top-right double
    dagger; a step's ts_bracket names the bracketed species id (true is refused). Atom and
    ring indices are RDKit indices of the species SMILES. A species may also be painted:
    color (hex) for the whole structure, atom_colors [{atoms [i...], color}] (a bond between
    two listed atoms takes the colour too) and bond_colors [{bonds [[i, j]...], color}];
    abbreviate lists groups to contract (e.g. ["OTf", "Bpin"]; it replaces the house style's
    list for that species, and [] keeps it unabbreviated); orientation flip_horizontal,
    flip_vertical or rotate_180 mirrors or turns the structure about its centre, wedges kept
    correct. A condition line may be text, a run {text, color?, bold?, italic?} or a list of
    runs that make one line, so a catalyst can be coloured or a reagent set in italics; the
    title and a species' caption (a line under its compound number) take the same forms. A
    species' box (true, or {color, fill, style solid|dashed, rounded}) frames the structure
    and the text under it, with an optional fill drawn behind it.
    Only the conditions in the brief are drawn; a
    step without any is reported, never filled in. Structures given as SMILES are used
    as they are; names go through the curated reagent table and, when the network is
    allowed, PubChem; a name that cannot be resolved stops the run. A species that gives
    both a name and a SMILES stops the run when the name resolves offline to a different
    structure. Pd(PPh3)4, Pd(dppf)Cl2, ferrocene, Grubbs II and Wilkinson's catalyst
    (by name or structure) are drawn as connected complexes, with donor bonds and eta-5
    ring attachments. Each step is checked for atom balance, counting reagents above the
    arrow that are species ids or resolvable names (a missing by-product is named, not
    drawn, and the report's balanced is false; checks_passed is about the drawing and does
    not depend on it), the layout is measured
    for overlaps, tiny text and width, and one automatic re-layout is tried if that
    fails; the report says what changed and what still fails. The saved file is read back
    and its structures compared with the brief. For schemes, cleanup_reaction defaults
    to true. ChemDraw's Clean Up Reaction is attempted for eligible layouts. Set
    cleanup_reaction to false to keep the generated layout. reaction_cleanup reports
    whether the native layout was applied and why the generated layout was kept.
    render=True also renders a PNG with
    ChemDraw and returns its path; without ChemDraw the report says native: not_run. The
    file is never written over an existing one: without output_path a fresh name is made
    in the temp directory, and an existing output_path is refused.

    kind "scope" draws a substrate-scope panel instead: species [{id, smiles or name,
    label?, group?, values {field: text}, color?, atom_colors?, bond_colors?, abbreviate?}],
    optional fields [{key, label?, unit?}] (default:
    the keys used in values), reaction {species, steps} (the general reaction above the
    compounds, as in a scheme; [*:1] is drawn R1), conditions, footnotes, title, width_mm and height_mm. The
    structures are packed onto as many editable pages as needed, grouped in first-seen
    order, each label and value bound to its structure; a missing value is drawn as a
    dash and listed in the notes. output_path is then a new folder (page-001.cdxml, ...;
    PNGs in png/ with render=True) and the report lists the pages.

    kind "mechanism" draws the structures of a mechanism with the curved arrows the brief
    lists: species [{id, smiles or name, label?}] and steps [{substrates, products, above?,
    below?, arrow?, moves [{from, to, electrons?}]}] drawn in the order given. A move runs
    from {species, atom} or {species, bond [i, j]} to the same kind of end, in species that
    are substrates of the step; atoms, and hydrogens written [H], are numbered from 0 in SMILES order (the report lists
    them) and electrons is 2 (full head, default) or 1 (half head). Nothing is inferred: a
    step without moves is refused, a two-electron arrow that starts on an atom without a lone
    pair or charge is drawn and flagged, and the arrows are checked for passing through
    another atom (one automatic re-layout). A step with one substrate and one product
    continues the same row with the intermediate drawn once; any other step starts a new
    row, with its substrates drawn again. show_atom_numbers=true prints the atom numbers on a
    draft so the moves can be checked.

    kind "molecule" (also "structures" or "structure_panel") draws a single molecule or a
    multi-structure grid without reaction arrows: species [{id?, smiles or name, label?,
    caption?, orientation?, ring_fills?, atom_halos?, ts_bracket?, box?, color?,
    atom_colors?, bond_colors?, abbreviate?}], optional columns (structures per row),
    numbering ("arabic", "roman", "letter", "plain_roman", "int_number", etc.),
    properties (true or ["formula", "mw", "exact_mass"]), max_width, title, panel_label
    and style, with the same grounding, house styles, structure_panel conventions, lint,
    semantic readback and optional native rendering as a scheme.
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
    if errors:
        return _failure(errors)
    smiles = {g["id"]: g["smiles"] for g in grounded}

    balance, warnings, notes = _check_balance(brief, smiles)
    for number, step in enumerate(brief["steps"], 1):
        if not _as_list(step.get("above")) and not _as_list(step.get("below")):
            notes.append(f"step {number} has no conditions; none are drawn.")
    used = {i for step in brief["steps"] for side in ("substrates", "products") for i in _as_list(step[side])}
    for item in grounded:
        if item["id"] not in used:
            notes.append(f"species {item['id']} is not used in any step, so it is not drawn.")

    max_width = float(brief.get("max_width") or DEFAULT_MAX_WIDTH)
    gap_scale = 1.0
    try:
        house = brief_house(brief)
        highlight = figure_house.add_highlight_fills(brief, grounded, house)
        card_groups = house.convention("abbreviate_groups") or () if house else ()
        drawn_brief = with_usual_labels(brief, grounded, card_groups)
        cdxml, issues, house_record = _draw(drawn_brief, grounded, max_width, gap_scale, max_width)
        relayout = None
        if issues:
            first_issues = issues
            new_width, new_gap, changed, line_chars = _relayout(issues, max_width, gap_scale,
                                                                _longest_line(brief))
            labels = groups_as_labels(brief, grounded, issues, cdxml, card_groups)
            if labels:
                drawn_brief = with_labels(drawn_brief, labels)
                changed.append(labels_change(labels))
            if changed:
                cdxml, issues, house_record = _draw(drawn_brief, grounded, new_width, new_gap, max_width, line_chars)
                relayout = {"changed": changed, "first_issues": first_issues}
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
        notes.append(f"The initial layout was retained. Native reaction cleanup: {cleanup['reason']}")
    warnings.extend(house_record["warnings"])
    for issue in issues:
        warnings.append(f"Layout check: {issue['message']}")
    readback = read_saved_scheme(target)
    preset_comparison = readback["scheme"]["geometry"]["preset_comparison"]
    if preset_comparison["differences"]:
        warnings.append(f"Saved document settings differ from the {preset_comparison['preset']} preset: "
                        + ", ".join(preset_comparison["differences"]) + ".")
    annotation_errors = [row["step"] for row in readback["scheme"]["steps"]
                         if "mismatch" in (row["conditions_status"], row["yield"]["status"])]
    if annotation_errors:
        warnings.append(f"Saved step annotations differ from the brief for steps {annotation_errors}.")
    unverified = [row["step"] for row in readback["scheme"]["steps"]
                  if row["yield"]["status"] == "unverified" or
                  (row["conditions_status"] == "unverified" and any(row["supplied_conditions"].values()))]
    if unverified:
        notes.append(f"Check conditions or yields manually for steps {unverified}: "
                     "their association with a saved arrow was not fully verified.")
    if readback["status"] != "matched":
        warnings.append(f"The saved file does not match the brief: missing {readback['missing']}, "
                        f"{readback['unexpected']} unexpected structure(s).")

    layout = _route_layout(_step_descriptors(brief), brief.get("layout"))[0]
    # Only a linear route promises one drawing per species; "repeat" redraws on purpose.
    repeated = (readback["redrawn"] if layout == "sequential" and brief.get("wrap", DEFAULT_WRAP) != "repeat"
                else [])
    if repeated:
        warnings.append(f"Species {repeated} are drawn more than once in a linear route; list each "
                        "intermediate once, as the product of one step and a substrate of the next.")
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
        "checks_passed": (not issues and not annotation_errors and not preset_comparison["differences"]
                          and readback["status"] == "matched" and not repeated
                          and readback["fragment_roundtrip"] == "preserved"),
        "notes": notes,
        "warnings": warnings,
    }
    return finish_figure(report, grounded, produced)
