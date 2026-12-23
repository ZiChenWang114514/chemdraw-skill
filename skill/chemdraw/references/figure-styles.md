# 🎨 Figure styles

Set `style` in a [drawing brief](scheme-drawing.md) to control the appearance of a figure. Choose a [measurement preset](#measurement-presets) for page geometry or a [house style](#house-styles) for conventions measured from published figures. [Per-species styling](#per-species-styling) controls individual structures and annotations.

| Goal | Start with | Check in the preview |
| --- | --- | --- |
| Follow a journal template | Measurement preset | Bond length, font size and line width |
| Match a published convention | House style and its evidence crops | Numbering, yield placement and arrow geometry |
| Reproduce a specific figure | [Original drawing or reference image](publication-figures.md) | Object colours, local overrides and the original orientation |

## <a id="measurement-presets"></a>📏 Measurement presets

`style` is a measurement preset from ChemDraw's stock style sheets (default `acs1996`; also `wiley`, `adv_synth_catal`, `rsc`, `rsc_1col`, `nature`, `synthesis` and others; `cdx.py styles` lists them, `cdx.py draw --style PRESET` sets it). The figure is laid out at ACS geometry and rescaled to the preset's bond length, fonts and line widths; `max_width` still applies to the styled figure, and the report's `style` field names the preset and bond length. Scope and mechanism briefs take the same key; `cdx.py build` specs take a top-level `style` too.

A reaction scheme in plain `acs1996` (the default, with no house style) also follows the ACS layout. Each arrow is centred on its conditions and reaches one bond length past the widest line at each end, with a minimum of 2.5 bond lengths. New coordinates are straightened before shared scaffolds are aligned. The yield goes under the product the next step starts from, or the step's first product, on the line below its number; a catalytic cycle keeps it by the arrow. Other presets and all house styles, including those based on `acs1996`, keep their own arrows, orientation and yield position.

## <a id="house-styles"></a>🎨 House styles

A **house style** describes how a journal, publisher or research group actually draws schemes, measured from openly licensed published figures. A measurement preset fixes only bond length, line widths and fonts; a house style names one of those presets as its base and adds drawing conventions. `cdx.py styles` lists both kinds (house styles in a second section with their kind, base preset and number of evidence figures), `cdx.py styles NAME` prints a card with its evidence, and `chemdraw://style-guide/{preset}` returns it. The following fields control the scheme.

- `compound_label_face` (`bold` or `plain`) and `compound_label_color` for the compound numbers;
- `yield_placement`: `under_arrow` (the default for a house style), `under_product_label` (a separate line under the product's number), `after_product_label` (`3, 85%` on the number's line, joined by `yield_separator`, default `", "`) or `after_product_label_parenthesised` (`3 (85%)`; `85% (94% ee)` becomes `3 (85%, 94% ee)`); `yield_format` is a template such as `"{value}% yield"`;
- `substrate_layout`: `inline_plus` (A + B) or `stacked_plus` (A above B with the "+" between, centred on the arrow);
- `abbreviate_groups`: groups drawn as abbreviation labels (CO2Me, CO2Et, OMe, OCF3, OAc, NO2, CN, Boc, NHBoc, Cbz, CO2tBu, CO2Bn, Ph, Bn, OBn, Bz, OBz, Piv, Ts, OTs, Ms, OMs, Tf, OTf, OTBS, OTMS, TMS, TIPS, OTIPS, Bpin, N3, NMe2, CF3, tBu, nBu, iPr, Et, Me, Ac, PhthN); Boc and Cbz are written on N, O and S only, the same groups on carbon are the esters CO2tBu and CO2Bn, and naming either of a pair covers both. The layout uses the size of the labels. A group with a coloured or newly formed bond, a halo or a filled ring inside it stays drawn out. The labels stay chemically complete, so the saved file reads back as the same molecule. A terminal ester on the left reads MeO₂C– and the same ester on the right reads –CO₂Me. Fixed abbreviations such as Bpin retain their spelling. Inspect the native PNG and expand the group to confirm the attached atom. The repository includes the style gallery and its measurements under `showcase/house-styles/`.
- `new_bond_color`: bonds formed in the step, found by atom mapping; when the mapping is incomplete or ambiguous the bonds stay black and the report says so;
- `substrate_colors`: the i-th substrate of a step drawn in the i-th colour; `highlight_fill`: a pastel fill behind the largest ring of the final product; `reagent_text_color`; `arrow_style` `bold`; `show_plus_sign`; `conditions_split` `all_above` or `all_below`.

The house style's `measured` ratios set the rest of the geometry after the base preset: bond line width and wedge width as fractions of the bond length, the atom-label size from the bond length over the capital-letter height, and the shortest reaction arrow in bond lengths (shortened when the figure would exceed `max_width`, which `skipped` then states; labels kept between 6 and 14 pt, arrows between 3 and 16 bonds). The report lists them as `measured.*` under `applied`.

A null convention leaves today's drawing. The report's `style` gives `house`, `preset`, `applied` and `skipped` (with the reason); `compound_label_italic_suffix`, `aromatic_rings: "circle"` and `conditions_split: "reagents_above_solvent_below"` (the brief's own above/below split is kept) are not applied yet.

A card may also carry `figure_types`: one section per kind of figure the journal or group draws (`reaction_scheme`, `substrate_scope`, `mechanism`, `catalytic_cycle`, `energy_profile`, `total_synthesis`, `retrosynthesis`, `structure_panel`, `sar_table`, `optimization_table`, `concept_panel`, `graphical_abstract`, `stereo_model`, `derivatization`, `biosynthesis`, `biomolecule`, `coordination_complex`, `polymer`, `markush`, `process_route`, `photophysical_diagram`, `assignment_panel`, `setup_diagram`), each with its own conventions, signature features and the evidence crops it was read from (`cdx.py styles NAME` prints them). The tools apply `mechanism.curved_arrow_color` and `mechanism.curved_arrow_weight` (`thin`, `bond` or `bold`, relative to the preset's bond width) to the curved arrows of a `kind: "mechanism"` brief, `catalytic_cycle.cycle_arrow_color` to the arrows of a catalytic-cycle layout, and `structure_panel.variation_color`, `structure_panel.highlight_fill` and `structure_panel.intermediate_label_style` to `kind: "molecule"` / `"structure_panel"` panels. The other figure-type conventions (lone pairs, circled charges, intermediate numbering, energy units, disconnection marks, SAR table rules and so on) are listed under `skipped` as guidance: follow them when finishing the figure by hand or with `cdx.py build`. A `kind: "scope"` panel takes the base preset, `compound_label_face`, `compound_label_color`, `abbreviate_groups` and the measured geometry; its species accept `color`, `atom_colors`, `bond_colors` and `abbreviate` as in a scheme, and the `substrate_scope` conventions are listed under `skipped` as guidance.

## <a id="per-species-styling"></a>✏️ Per-species styling

A scheme accepts the following overrides with any preset or house style. Scope panels take the colours and abbreviations and mechanisms take none; see the [accepted keys](scheme-drawing.md#accepted-keys) of each kind.

- a species' `color` paints the whole structure; `atom_colors` `[{"atoms": [0, 1], "color": "#0072B2"}]` paints atoms (a bond between two listed atoms too) and `bond_colors` `[{"bonds": [[7, 8]], "color": "#D55E00"}]` paints bonds, with atoms numbered from 0 in SMILES order;
- a species' `abbreviate` lists the groups to contract in that structure; it replaces the house style's `abbreviate_groups` for it, and `[]` keeps it fully drawn. A listed group is contracted even when that hides a colour inside it, and a warning names it;
- a species' `orientation` (`flip_horizontal`, `flip_vertical` or `rotate_180`) mirrors or turns the structure about its centre, starting from the default layout (a steroid already has ring A at the lower left); wedges and hashes are swapped on a mirror image, so the drawn compound keeps its configuration;
- `title` and `panel_label` (`"a"`, `"(b)"`) are drawn above the figure at its left edge, the label in bold;
- a species' `caption` is a line under its compound number (`"gram scale"`, `"98:2 er"`); a long one continues on the next line, and the layout keeps room for it;
- a species' `box` frames the structure and the text under it: `true` for a thin black frame, or `{"color": "#1F4E9E", "fill": "#EAF2FB", "style": "dashed", "rounded": true}`; the fill is drawn behind the structure;
- a condition line in `above` or `below` may be a run `{"text": "Pd(OAc)2", "color": "#DC3220", "bold": true, "italic": false}` or a list of runs that make one line (`[{"text": "cat.", "italic": true}, {"text": " Pd(OAc)2"}]`); `title` and `caption` take the same forms.

These are applied after the house style, so a colour the brief asks for wins over the house style's; the report's `style.applied` lists them and `warnings` names any atom, bond or run that could not be found.
