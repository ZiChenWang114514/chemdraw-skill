"""Render — declarative text-based reaction scheme renderer.

Build publication-ready CDXML reaction schemes from YAML or compact text.
The LLM specifies semantic content (structures, roles, conditions);
the deterministic renderer handles all spatial layout.

Supported layouts: linear, sequential, serpentine, divergent, stacked-rows.
Supported annotations: run arrows, dashed/failed arrows, compound labels,
letter conditions.

No ChemDraw COM needed — uses RDKit for 2D coordinate generation.
"""

# Imported on first use: the schema alone needs neither RDKit nor numpy, and the server reads it at start.
_EXPORTS = {
    "SchemeDescriptor": ".schema",
    "StepDescriptor": ".schema",
    "StructureRef": ".schema",
    "ArrowContent": ".schema",
    "render": ".renderer",
    "render_to_file": ".renderer",
    "parse_yaml": ".parser",
    "parse_compact_file": ".compact_parser",
}

__all__ = list(_EXPORTS)


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    value = getattr(import_module(module, __name__), name)
    globals()[name] = value
    return value
