"""Process-wide switch that keeps remote lookups and downloads on the machine.

Set ``CHEMDRAW_OFFLINE=1`` (or true/yes/on) for confidential or offline work: PubChem
lookups return nothing, nothing is installed or downloaded, and DECIMER uploads are
refused. Tool workers inherit the variable (``CHEMDRAW_*`` is forwarded).
"""

from __future__ import annotations

import os

OFFLINE_ENV = "CHEMDRAW_OFFLINE"


def network_allowed() -> bool:
    return os.environ.get(OFFLINE_ENV, "").strip().lower() not in ("1", "true", "yes", "on")


def require_network(what: str) -> None:
    """Raise when offline. Call it before every package installation and model download."""
    if not network_allowed():
        raise RuntimeError(offline_reason(what))


def offline_reason(what: str) -> str:
    return f"{what} skipped: {OFFLINE_ENV} is set, so nothing leaves this machine"
