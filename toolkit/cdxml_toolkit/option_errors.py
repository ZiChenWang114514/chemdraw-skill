"""One wording for rejected keys, so every tool tells the caller what it does accept."""
from __future__ import annotations

from collections.abc import Iterable


def unknown_keys_error(given: Iterable[str], allowed: Iterable[str], what: str = "options") -> ValueError:
    """``Unknown options: [...]; accepted: [...]``; raise the returned error."""
    allowed = sorted(set(allowed))
    unknown = sorted(set(given) - set(allowed))
    return ValueError(f"Unknown {what}: {unknown}; accepted: {allowed or 'none'}")
