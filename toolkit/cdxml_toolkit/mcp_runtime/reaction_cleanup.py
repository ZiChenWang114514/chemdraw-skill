"""Native cleanup of a newly generated single-step reaction, before publication."""
from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree as ET

from ..runtime_support.native_reaction_cleanup import clean_reaction_native
from . import figure_house, figure_lint
from .reaction_cleanup_validation import validate_reaction_cleanup


def _skip_reason(brief, house):
    if not brief.get("cleanup_reaction", True):
        return "Disabled in the drawing brief."
    if len(brief["steps"]) != 1:
        return "The layout contains multiple steps."
    step = brief["steps"][0]
    if any(figure_house.arrow_content(brief, step, side)[0] for side in ("above", "below")):
        return "A reagent is drawn as a structure at the arrow."
    if step.get("arrow", "solid") != "solid" or step.get("ts_bracket"):
        return "The step uses a specialized arrow or a transition-state bracket."
    if house or brief.get("layout") in ("cycle", "catalytic-cycle"):
        return "The requested layout follows its own placement rules."
    authored = {"orientation", "box", "template", "ts_bracket", "repeat_unit", "ring_fills", "atom_halos",
                *figure_house.SPECIES_STYLE_KEYS}
    if any(authored.intersection(species) or "Sg:" in str(species.get("smiles")) for species in brief["species"]):
        return "The brief specifies a species depiction to preserve."
    return None


def apply_to_staged_drawing(
    stage: Path, brief: dict, house, max_width: float, preset: str, read_brief: Callable[[Path], dict],
) -> dict:
    """Replace only the unpublished stage and only after saved-file and layout checks."""
    reason = _skip_reason(brief, house)
    if reason:
        return {"status": "skipped", "reason": reason}
    if ET.parse(stage).find(".//step[@ReactionStepAtomMap]") is not None:
        return {"status": "skipped", "reason": "The reaction specifies atom-to-atom correspondences."}
    with tempfile.TemporaryDirectory(prefix="reaction-", dir=stage.parent) as scratch:
        source = Path(scratch) / "input.cdxml"
        candidate = Path(scratch) / "cleaned.cdxml"
        shutil.copyfile(stage, source)
        try:
            native = clean_reaction_native(source, candidate)
        except Exception as exc:
            code = getattr(exc, "error_code", None)
            status = "unavailable" if code in ("native_cleanup_unavailable", "chemdraw_in_use") else "failed"
            return {"status": status, "reason": str(exc), "error_code": code or "native_cleanup_failed"}
        details = {key: native[key] for key in ("backend", "command", "native_command_executed") if key in native}
        if not details.get("native_command_executed"):
            return {**details, "status": "failed", "reason": "ChemDraw did not confirm the cleanup command."}
        try:
            validation = validate_reaction_cleanup(stage, candidate, preset=preset)
            if not validation["ok"]:
                return {**details, "status": "rejected", "reason": ", ".join(validation["reasons"]),
                        "validation": validation}
            issues = figure_lint.lint_cdxml(candidate.read_text(encoding="utf-8-sig"), max_width=max_width)
            if issues:
                return {**details, "status": "rejected", "reason": "The cleaned drawing failed layout checks.",
                        "validation": validation, "layout_issues": issues}
            saved = read_brief(candidate)
            scheme = saved["scheme"]
            verified_statuses = {"verified", "not_supplied"}
            annotations_match = all(row["conditions_status"] in verified_statuses
                                    and row["yield"]["status"] in verified_statuses for row in scheme["steps"])
            if (saved["status"] != "matched" or saved["metal_connectivity"] or not annotations_match
                    or saved["labels_missing"] or saved["fragment_roundtrip"] != "preserved" or scheme["geometry"]["preset_comparison"]["differences"]):
                return {**details, "status": "rejected", "reason": "The saved result could not be verified against the drawing brief.",
                        "validation": validation, "brief_readback": saved}
            candidate.replace(stage)
        except Exception as exc:
            return {**details, "status": "rejected", "reason": f"Could not verify the cleaned drawing: {exc}"}
        return {**details, "status": "applied", "validation": validation}
