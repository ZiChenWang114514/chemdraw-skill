# 🧩 Interface Catalog

Look up the native interface that owns an object or operation. Start with the [Skill’s task index](../SKILL.md) for a routine drawing or editing task. For lower-level work, jump to [CDXML object editing](#inspect-or-edit-cdxml-objects) or [ChemDraw COM automation](#drive-chemdraw-through-com).

| Need | Authority |
| --- | --- |
| Exact live tool names and parameters | `cdx.py sig TOOL` (all names: `cdx.py tools`); full table in [mcp-signatures.md](mcp-signatures.md): look up, do not read whole |
| Runtime, installation, failures, and which of two tools to take | [operations.md](operations.md) |
| Python modules and their public symbols (repository only) | `toolkit/docs/public-inventory.md`, then one shard |
| ChemScript SDK types and members | [interface-chemscript.md](interface-chemscript.md), then `cdx.py catalog chemscript TYPE` |
| ChemDraw COM objects (`Application`, `Document`, `Objects`, ...) | [interface-com.md](interface-com.md), then `cdx.py catalog com TYPE` |
| CDXML elements, attributes and their evidence | [interface-cdxml-model.md](interface-cdxml-model.md), then `cdx.py catalog cdxml ELEMENT` |
| ChemDraw menu commands and their command ids | [interface-menu.md](interface-menu.md) |
| Query these catalogs without opening a page | `chemdraw_inventory(layer, query, tier)` |
| Read or edit a CDXML element generically | `chemdraw_object` ([below](#inspect-or-edit-cdxml-objects)) |
| Drive ChemDraw COM objects directly | `chemdraw_com_call` ([below](#drive-chemdraw-through-com)) |
| A working program for a generic tool, already run and checked | [recipes-chemdraw.md](recipes-chemdraw.md) |

The `interface-*` pages and the recipes are generated (`cdx.py sync`) from what the installed ChemDraw reports about itself. Every row carries a tier: T1 has a dedicated tool, T2 has a recipe that was run, T3 is documented only. Do not call a T3 member as if it were verified; state that it is untested.

## <a id="inspect-or-edit-cdxml-objects"></a>✅ Inspect or edit CDXML objects

For any object other than the molecules and schemes the drawing tools produce (text, shapes, tables, bioshapes, plasmid maps, annotations, chemical properties), or to change one attribute of an existing file:

1. Find the element in [interface-cdxml-model.md](interface-cdxml-model.md) (or `chemdraw_inventory(layer="cdxml", query=...)`); the page lists the attributes seen in real ChemDraw documents.
2. `chemdraw_object(op="list", input_path=...)` counts elements by tag; add a `selector` such as `fragment > n[Element=8]` to describe matches, and `get` for full attributes.
3. `set`, `add` and `delete` write a new CDXML (never the input) and keep every element, attribute and comment they do not touch, in order. Use `dry_run` first on a large selector. An attribute the catalog does not list is refused unless `allow_unknown` is set; delete refuses an object that a bond, bracket or graphic still points at.
4. The result is a structural edit. ChemDraw draws an atom's saved label text as it is, so changing `Charge`, `Element` or `NumHydrogens` on a labelled atom does not change what is drawn (the result warns about it); edit the label's `s` text as well. Render the result with `render_to_png`, look at the image, and compare molecules with `compare_molecules` when atoms or bonds changed.

## <a id="drive-chemdraw-through-com"></a>🧰 Drive ChemDraw through COM

For a ChemDraw object or measurement no dedicated tool covers (document or selection formula and masses, atom and bond properties, ChemDraw's own Clean Up), and only on Windows with ChemDraw installed (`chemdraw_com_call` does not exist on macOS):

1. Find the member in [interface-com.md](interface-com.md) (or `chemdraw_inventory(layer="com", query=...)`). Start from a T2 member's recipe in [recipes-chemdraw.md](recipes-chemdraw.md); a T3 member is reachable but untested, so say so in the answer.
2. `chemdraw_com_call(program=[...])` takes steps `get`, `set`, `call`, `iterate` and `release` on the root alias `app`; `as` names an object result so later steps can use it, and constants are written `{"constant": "kCDFormatPNG"}`. Every member is checked against the catalog before ChemDraw starts.
3. Opening or saving a file needs `allow_file_io`; replacing an existing file also needs `allow_overwrite`. Documents the program opens are closed unsaved and ChemDraw is quit afterwards if the tool started it. Printing, the clipboard, menu commands, preference changes and `Quit` are refused.
4. Values are ChemDraw's own, read from the whole document or collection the program names; check them against the molecule you expect. Render a saved result with `render_to_png` and look at it before reporting a change.
