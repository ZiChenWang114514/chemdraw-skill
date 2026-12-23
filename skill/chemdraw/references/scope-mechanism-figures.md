# 🔄 Scope panels, mechanisms and structure grids

Choose a brief for a [substrate-scope panel](#substrate-scope-panel), a [mechanism with explicit electron moves](#mechanism) or a [grid of structures](#standalone-molecules-and-structure-grids). These `draw_figure` briefs share species definitions, checks and reports with [reaction schemes](scheme-drawing.md). See [figure styles](figure-styles.md) for styling keys and [accepted keys](scheme-drawing.md#accepted-keys) for what each kind takes.

## <a id="substrate-scope-panel"></a>📊 Substrate-scope panel

`"kind": "scope"` draws many compounds with their labels and the numbers the user gave, packed onto as many editable pages as needed:

<!-- example: call draw_figure arg=brief output_path=scope.cdxml -->
```json
{
  "kind": "scope",
  "title": "Substrate scope",
  "reaction": {
    "species": [
      {"id": "s", "smiles": "[*:1]c1ccccc1C(=O)O", "label": "1"},
      {"id": "p", "smiles": "[*:1]c1ccccc1C(N)=O", "label": "3"}
    ],
    "steps": [{"substrates": ["s"], "products": ["p"], "above": ["As supplied by the user"]}]
  },
  "footnotes": ["^a Isolated yield."],
  "fields": [{"key": "yield", "label": "Yield"}, {"key": "ee", "label": "ee"}],
  "species": [
    {"id": "3a", "smiles": "Cc1ccc(cc1)C(=O)N", "label": "3a", "group": "para", "values": {"yield": "88%", "ee": "95%"}},
    {"id": "3b", "name": "benzamide", "smiles": "NC(=O)c1ccccc1", "label": "3b", "values": {"yield": "91%"}}
  ]
}
```

- A species may give a `name`, a `smiles` or both; when both are given and the name resolves, they must describe the same structure.

- `reaction` is the general reaction drawn above the compounds on the first page: `species` and `steps` as in a [scheme brief](scheme-drawing.md). `[*:1]` or `[1*]` is drawn R¹ and `*` is drawn R. Leave it out when the source gives none; `conditions` is then a line of text in its place. A general reaction wider than the page is scaled down to it, which a warning states; if its text would fall below 5 pt the panel is refused and the error names the `width_mm` it needs.
- Compounds stand on one grid for the whole page, their numbers and values centred under them on a common line; a structure wider than a column takes two. On a page too narrow for such a grid, compounds that fit side by side still share a row.
- A salt is one species: write its ions or parts in one SMILES (`C[N+](C)(C)C.[Br-]`).
- Text follows the [condition-line rules](scheme-drawing.md) and wraps between words. Mark a footnote with `88%^a` in the value and `^a ...` in `footnotes`.
- `fields` is optional; without it the keys used in `values` become the columns, in first-seen order. A `unit` is added after the value, so do not repeat it in the text.
- `group` makes a heading; groups and compounds keep first-seen order. A value you were not given is left out: the panel shows a dash, never zero, and the report names the compound.
- `width_mm` and `height_mm` set the page (default 180 x 240 mm); more compounds continue on further pages, labels and values staying with their structure.
- `output` is a new folder: `page-001.cdxml`, ... and, with `--render`, `png/page-001.png`, ... The report lists `pages`, `native.png_paths`, and the same `species`, `lint`, `readback`, `checks_passed`, `notes` and `warnings` as above, plus `checks.data_binding` (each label and value found next to its structure). Pages are packed from measured sizes; the one automatic second layout writes tangled phosphines or CF3 as labels (`lint.relayout`).
- Metal complexes, sandwiches and `geometry` work as in a [scheme](scheme-drawing.md).
- To change a panel after the user edits it in ChemDraw, use `publication_figure update` ([data-driven figures](data-driven-figures.md)).

## <a id="mechanism"></a>🔄 Mechanism

`"kind": "mechanism"` draws the structures of a mechanism and one curved arrow for every electron move you list. You decide which electrons move; the tool places the structures, turns each move into an arrow from the drawn coordinates and checks the result. It never works out a mechanism: a step without `moves` is refused.

<!-- example: call draw_figure arg=brief output_path=mechanism.cdxml -->
```json
{
  "kind": "mechanism",
  "species": [
    {"id": "ald", "smiles": "CC=O", "label": "1"},
    {"id": "hyd", "smiles": "[OH-]"},
    {"id": "alk", "smiles": "CC([O-])O", "label": "2"}
  ],
  "steps": [
    {"substrates": ["ald", "hyd"], "products": ["alk"], "above": ["H2O"],
     "moves": [
       {"from": {"species": "hyd", "atom": 0}, "to": {"species": "ald", "atom": 1}},
       {"from": {"species": "ald", "bond": [1, 2]}, "to": {"species": "ald", "atom": 2}}
     ]}
  ]
}
```

- Steps are drawn in the order given. A step with one substrate and one product continues the same row, the intermediate drawn once; any other step starts a new row and draws its substrates again (the report notes it). A row that would pass `max_width` wraps the same way.
- A move goes `from` / `to` an `atom` (a lone pair, a charge, a radical) or a `bond` `[i, j]` (a pi or sigma bond), in species that are substrates of that step. `electrons` is 2 (full head, the default) or 1 (half head). The step `arrow` may be `solid`, `reversible` or `resonance`; `above`, `below` and `yield` work as in schemes.
- When two molecules of one compound react (radical coupling, self-aldol, Claisen condensation), give the second its own id with the same `smiles` and list both ids. A move that names a species listed twice in the substrates is refused, because it could mean either copy.
- Pericyclic steps (cycloaddition, sigmatropic shift, ene reaction, cyclic proton transfer): when the listed two-electron moves close one ring of five to eight atoms through a bond that is being made, those atoms are drawn as that ring. A diene is then s-cis and faces its partner, a [3,3] system is folded, and partners stand without a plus sign. A ring compound keeps its shape, and a substrate whose tether does not fit round that ring is drawn unfolded. The drawing is flat; for a chair or an endo/exo view, or to set every position yourself, use the [mechanism operation with coordinates](scientific-workflows.md#mechanisms).
- Atoms are numbered from 0 in the order of the SMILES you gave. A hydrogen counts, and is drawn, only when it is written as an atom of its own: for a deprotonation or an E2 step write the proton that moves (`[H]CC(C)Br`) in the substrate and in the species that receives it, and point the arrow at it. An arrow to an atom that has no room for another bond is flagged with this hint. The report lists them per species (`species[].atoms`, for example `0 C, 1 C, 2 O`). Set `show_atom_numbers: true` to print them on a draft and check the moves by eye, then draw again without it.
- The report adds `moves` (what each arrow connects and its `checks`) and `arrows` (`crossings`, the bonds, labels and other arrows an arrow runs through, and `relayout` when one automatic retry changed the gaps and loop height). A two-electron arrow that starts on an atom with no lone pair or negative charge is drawn and flagged in `moves[].checks` and `warnings`. The same holds for an arrow that leaves C, N, O, F or H with more than a full shell, for example an enolate whose C=C arrow is missing. A warning also says when the arrows would join the heavy atoms differently from the products drawn; one-electron arrows and arrows that can be read in several ways are not compared. These warnings do not change `checks_passed`. Atom and charge balance is checked per step as for schemes.
- Limits: arrows are drawn as given; the electron count does not tell whether the mechanism is chemically right. An arrow that finds no free path fails `checks_passed`. Bonds between two wide labels, as in O-Mg-Br, are drawn longer so that they stay visible. Open the PNG before you use the figure.

## <a id="standalone-molecules-and-structure-grids"></a>📊 Standalone molecules and structure grids

`"kind": "molecule"` (also `"structures"` or `"structure_panel"`) draws one molecule or a multi-row grid of structures without reaction arrows, using the same grounding, styling, abbreviations, boxes, captions, decorations, lint checks, readback and optional native PNG rendering as schemes:

- From the CLI without writing a brief file: `cdx.py draw --name aspirin aspirin.cdxml --render`, or multiple entries such as `cdx.py draw --smiles "CCO" --name caffeine --number roman --properties --columns 2 --style sarpong_group panel.cdxml --render`.
- In a brief JSON: pass `"kind": "molecule"` (or `"structure_panel"`), `species` (`id` is optional and defaults to `s1`, `s2`, ... when omitted), optional `columns` (structures per row), `numbering` (`"arabic"`, `"roman"`, `"letter"`, `"bold_number"`, `"bold_roman"`, `"bold_letter"`, `"plain_roman"`, `"int_number"`, or `"none"` to leave numbers off, filling missing `label` values), `properties` (`true` for `"formula"` and `"mw"`, or a list from `["formula", "mw", "exact_mass"]` for species lacking a custom `caption`), `max_width`, `title`, `panel_label` and `style` (preset or house style). When the house style defines `structure_panel` conventions (`variation_color`, `highlight_fill`, `intermediate_label_style`), multi-structure panels highlight varied substituents against the shared core, tint ring interiors and auto-number unlabelled entries automatically.
