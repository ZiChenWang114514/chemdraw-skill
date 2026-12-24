# 🔄 Scope panels, mechanisms and structure grids

Choose a brief for a [substrate-scope panel](#substrate-scope-panel), a [mechanism with explicit electron moves](#mechanism), a [catalytic cycle](#catalytic-cycles) or a [grid of structures](#standalone-molecules-and-structure-grids). These `draw_figure` briefs share species definitions, checks and reports with [reaction schemes](scheme-drawing.md). See [figure styles](figure-styles.md) for styling keys and [accepted keys](scheme-drawing.md#accepted-keys) for what each kind takes.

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
- Pericyclic steps (cycloaddition, sigmatropic shift, ene reaction, cyclic proton transfer): when the listed two-electron moves close one ring of five to eight atoms through a bond that is being made, those atoms are drawn as that ring. A diene is then s-cis and faces its partner, a [3,3] system is folded, and partners stand without a plus sign. A ring compound keeps its shape, and a substrate whose tether does not fit round that ring is drawn unfolded, which a warning states. This drawing is flat; for a chair, a boat or an endo/exo view add a [transition state](#transition-states), and to set every position yourself use the [mechanism operation with coordinates](scientific-workflows.md#mechanisms).
- Atoms are numbered from 0 in the order of the SMILES you gave. A hydrogen counts, and is drawn, only when it is written as an atom of its own: for a deprotonation or an E2 step write the proton that moves (`[H]CC(C)Br`) in the substrate and in the species that receives it, and point the arrow at it. An arrow to an atom that has no room for another bond is flagged with this hint. The report lists them per species (`species[].atoms`, for example `0 C, 1 C, 2 O`). Set `show_atom_numbers: true` to print them on a draft and check the moves by eye, then draw again without it.
- The report adds `moves` (what each arrow connects and its `checks`) and `arrows` (`crossings`, the bonds, labels and other arrows an arrow runs through, and `relayout` when one automatic retry changed the gaps and loop height). A two-electron arrow that starts on an atom with no lone pair or negative charge is drawn and flagged in `moves[].checks` and `warnings`. The same holds for an arrow that leaves C, N, O, F or H with more than a full shell, for example an enolate whose C=C arrow is missing. A warning also says when the arrows would join the heavy atoms differently from the products drawn; one-electron arrows and arrows that can be read in several ways are not compared. These warnings do not change `checks_passed`. Atom and charge balance is checked per step as for schemes.
- Limits: arrows are drawn as given; the electron count does not tell whether the mechanism is chemically right. An arrow that finds no free path fails `checks_passed`. Bonds between two wide labels, as in O-Mg-Br, are drawn longer so that they stay visible. Open the PNG before you use the figure.

### <a id="transition-states"></a>Chair, boat and endo/exo transition states

A step with `transition_state` is drawn as substrates, six-membered transition state in a double-dagger bracket, products. It covers Zimmerman-Traxler aldols, allylation and crotylation, Claisen, Ireland-Claisen, Johnson, Cope and ene reactions (`"shape": "chair"` or `"boat"`) and Diels-Alder reactions (`"endo"` or `"exo"`).

<!-- example: call draw_figure arg=brief output_path=aldol-chair.cdxml -->
```json
{
  "kind": "mechanism",
  "species": [
    {"id": "enolate", "smiles": "CB(C)O/C(CC)=C\\C"},
    {"id": "ald", "smiles": "O=Cc1ccccc1"},
    {"id": "syn", "smiles": "CCC(=O)[C@H](C)[C@@H](OB(C)C)c1ccccc1"}
  ],
  "steps": [
    {"substrates": ["enolate", "ald"], "products": ["syn"],
     "transition_state": {
       "shape": "chair",
       "ring": [["enolate", 1], ["enolate", 3], ["enolate", 4], ["enolate", 7], ["ald", 1], ["ald", 0]]
     }}
  ]
}
```

<!-- example: call draw_figure arg=brief output_path=endo.cdxml -->
```json
{
  "kind": "mechanism",
  "species": [
    {"id": "d", "smiles": "C1[CH:1]=[CH:2][CH:3]=[CH:4]1"},
    {"id": "e", "smiles": "O=C1[CH:5]=[CH:6]C(=O)O1"},
    {"id": "p", "smiles": "C1[C@@H]2C=C[C@H]1[C@@H]3[C@H]2C(=O)OC3=O"}
  ],
  "steps": [
    {"substrates": ["d", "e"], "products": ["p"],
     "transition_state": {"shape": "endo", "ring": [1, 2, 3, 4, 5, 6], "label": "endo"}}
  ]
}
```

- `ring` lists the six reacting atoms in the order in which they are joined, as `[species, atom number]` or as map numbers from the SMILES. A side of the ring that is no bond in the substrates is a bond being made; the bonds that break follow from it. A metal, boron or silicon in the ring counts as one of the six; a hydrogen that moves (ene reaction, xanthate elimination, decarboxylation of a beta-keto acid, Meerwein-Ponndorf-Verley reduction) is one of the six and is written out (`[H]CC=C`). Leave `ring` out when the step has `moves` that close the ring.
- With `moves`, the curved arrows are drawn in the transition state; `"arrows": false` leaves them out. Bonds being made and broken are dashed. `"bracket": false` drops the bracket, `label` writes a line under it, and `"show_substrates": false` starts the row with the transition state.
- The substituents go axial or equatorial (in a Diels-Alder reaction endo or exo) as the double bonds of the substrates and the configuration of the product require; what is still free is placed with the fewest groups axial. To fix a place yourself, list atoms under `axial`, `equatorial`, `endo` or `exo`: the first atom of the substituent, or the ring atom that carries only one. `endo` and `exo` as a shape refer to the strongest acceptor of the dienophile.
- Write the enolate or alkene geometry in the SMILES (`/C=C/`); without it one is picked, a warning says so and `checks_passed` is false. An N-H imine and a carbonyl oxygen on a metal need none. Write the product with its configuration to have it checked. Without configuration the drawing is made and a warning gives the stereoisomer it leads to.
- The report entry `transition_states` lists `positions`, `product_drawn` (the product computed from the positions of the atoms in the saved file and their depth), `product_check` and, for two new neighbouring centres on an open chain, `relation` (`syn` or `anti` in the zigzag form). A product that this shape cannot give is refused with the reason; one that is only possible with the larger groups axial is drawn with a warning. A Z enolate gives syn and an E enolate anti through the chair, the boat the reverse.
- The product may be drawn before or after work-up: a metal, boron or silicon on oxygen or nitrogen is not compared. A tautomer, such as the phenol after an aromatic Claisen rearrangement, is accepted. Any other compound than the one the ring gives, an oxidised one included, makes `checks_passed` false.
- Ph, Me, *t*Bu, CO2Me and other small groups are written as labels; write large ones as `[1*]`, `[2*]`. A crowded Diels-Alder complex is drawn with diene and dienophile further apart; a drawing that stays crowded from every side is reported in `warnings`; a tether that does not reach round the shape is refused.
- Only six-membered rings take a shape. Which conformation is preferred is your decision; the tool does not compute energies.

## <a id="catalytic-cycles"></a>🔄 Catalytic cycles

A cycle is a [scheme brief](scheme-drawing.md) whose steps close a loop: the last step gives back the species the first one starts from, under the same id. `"layout": "catalytic-cycle"` asks for it; a loop of three or more steps is drawn as a cycle without it. The steps may be listed in any order. Two cycles that share a reaction:

<!-- example: call draw_figure arg=brief output_path=coupled-cycles.cdxml -->
```json
{
  "layout": "catalytic-cycle",
  "species": [
    {"id": "pd0", "smiles": "[Pd]", "label": "Pd(0)"},
    {"id": "oa", "smiles": "I[Pd]c1ccccc1"},
    {"id": "tm", "smiles": "CC(C)(C)C#C[Pd]c1ccccc1"},
    {"id": "cui", "smiles": "[Cu]I"},
    {"id": "cua", "smiles": "CC(C)(C)C#C[Cu]"},
    {"id": "ari", "smiles": "Ic1ccccc1"},
    {"id": "alkyne", "smiles": "CC(C)(C)C#C"},
    {"id": "prod", "smiles": "CC(C)(C)C#Cc1ccccc1", "label": "3"},
    {"id": "pre", "smiles": "CC(=O)O[Pd]OC(C)=O"}
  ],
  "steps": [
    {"substrates": ["pd0", "ari"], "products": ["oa"], "above": ["oxidative addition"]},
    {"substrates": ["oa", "cua"], "products": ["tm", "cui"], "above": ["transmetalation"]},
    {"substrates": ["tm"], "products": ["pd0", "prod"], "above": ["reductive elimination"]},
    {"substrates": ["cui", "alkyne"], "products": ["cua"], "above": ["Et3N"]},
    {"substrates": ["pre"], "products": ["pd0"], "above": ["PPh3"]}
  ]
}
```

Write every reaction once, with all its species; which steps form circles, chains and shortcuts follows from the ids they share.

| You write | It is drawn as |
|---|---|
| Other substrates and products of a step | Species outside its arc: a substrate comes in on a plain line, a product leaves on an arrow |
| One step that turns over two catalysts (`oa + cua > tm + cui`; Ni(I) + Ir(II) > Ni(0) + Ir(III); Pd(0) + CuCl2 > PdCl2 + CuCl) | Two circles that touch at that reaction, their arcs running the same way. A third cycle can follow in the same manner (Pd, quinone, cobalt) |
| Two loops through one species (Rh-H in two hydroformylation cycles) | Two circles that meet at that species, drawn once; a step from one circle to the other is an arrow between them |
| A product of one cycle that is a substrate in another | Two circles with that species between them, drawn once and joined to both; where there is no room it is drawn at each arc |
| Steps that lead to or from a species of the cycle, one or several (`a > b`, `b > pd0`) | A row or column of straight arrows outside the circle, each in its own `arrow` style (`reversible` for an equilibrium) |
| Steps that prepare a species that enters, or go on from one that leaves | A row that is joined to that species beside its arc |
| A step between two species of the cycle | A chord, or a bow where the straight line would meet something |
| Steps between two species of the cycle through others | A path outside the circle, or across it. The longest loop is the circle and the shorter way the path |

- A proton, water, halide or ligand may enter or leave in any number of steps under one id; it is drawn at each arc. A circle follows one catalyst: where the species hold a metal such as Rh or Pd, a loop whose species all hold it goes before a longer one that runs on through a reagent (CH3I in the Monsanto process enters the rhodium circle and is made in the HI circle). If several sets of species could still stand on the circle, those that take part in the fewest steps do, then those listed first in `substrates` and `products`.
- Steps that do not close are refused, and the message names the step where the loop breaks. So is a step that shares no id with the rest.
- There is no radius option: a circle grows until its species, conditions and side species fit. A cycle wider than `max_width` is turned, coupled cycles are placed one above the other, and circles are stretched into upright ellipses. If that is not enough, ligands and end groups such as PPh3, Boc and Ph are written as labels, which `lint.relayout` states; `"abbreviate": []` on a species keeps its groups drawn out. A cycle that is still too wide fails `checks_passed`, and the warning gives the `max_width` it needs and its widest structures.
- `readback.scheme.steps[].drawn_step` is read from the positions alone: each arrow must start and end at the species of its step, and each joining line must reach the right one. `unexpected_arrows` lists arrows that show a reaction the brief does not have. Either fails `checks_passed`.
- `above` and `below` take text; a structure at an arc is a substrate or product of its step.

## <a id="standalone-molecules-and-structure-grids"></a>📊 Standalone molecules and structure grids

`"kind": "molecule"` (also `"structures"` or `"structure_panel"`) draws one molecule or a multi-row grid of structures without reaction arrows, using the same grounding, styling, abbreviations, boxes, captions, decorations, lint checks, readback and optional native PNG rendering as schemes:

- From the CLI without writing a brief file: `cdx.py draw --name aspirin aspirin.cdxml --render`, or multiple entries such as `cdx.py draw --smiles "CCO" --name caffeine --number roman --properties --columns 2 --style sarpong_group panel.cdxml --render`.
- In a brief JSON: pass `"kind": "molecule"` (or `"structure_panel"`), `species` (`id` is optional and defaults to `s1`, `s2`, ... when omitted), optional `columns` (structures per row), `numbering` (`"arabic"`, `"roman"`, `"letter"`, `"bold_number"`, `"bold_roman"`, `"bold_letter"`, `"plain_roman"`, `"int_number"`, or `"none"` to leave numbers off, filling missing `label` values), `properties` (`true` for `"formula"` and `"mw"`, or a list from `["formula", "mw", "exact_mass"]` for species lacking a custom `caption`), `max_width`, `title`, `panel_label` and `style` (preset or house style). When the house style defines `structure_panel` conventions (`variation_color`, `highlight_fill`, `intermediate_label_style`), multi-structure panels highlight varied substituents against the shared core, tint ring interiors and auto-number unlabelled entries automatically.
