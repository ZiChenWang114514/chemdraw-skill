"""Perception — reading and understanding reaction schemes.

Everything about extracting semantic meaning from CDXML: which fragments are
reactants vs products vs reagents, what the arrows connect, what the text
labels mean.
"""

from .._lazy_exports import lazy_exports

_EXPORTS = {
    "read_scheme": ".scheme_reader",
    "SchemeDescription": ".scheme_reader",
    "parse_reaction": ".reaction_parser",
    "ReactionDescriptor": ".reaction_parser",
    "reaction_summary": ".reaction_parser",
    "segment_scheme": ".scheme_segmenter",
    "classify_scheme_complexity": ".scheme_segmenter",
}

__all__ = list(_EXPORTS)
__getattr__, __dir__ = lazy_exports(__name__, _EXPORTS)
