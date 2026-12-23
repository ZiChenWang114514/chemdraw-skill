"""Checks every `draw_figure` brief shares: its keys, its style and its species list.

Each kind (scheme, molecule, scope, mechanism) adds its own checks; the ones here are
written once so the four kinds accept and reject the same things with the same words.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable, Collection
from typing import Any

from ..publication.house_styles import resolve_style


# What callers often write for a step, and the key that draws it.
KEY_HINTS = {
    **dict.fromkeys(("conditions", "reagents", "reagent", "catalyst", "solvent", "temperature", "time"),
                    "above' or 'below"),
    "reactants": "substrates",
}


def unknown_keys_error(where: str, entry: dict, allowed: Collection[str]) -> list[str]:
    """One line naming the keys of ``entry`` that are not accepted, the likely ones and all accepted ones."""
    unknown = sorted(map(str, set(entry) - set(allowed)))
    if not unknown:
        return []
    hints = []
    for key in unknown:
        near = difflib.get_close_matches(key, allowed, n=1, cutoff=0.7)
        hint = KEY_HINTS.get(key) if "above" in allowed and key in KEY_HINTS else (near[0] if near else None)
        if hint:
            hints.append(f"write {key!r} as '{hint}'")
    return [f"{where}: unknown keys {unknown}" + (f" ({'; '.join(hints)})" if hints else "")
            + f"; accepted keys: {sorted(allowed)}."]


def unknown_brief_keys_error(brief: dict, allowed: set[str], default_kind: str) -> str | None:
    """Name the brief's kind and the accepted keys, so a brief sent to the wrong entry point says so."""
    unknown = sorted(set(brief) - allowed)
    if not unknown:
        return None
    kind = brief.get("kind", default_kind)
    return f"Unknown brief keys for kind {kind!r}: {unknown}; accepted keys: {sorted(allowed)}"


def style_preset_error(style: Any) -> str | None:
    """Error text for a brief ``style`` that is neither a built-in preset nor a house style, else None."""
    if style is None:
        return None
    try:
        resolve_style(str(style))
    except ValueError as exc:
        return f"style: {exc}."
    return None


def header_errors(brief: dict, allowed: set[str], kind: str) -> list[str]:
    """Unknown top-level keys and an unknown style."""
    return [error for error in (unknown_brief_keys_error(brief, allowed, kind),
                                style_preset_error(brief.get("style"))) if error]


def max_width_errors(brief: dict) -> list[str]:
    width = brief.get("max_width")
    if width is None or (isinstance(width, (int, float)) and not isinstance(width, bool) and width > 0):
        return []
    return ["max_width must be a positive number of points."]


def species_errors(species: Any, keys: set[str],
                   each: Callable[[dict, str], list[str]] | None = None) -> tuple[list[str], set[str]]:
    """Errors of a species list and the ids it declares.

    Every entry needs an id that is not used twice, only keys from ``keys``, and a smiles
    or a name; ``each(entry, id)`` adds what one kind checks further. The caller reports a
    missing or empty list in its own words.
    """
    errors: list[str] = []
    ids: set[str] = set()
    for entry in species if isinstance(species, list) else []:
        if not isinstance(entry, dict) or not str(entry.get("id") or "").strip():
            errors.append("Every species needs an id.")
            continue
        ident = str(entry["id"])
        if ident in ids:
            errors.append(f"Species {ident}: duplicate id.")
        ids.add(ident)
        errors += unknown_keys_error(f"Species {ident}", entry, keys)
        if not entry.get("smiles") and not entry.get("name"):
            errors.append(f"Species {ident} needs a smiles or a name.")
        if each is not None:
            errors += each(entry, ident)
    return errors, ids
