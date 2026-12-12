"""Choose image assistance from the active model's provenance, never the host locale."""
from datetime import date
import os
import re

IMAGE_TOOLS = frozenset({"recognize_structure", "extract_structures_from_document",
                         "extract_structures_from_image", "extract_structures_via_decimer_api"})
CUTOFF = date(2026, 9, 1)


def route() -> dict:
    origin = os.getenv("CHEMDRAW_MODEL_ORIGIN", "").strip().upper()
    raw = os.getenv("CHEMDRAW_MODEL_RELEASE", "").strip()
    try:
        released = date.fromisoformat(raw) if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw) else None
    except ValueError:
        released = None
    domestic = origin in {"CN", "CHN", "CHINA", "\u4e2d\u56fd"}
    early = released is not None and released < CUTOFF
    missing = []
    if not domestic and not early:
        if not re.fullmatch("[A-Z]{2}", origin) or origin in {"XX", "ZZ"}:
            missing.append("CHEMDRAW_MODEL_ORIGIN")
        if released is None:
            missing.append("CHEMDRAW_MODEL_RELEASE")
    return {"route": "ocsr_assisted" if domestic or early else "native",
            "reason": "origin_cn" if domestic else "before_cutoff" if early else
                      "metadata_incomplete" if missing else "current_non_cn",
            "cutoff": CUTOFF.isoformat(), "missing_or_invalid": missing}
