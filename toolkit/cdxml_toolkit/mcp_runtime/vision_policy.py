"""Choose how structure images are read from one capability switch, CHEMDRAW_VISION."""
import os

IMAGE_TOOLS = frozenset({"extract_structures_from_image", "extract_structures_via_decimer_api"})
ROUTES = ("assisted", "native")
DEFAULT = "native"


def route() -> dict:
    """`native` (also when unset): the calling model reads images itself and no recognizer runs.
    `assisted`: the DECIMER readers are available; the remote one still needs upload approval."""
    raw = os.getenv("CHEMDRAW_VISION", "").strip()
    value = raw.lower()
    if value in ROUTES:
        return {"route": value, "source": "CHEMDRAW_VISION"}
    result = {"route": DEFAULT, "source": "default"}
    if raw:
        result["invalid_value"] = raw
        result["expected"] = list(ROUTES)
    return result
