---
name: chemdraw-figures
description: Style reference library of 97 published chemistry figures rebuilt as editable ChemDraw CDXML, with journal and group style presets measured from those figures. Use when a scheme, mechanism, catalytic cycle, scope table or retrosynthesis should follow or match a published layout; when the user names a journal or group style (for example "Baran style", "JACS look", grey boxes, bold compound numbers); and when replicating a figure from the literature. Works with the ChemDraw Skill, which does the drawing. Not for plain drawing with no style or layout reference, or for non-chemistry figures.
---

# 🎨 ChemDraw figures

A companion to the `chemdraw` Skill. It holds editable CDXML rebuilds of figures from 50 papers (Nature, Science, JACS and others), each with its DOI, measured style and a list of differences from the original. The originals and side-by-side comparisons are in the online gallery linked from each entry, not in this folder.

`<skill>` is this folder.

## <a id="find-a-reference"></a>📚 Find a reference

1. Read [the catalog](references/catalog.md): figures grouped by type (reaction scheme, mechanism, catalytic cycle, substrate scope, retrosynthesis, total synthesis, structure panel and more).
2. To filter, grep `<skill>/data/index.json` for the value (for example `"journal": "Nature"` or a type id) with context, for example `grep -n -B3 -A60 '"journal": "Nature"' <skill>/data/index.json` (widen -A if an entry is cut off); do not load the whole file. Each entry has `id`, `doi`, `journal`, `group`, `year`, `figure_label`, `types`, `desc_en`, `style`, `differences` and `gallery`.
3. Look at `templates/ID/thumb.png` before choosing; show the user the candidates with their DOI.

## <a id="adapt-a-template"></a>🧭 Adapt a template

Copy `templates/ID/figure.cdxml` to a new file next to the user's work and edit the copy; never edit the template in place. Replace structures and text with the chemdraw Skill (`cdx.py inspect`, `modify_molecule`, the CDXML object tools), keep the layout, colours, boxes and fonts, then render and check the result as the chemdraw Skill requires. Structures in a template are what the paper drew; do not reuse them as data without resolving names first.

## <a id="apply-a-style-preset"></a>📏 Apply a style preset

`<skill>/data/presets.json` has two layers, both measured from the CDXML in this folder:

- `journal`: bond length (pt), line width, bold width, body font size and fonts per journal.
- `group`: the same, plus accent colours, fill colours, whether compound numbers are bold and whether boxes carry shadows.

Use the journal layer for sizes and the group layer for colours and conventions; when they disagree, the user's named style wins. Each preset lists the figure IDs it was measured from: open one and compare before claiming a match. Groups are measured from one or two figures, so state that a preset reflects those figures, not a documented house rule.

## <a id="replicate-a-literature-figure"></a>🎯 Replicate a literature figure

Start from the closest template by type and journal, copy the matching drawn groups from its figure.cdxml (shaded spheres, retrosynthesis arrows, cut marks, ORTEP-style atoms, crossing tubes), keep their styling and list every remaining difference from the original, as each entry's `differences` does.

## <a id="reporting"></a>📊 Reporting

Cite the source figure by DOI and figure ID whenever a template or preset shaped the output. Say "editable rebuild" rather than "identical": each entry's `differences` lists what is known to differ.
