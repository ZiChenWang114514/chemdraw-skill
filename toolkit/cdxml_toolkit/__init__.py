"""cdxml-toolkit: Python toolkit for ChemDraw CDXML reaction scheme processing.

Provides tools for reading, writing, manipulating, and rendering ChemDraw CDXML
files. Includes reaction scheme layout, reagent classification, structure
alignment, and a declarative DSL for building schemes from YAML or text.

Core utilities are available without optional dependencies. RDKit, ChemDraw COM,
and other heavy dependencies are lazy-imported and only required when their
specific features are used.
"""

__version__ = "0.8.0"

# Core utilities, always available (stdlib + lxml only). Each is imported on first use, so a
# process that needs one tool does not load the reagent database and the network resolvers.
_EXPORTS = {
    "ACS_BOND_LENGTH": ".constants",
    "ACS_CHAIN_ANGLE": ".constants",
    "ACS_STYLE": ".constants",
    "parse_cdxml": ".cdxml_utils",
    "write_cdxml": ".cdxml_utils",
    "fragment_bbox": ".cdxml_utils",
    "build_formatted_s_xml": ".text_formatting",
    "get_reagent_db": ".resolve.reagent_db",
}

__all__ = ["__version__", *_EXPORTS]


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    value = getattr(import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted({*globals(), *_EXPORTS})
