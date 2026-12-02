# Existing schemes: read, clean up, merge, convert, render

For a reaction file that already exists (CDXML, CDX, RXN, ELN export) and for conversion and rendering. A new scheme starts in [scheme drawing](scheme-drawing.md). Exact signatures: `cdx.py sig TOOL`.

## Create or edit a reaction

1. Ground every drawn species.
2. For a new reaction, route, substrate-scope panel or a mechanism with curved arrows, read [scheme drawing](scheme-drawing.md) and run `cdx.py draw brief.json out.cdxml --render` (`draw_figure`; `kind: mechanism` for curved arrows). `render_scheme` takes the compact syntax and the row-width setting; check its per-fragment `chemistry_validation` status. For exact coordinates, grids or native-template replication, use [publication-figures.md](publication-figures.md).
3. Use `parse_scheme` or `parse_reaction` for an existing CDXML/CDX workflow.
4. Use `clean_scheme_layout`, `merge_reaction_schemes`, or `polish_reaction_scheme` for existing schemes. Explicit and auto-detected sequential plans are checked for linear chemical links; any `force_sequential=true` override requires manual review.
5. Render the resulting CDXML with `cdx.py render` (`render_cdxml_files`) and visually inspect all labels, wedges, arrows and plus signs. Cleanup/polish preserves molecular inventory but still needs visual acceptance.

## Convert or render

1. Convert CDX with `convert_cdx_cdxml`; edit CDXML, not binary CDX.
2. Render with `cdx.py render A.cdxml [B.cdxml ...]` (PNG next to each file; `--out-dir` and `--replace` are described in [agent integration](agent-integration.md#command-reference)); use the `render_cdxml_files` tool for SVG or a collection. Batch rendering reuses one ChemDraw application session and stops on the first failed export.
3. Require native ChemDraw output for reaction and Office fidelity checks.

## Entry points

- New grounded scheme: tool `render_scheme`.
- Existing layout cleanup: tool `clean_scheme_layout`; Python `layout.reaction_cleanup.run_cleanup`. Every step is laid out, with "+" signs and compound numbers kept with their structures; a scheme drawn one step per row gets a common left edge and even row gaps. A step that reuses a species of an earlier step (A -> B -> C on one row) is left as drawn and listed in `skipped_steps`.
- Multi-file merge: tool `merge_reaction_schemes`; Python `layout.scheme_merger` parse, detect, execute workflow.
- Full normalization/polish: tool `polish_reaction_scheme`; Python `scheme_polisher_v2.run_pipeline`. Conditions are tidied and merged for every step.
- Parsed reaction JSON: `render.auto_layout.auto_layout_to_cdxml` or `render.scheme_maker.build_scheme`.
- YAML/compact input: `render.parser.parse_yaml` or `render.compact_parser.parse_compact`, then `render.renderer.render_to_file`.
- Convert one file: tool `convert_cdx_cdxml`.
- Native render: tool `render_to_png` or `render_cdxml_files`.
- Python conversion: `chemdraw.cdx_converter.convert_file` or `batch_convert_files`.
- Python rendering: `chemdraw.cdxml_to_image.cdxml_to_image`.

## Inputs and outputs

Use grounded structures or parser-produced reaction JSON. Cleanup and merge accept CDXML and write new CDXML. Always native-render final output. Merge modes are auto, parallel, sequential, and adjacent. Sequential mode verifies every adjacent canonical product/reactant link; auto mode also rejects a non-linear, branching, convergent, or gap-containing sequential plan. `force_sequential=true` is a reviewed override. Equivalent labels apply to auto/parallel modes.

## Failure modes

Reject missing inputs, unsupported modes, accidental overwrite, unlinked sequential steps, disconnected schemes when adjacency is disallowed, and native-render failures. Cleanup, merge, polish, and preview files are staged together so a failed preview leaves no final CDXML. Alignment may fail when products share no usable MCS; preserve the unaligned output only as diagnostic evidence.

## Python modules behind the tools

- `layout.alignment`: product-reference, RDKit/MCS, Kabsch, and optional RXNMapper alignment.
- `render.scheme_yaml_writer`: inspectable intermediate YAML and merged-plan construction.
- `cdxml_utils`: safe parse/write, bounding boxes, centroids, arrows, IDs, and text bounds.
- `coord_normalizer`: ACS bond length and trusted parsed coordinate normalization.
- `text_formatting`: subscript and stereochemical text runs.

## Do not use directly

Do not expose raw atom/bond builders as chemistry truth. Do not call individual geometry mutation functions for routine cleanup. Do not use text formatting to reinterpret unknown chemical abbreviations.
