"""Render — declarative text-based reaction scheme renderer.

Build publication-ready CDXML reaction schemes from YAML or compact text.
The LLM specifies semantic content (structures, roles, conditions);
the deterministic renderer handles all spatial layout.

Supported layouts: linear, sequential, serpentine, convergent, divergent, branched, stacked-rows, catalytic-cycle.
Supported annotations: run arrows, dashed/failed arrows, compound labels,
letter conditions.

No ChemDraw COM needed — uses RDKit for 2D coordinate generation.
"""

from .._lazy_exports import lazy_exports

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
__getattr__, __dir__ = lazy_exports(__name__, _EXPORTS)
