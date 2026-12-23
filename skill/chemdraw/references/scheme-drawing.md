# ⚗️ Reaction schemes

Use a [drawing brief](#one-call-draw_figure) for a new reaction or multi-step route with known structures, conditions and yields. For an existing drawing, [inspect or clean the scheme](#a-scheme-file-that-already-exists) or [change one group](#change-one-group-in-a-scheme-that-exists). For a source image, start with [image reconstruction](image-visual-review.md).

## <a id="which-tool"></a>🧰 Which tool

| Need | Use |
| --- | --- |
| A molecule, structure grid, reaction, route, substrate-scope panel or mechanism from a request, drawn and checked in one call | `draw_figure` / `cdx.py draw` (next sections) |
| Reactants, reagents, products, conditions and yields laid out by hand-written compact text | `render_scheme` (below) |
| Exam or lecture drawing with abbreviations (C10H21), Chinese notes, boxed compound codes, hand-placed objects | [ACS 1996 drawings](acs1996-drawings.md), `cdx.py build` |
| Exact coordinates, hand-placed curved arrows, grids | [Figure manifest](publication-figures.md), `compose_chemical_figure` |
| Many compounds already in a CSV/XLSX table (scope, SAR), or an edit of such a figure | [Data-driven figures](data-driven-figures.md) |

## <a id="one-call-draw_figure"></a>▶️ One call: draw_figure

For simple reactions or multi-step schemes without writing a JSON file, pass `--reaction` directly (repeatable for multi-step linear/convergent/divergent routes):

<!-- example: commands -->
```bash
cdx.py draw --reaction "CC(=O)O.CCO>O=S(=O)(O)O>CCOC(C)=O" --below "rt, 2 h" --yield "85%" rxn.cdxml --render
cdx.py draw --compact scheme.dsl scheme.cdxml --render   # Compact Scheme DSL via render_scheme
```

New single-step reactions with a solid forward arrow use ChemDraw’s **Structure → Clean Up Reaction** on a temporary copy when the desktop application is available. This also applies to an ordinary JSON scheme brief. On macOS cleanup runs in a separate ChemDraw process. Windows requires an available private COM session. If ChemDraw is already running on Windows or isolation cannot be verified, the initial drawing is delivered with the reason in the report. To retain the generated layout, use `--no-cleanup` or set `"cleanup_reaction": false` in the brief. Multi-step routes, mechanisms, specialized arrows, atom-mapped reactions, house-style layouts and explicitly styled species keep their requested placement. For a paper replica with hand-positioned objects, use the figure manifest or native template workflow.

For full styling (runs, highlights, boxes, atom colours, scope panels, mechanisms), turn the request into a brief, then run `cdx.py draw brief.json out.cdxml --render` (or `draw_figure(brief=..., output_path=..., render=true)`). You decide what the user asked for; the tool grounds the structures, checks the chemistry and the geometry, and reports what it verified. It draws one reaction, a linear route, a convergent route (arms that merge into one step) or one starting material with several products. A substrate-scope panel, a mechanism, and a standalone molecule or structure grid (kind: "molecule" / "structure_panel") each have their own [brief and examples](scope-mechanism-figures.md).

<!-- example: call draw_figure arg=brief output_path=scheme.cdxml -->
```json
{
  "species": [
    {"id": "SA", "smiles": "OC(=O)c1ccccc1O", "label": "1"},
    {"id": "Ac2O", "name": "Ac2O"},
    {"id": "ASP", "smiles": "CC(=O)Oc1ccccc1C(=O)O", "label": "2"}
  ],
  "steps": [
    {"substrates": ["SA", "Ac2O"], "products": ["ASP"],
     "above": ["H2SO4 (cat.)"], "below": ["rt, 2 h"], "yield": "85%"}
  ],
  "max_width": 504
}
```

- `species` lists every structure with an `id` and either `smiles` (used as given) or `name` (curated reagent table, then PubChem unless `CHEMDRAW_OFFLINE=1`). A name that cannot be resolved stops the run and nothing is written; give a SMILES instead.
  - **Coordination/dative bonds:** write a donor bond to a metal with `->` in the SMILES, for example `c1ccccc1P(c1ccccc1)(c1ccccc1)->[Pd]`; it is saved as a native `Order="dative"` bond. An adduct of boron or another main-group acid is written with charges, `[NH3+][BH3-]` or `C1CC[O+](C1)[B-](F)(F)F`; `->` to such an atom is refused with that advice.
  - **Double bonds without E/Z:** a C=C, C=N or N=N written without `/` and `\` is drawn as a plain double bond, and `notes` names it: the side its groups lie on then means nothing. A geometry that is written is kept exactly, also when a neighbouring structure with the other geometry is aligned to it. Do not add E or Z that the source does not state. For a visible "either" sign, put a wavy bond on a neighbour with CXSMILES, `CC=CC |w:1.0|` (`w:atom.bond`, counted from 0); the same mark shows an undefined centre, `CC(O)CC |w:1.0|`.
  - **Chirality of allenes and spiro centres:** the drawing cannot show an `@` written on such an atom. It is reported as a warning and `checks_passed` is false.
  - **Layout and hydrogens:** every figure kind picks the clearest of several layouts for a structure, so a cage or macrocycle looks alike in a scheme and in a molecule panel, and steroids stand with ring A at the lower left. A hydrogen written as `[H]` on a stereocentre is drawn; a stereocentre at a ring fusion gets its hydrogen, on a wedge or hash, wherever there is room. Other written hydrogens are folded into their atom, except in mechanisms. A valid structure whose stereochemistry no flat layout can show is refused with a message that asks for coordinates; one that is drawn but still crowded or distorted (large polycyclic cages, C60, cucurbiturils) fails the check, so arrange it in ChemDraw.
  - **Metal complexes:** a phosphine or pyridine typed with a plain bond to the metal (`[Pd]P(...)`) is read as a donor bond. When PPh3, PCy3 or PtBu3 groups would be drawn across the rest of the complex they are written as labels, and `lint.relayout` says so; `"abbreviate": []` keeps them drawn out. CF3 groups whose labels still collide in the drawn structure are written as `CF3` in the same way. E/Z and R/S marks are kept. `M=C=O` is read as `M<-[C-]#[O+]`, and a bound carbon monoxide is written CO.
  - **Sandwich complexes:** one or two cyclopentadienyl rings beside a transition-metal ion (`[Fe+2].c1cc[cH-]c1.c1cc[cH-]c1`, `[Co+3]`, `[Ti+4]` with two `[Cl-]`), an arene beside a metal that reaches 16 or 18 electrons with it, or a name such as `Pd(dppf)Cl2` are drawn with the ring centres bonded to the metal. Halides, hydrides, alkyls and CO in the same SMILES are bonded too when charge and electron count allow; the rest stay counter-ions. Eta-2 and eta-3 ligands have no such drawing in `draw_figure`.
  - **Known catalysts:** names such as `Pd(PPh3)4`, `PdCl2(PPh3)2`, `NiCl2(dppp)`, `PEPPSI-IPr`, `Hoveyda-Grubbs II`, `Ir(ppy)3` and `Ru(bpy)3Cl2` are drawn with their metal-ligand bonds.
  - **Loose complexes:** a metal, or its halide, beside ligands it is not bonded to gives a `Metal complex:` warning and `checks_passed: false`. Write the donor bonds in the SMILES.
  - **Isomers (`geometry`):** give a species with one four- or six-coordinate metal `"geometry"`: `cis`, `trans`, `fac` or `mer`; ligands opposite each other in the drawing are trans. `@SP1` to `@SP3` in the SMILES are read as `cis` or `trans`; other metal stereo tags (`@OH`, `@TB`) are refused, and Δ/Λ is not drawn. When the isomer is left open, a warning names the one drawn. The check compares the saved drawing with the isomer asked for.
  - **R groups:** `*` is drawn R, and `[1*]` or `[*:1]` is drawn R¹. A step with R groups has no balance verdict.
  - **Radicals:** every unpaired electron written in the SMILES (`[CH2]c1ccccc1`, `[O]C(C)(C)C`, `[Br]`) is drawn as a native electron dot beside its atom, and a radical carbon gets its letter. A two-coordinate carbon or silicon (`Cl[C]Cl`) is a singlet carbene or silylene and gets a lone pair. The d electrons of a metal are not drawn. The state is stored as `Radical` on the CDXML `<n>` node, and the layout check fails on a radical without a dot (`radical_not_shown`). Pair radicals with 1-electron fishhook arrows (`electrons: 1`).
- `steps` take `substrates`, `products`, `above` / `below` (text lines), `yield` and `arrow` (`solid`, `dashed`, `failed`, `reversible` for an equilibrium, `resonance` for a double-headed arrow, `retrosynthetic` for the open arrow from a target to its precursors). A product of one step may be the substrate of the next; list the steps in any order and the tool works out the route:
  - **Convergent branch-merge arrows (`layout: "convergent"`):** two synthesis arms that meet in one step can either be drawn with true Y-junction / T-junction convergent branch-merge arrows (upper and lower branch sequences merging into a vertical connector that feeds the shared coupling arrow) or as stacked rows with the merge row repeating the joined intermediates.
  - **Divergent routes (`layout: "divergent"`):** one substrate with several products is drawn once on the left, each product on its own row with a horizontal arrow, the arrows joined by a vertical line so every product reads as made from that substrate.
  - **Catalytic cycles (`layout: "catalytic-cycle"`):** when `"layout": "catalytic-cycle"` is set (or when the steps form a closed catalytic loop), intermediates are arranged around a circle whose radius grows with the number of steps until the structures no longer overlap (there is no radius option), each step is an arc of that circle, and its `above` / `below` text stands beside the arc. The other substrates and products of a step are drawn outside the circle and join its arc on a small curve: a substrate comes in on a plain line, a product leaves on an arrow.
  - Put in `above` / `below` only what the user gave: a step without conditions is drawn without them and the report says so.
- `max_width` is the row budget in points (default 504). A longer route wraps onto more rows.
- `wrap` says how a wrapped linear route continues. `serpentine` (the default) turns down with a vertical arrow and runs the next row the other way, so every intermediate is drawn once. `repeat` starts each new row by drawing the last product again, and `none` keeps one row. `steps_per_row` fixes the number of steps on a row instead of fitting them to `max_width`.
- In a route, list each intermediate once in `species` and refer to it by id: as the product of one step and a substrate of the next. A linear route that still draws a species twice is reported in `warnings` and fails `checks_passed`.

A three-step route, one id per compound:

<!-- example: call draw_figure arg=brief output_path=route3.cdxml -->
```json
{
  "species": [
    {"id": "acid", "smiles": "O=C(O)c1ccc([N+](=O)[O-])cc1", "label": "1"},
    {"id": "ester", "smiles": "COC(=O)c1ccc([N+](=O)[O-])cc1", "label": "2"},
    {"id": "amine", "smiles": "COC(=O)c1ccc(N)cc1", "label": "3"},
    {"id": "amide", "smiles": "COC(=O)c1ccc(NC(C)=O)cc1", "label": "4"}
  ],
  "steps": [
    {"substrates": ["acid"], "products": ["ester"], "above": ["SOCl2"], "below": ["MeOH, reflux"]},
    {"substrates": ["ester"], "products": ["amine"], "above": ["H2 (1 atm), Pd/C"], "below": ["MeOH"]},
    {"substrates": ["amine"], "products": ["amide"], "above": ["Ac2O, pyridine"], "below": ["DCM"]}
  ]
}
```
- `style` names a style preset (default `acs1996`) or a house style, and a species can carry its own colour, abbreviations, orientation, caption and box: see [figure styles](figure-styles.md).


Read the report before you answer:

| Field | Meaning |
| --- | --- |
| `species[].source` | `user` for a SMILES you were given, otherwise the table that resolved the name; `resolution.stereo_check` says whether its stereochemistry was confirmed (see [molecules](molecules.md)) |
| `steps[].balanced`, `missing` | atom and charge balance of each step; a missing by-product (for example acetic acid) is named, not drawn |
| `balanced` | `true` when every step balances, `false` when one does not, `null` when one could not be checked |
| `layout` | `linear`, `sequential`, `convergent`, `divergent` or `catalytic-cycle`: how the steps were arranged |
| `lint` | overlaps between objects, parts of one structure drawn across each other or atoms on one spot (`bond_overlap`), a skeleton with collapsed or stretched bonds, flattened rings or atoms lying on other bonds (`distorted_skeleton`), text under 6 pt, drawing wider than `max_width`; `lint.relayout` appears when a failed check triggered the one automatic re-layout, with what changed and the original problems |
| `readback` | the saved file's structures compared with the brief (`matched` or `mismatch`); `redrawn` lists species drawn more than once |
| `readback.scheme.steps` | Brief step number, supplied conditions and yield, and the text actually linked above/below its saved arrow. Matches use the chemical identities on both sides. For a single step, a unique yield directly below its product can be associated by position. The report identifies the evidence used. An ambiguous association stays `unverified`. |
| `readback.scheme.geometry` | Eight numeric document settings are compared with the requested preset and measured house-style overrides. The report also gives the median bond length measured from saved coordinates. Journal compliance, final publication scaling and transcription of source images require separate review. |
| `reaction_cleanup` | `applied` means the native menu command ran and its saved result passed the checks. A skipped, unavailable, failed or rejected cleanup retains the initial drawing and records the reason. Literal captions such as EtOH stay plain text when the saved drawing is reopened. Rendering has its own status. |
| `native` | `rendered` with `png_path`, or `not_run` with the reason; `not_run` means unrendered draft |
| `notes`, `warnings` | steps without conditions, unused species, balance and layout problems that remain |

`ok` means a file was written; `checks_passed` means the layout and readback checks both passed, so it is about the drawing. `balanced` is about the chemistry and does not change `checks_passed`: a cross-coupling or condensation drawn without its by-product is a correct drawing with `balanced: false`. One note lists the by-products that are not drawn (`BBrH2O2`, `H2O`); that is normal. One warning lists atoms the products gain although no drawn reactant supplies them: check that a reagent written as text accounts for them. In the finished PNG, check that each condition is on the intended side of the arrow and each yield sits with its intended product. Compare those values and stereocenters with the experimental source or handwritten original when one exists. The saved-file checks use the supplied brief as their reference. The output is never written over an existing file: without an output path a fresh name is made in the temp folder.

### Other kinds of figure

`"kind": "scope"` (substrate-scope panel), `"kind": "mechanism"` (curved arrows for the electron moves you list) and `"kind": "molecule"` (one structure or a grid, no arrows) take the same call: see [scope panels, mechanisms and structure grids](scope-mechanism-figures.md).

## <a id="render_scheme"></a>🧰 render_scheme

Pass exactly one of `compact_text`, `yaml_text` or `json_path` (a `parse_reaction` result). Ground every structure first: give a SMILES from the user, a resolver or a parser. A structure given only as `name "..."` is looked up in the curated reagent table (common reagents, solvents and abbreviations); there is no PubChem or IUPAC lookup on this path, and an unknown name stops with an error asking for a SMILES.

Compact text, one scheme in a few lines:

<!-- example: call render_scheme arg=compact_text output_path=compact.cdxml -->
```text
"1"{OC(=O)c1ccccc1O} + Ac2O{CC(=O)OC(C)=O} --> "2"{CC(=O)Oc1ccccc1C(=O)O} (85%)
  above: "H2SO4 (cat.)"
  below: "rt, 2 h"
```

- `ID{SMILES}` defines a structure inline; a quoted ID such as `"1"` also becomes its compound label below the structure.
- `-->` is a solid arrow, `..>` a dashed one, `<=>` an equilibrium arrow, `<->` a resonance arrow, `X>` a failed one. `A --> B --> C` makes two steps and draws the shared intermediate once.
- `(85%)` after the last product is the yield, printed under the arrow.
- `above:` and `below:` take quoted text lines or bare structure IDs (drawn as structures). For several steps use `step 1:`, `step 2:` blocks, or `-->|a|` with an `@conditions` block of lettered conditions.
- `run: "2.15 g" -> "1.60 g, 72% yield"` (or `run[1]: ...` for step 1) adds per-run scale and yield annotations; each run line needs exactly one `->`.
- Directives start with `@`: `@layout linear|sequential|divergent|convergent|stacked-rows|catalytic-cycle`, `@wrap repeat|serpentine|none`, `@steps_per_row N`, `@max_row_width PT`, `@title "..."`.

### Compact Scheme DSL (`compact_text` — "Mermaid for reaction schemes")

`compact_text` lets you write complete multi-step schemes and divergent routes in a concise declarative syntax. A label is written `label "..."` after the SMILES, and a scheme has one reaction chain line. Catalytic cycles use `@layout catalytic-cycle`, drawn as described above for `draw_figure`.

<!-- example: call render_scheme arg=compact_text output_path=route.cdxml -->
```text
@layout sequential
SA: {OC(=O)c1ccccc1O} label "1"
ASP: {CC(=O)Oc1ccccc1C(=O)O} label "2"
AMD: {CC(=O)Oc1ccccc1C(=O)N} label "3"
SA -->|a| ASP -->|b| AMD
  run[1]: "2.15 g" -> "1.60 g, 85%"
@conditions
(a) "Ac2O, H2SO4 (cat.), rt, 2 h"
(b) "SOCl2, then NH3"
```

### JACS / Angew publication styling & 3D conformers

When a scheme or figure requires top-journal visual highlights, transition states, organometallic hapticity, orbitals, or 3D conformer projections (via `draw_figure`, `build_acs_figure`, or `acs_builder.py`, unless an entry names one of them):

- **`ring_fills` & `atom_halos`:** pastel JACS/Angew ring-interior polygon shading (`ring_fills`) and circular pharmacophore atom highlights (`atom_halos`) placed on a background layer behind bonds and labels.
- **`multi_attachments` ($\eta^5$-Cp ferrocene & organometallics):** for `build_acs_figure`, `compose_chemical_figure` and `acs_builder.py`; `draw_figure` finds its rings itself. Each entry is `{"metal_atom": 0, "ligand_atoms": [1, 2, 3, 4, 5]}` and gives a donor arrow from the centre of the ligand atoms to the metal. A `bond_display` such as `"Dash"` or `"WedgeBegin"` gives a plain bond in that style, starting at the ligand.
- **`ts_bracket` (`[...]‡`):** square transition-state brackets (`BracketType="SquarePair"`) with a superscript double-dagger `‡` (`\u2021`) annotation. In a `draw_figure` brief, set `ts_bracket: true` (or `{superscript, bracket_type, lip_size}`) on the species, or `ts_bracket: "<species id>"` on a step; a step's `ts_bracket: true` is refused because it does not say which species is the transition state.
- **`orbital` & `interaction`:** native `<orbital>` lobes (`s`, `p`, `sp3`, `dz2`, `lobe`, shaded/filled/unfilled) and non-covalent H-bond / $\pi$-stacking dashed interaction lines with distance labels (`"2.8 Å"`).
- **Conformer templates (`chair`, `newman`, `haworth`, `fischer`, `norbornane`):** deterministic 2D coordinate generators for cyclohexane chairs (`substituents` keyed by ring position 1-6, each `{"ax": label, "eq": label}`, for example `{"1": {"eq": "OH"}, "4": {"ax": "Me"}}`; optional `flip`), Newman projections (`front`, `back`, `dihedral_deg`), Haworth pyranose rings, Fischer projections, and bridged bicyclic `[2.2.1]` norbornane skeletons.

A route stays on one row unless told otherwise. Set `@max_row_width 504` (points, the width of a two-column journal page) and the renderer picks the largest number of steps per row that fits; an explicit `@steps_per_row` always wins. In YAML the keys are `max_row_width` and `steps_per_row`. A wrapped route is `@wrap serpentine` unless you say otherwise, as in `draw_figure`.

Condition lines are tidied on every path: `80 C` becomes `80 °C`, `RT` and `room temperature` become `rt`, `12 hrs` becomes `12 h`, formula digits become subscripts, charges (`Fe3+`, `SO42-`, `OH-`) and isotope numbers (`13C NMR`) become superscripts, and prefixes such as `n-` and `tert-` and the descriptors in `E/Z` and `(2R,3S)` are italic. Write `SO4^2-` with a caret when a charge could be read another way; the caret is not drawn. Text that is already correct is left alone.

## <a id="a-scheme-file-that-already-exists"></a>🖼️ A scheme file that already exists

Read it with `parse_scheme` (ordered steps) or `parse_reaction` (species, roles and SMILES, also from ELN files); `route_summary` gives overall yield and PMI. Tidy it with `clean_scheme_layout`, combine files with `merge_reaction_schemes` (modes auto, parallel, sequential, adjacent; `force_sequential=true` needs a manual review), or normalize everything with `polish_reaction_scheme`. These keep the molecules but still need a look at the render. Convert binary CDX with `convert_cdx_cdxml` and edit the CDXML. Render with `cdx.py render A.cdxml [B.cdxml ...]` (`--help` for `--out-dir` and `--replace`), or `render_cdxml_files` for SVG.

## <a id="change-one-group-in-a-scheme-that-exists"></a>🧭 Change one group in a scheme that exists

Redraw from the brief; do not edit atoms in the file. Three calls:

<!-- example: commands -->
```text
cdx.py inspect old.cdxml                       # each structure's SMILES and compound number
cdx.py call modify_molecule -a 'mol_json={"smiles":"COc1ccc(-c2ccccc2)cc1"}' -a operation=smarts -a 'smarts=[c:1]O[CH3]>>[c:1][OH]'
cdx.py draw brief.json new.cdxml --render      # the old brief with that species' smiles replaced by output_smiles
```

`modify_molecule` returns `output_smiles` and a diff (`delta_formula: -CH2`); check the diff says what you meant. A value of `-a` that starts with `{` or `[` is read as JSON. Without the old brief, write one from what `inspect` printed: the structures with their labels, and the conditions in `scheme.steps`. The compound number and the yield belong to the old compound; ask whether they still hold. `chemdraw_object` edits single atoms and bonds in place, but it takes one new file per operation and you look up the ids yourself, so use it for objects (arrows, text, colours), not for chemistry.

## <a id="checks"></a>✅ Checks

1. Confirm each fragment's `chemistry_validation` is `preserved`.
2. For a balanced-reaction check run `check_reaction_balance` on the same species; it names a missing by-product but never draws one.
3. Render with `cdx.py render FILE.cdxml` and look at the PNG for clipped labels, arrows running into structures and plus signs touching atoms.

Not available in `render_scheme`: curved arrows (use `draw_figure` with `kind: mechanism`). Neither tool chooses conditions for you. State only the conditions the user gave; a missing one stays missing.
