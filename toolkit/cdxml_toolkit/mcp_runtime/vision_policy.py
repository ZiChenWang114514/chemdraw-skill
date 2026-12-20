"""Choose how structure images are read from one capability switch, CHEMDRAW_VISION."""
import os

IMAGE_TOOLS = frozenset({"recognize_structure", "extract_structures_from_document",
                         "extract_structures_from_image", "extract_structures_via_decimer_api"})
ROUTES = ("assisted", "native")
DEFAULT = "native"


def route() -> dict:
    """`native` (also when unset): the calling model reads images itself and no recognizer runs.
    `assisted`: OCSR engines are available; remote ones still need upload approval."""
    raw = os.getenv("CHEMDRAW_VISION", "").strip()
    value = raw.lower()
    if value in ROUTES:
        return {"route": value, "source": "CHEMDRAW_VISION"}
    result = {"route": DEFAULT, "source": "default"}
    if raw:
        result["invalid_value"] = raw
        result["expected"] = list(ROUTES)
    return result
