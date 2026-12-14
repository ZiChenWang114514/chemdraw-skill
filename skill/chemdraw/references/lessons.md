# 📝 Lessons and fixes

Find an observed symptom and the fix that worked for [everyday drawing](#everyday-drawing), [image reconstruction](#reconstruction) or [Markush structures](#markush). For installation and runtime diagnostics, start with the [health check](operations.md#health-check).

## <a id="everyday-drawing"></a>🖼️ Everyday drawing

| Symptom | Fix |
| --- | --- |
| `No module named cdxml_toolkit.mcp_runtime`, or old toolkit behaviour | A script ran on the wrong interpreter. Start everything through `cdx.py` (it re-launches in the runtime); run other scripts as `cdx.py py SCRIPT`. |
| Re-rendered PNG did not change | `cdx.py render` replaces only a PNG it rendered before, and only after a successful render; a same-named PNG it did not write is refused (render to `--out-dir NEW_DIR`, or pass `--replace` when the user wants it replaced). Other routes never overwrite: use a new name. |

## <a id="reconstruction"></a>🎯 Reconstruction

| Symptom | Fix |
| --- | --- |
| A hydroxyl looks reversed | Follow the bond to oxygen in the [native preview](figure-validation.md#check-which-atom-the-bond-reaches). ChemDraw can display a stored OH as HO on the left. Check the attachment and label settings before editing text. |
| A redraw lost the original colours | Compare each highlighted atom, bond and label with the source. Check explicit object colours as well as the [document style](figure-styles.md). |
| One crossing has a gap, the matching one does not | Give explicit front/back pairs to the figure composer; remove old hand-drawn cover lines. `Z` alone or a white overlay did not fix it. |
| Native open fails with no output or `NoneType ... SaveAs` | The XML declaration said `utf8`; it must be `UTF-8`. |

## <a id="markush"></a>⚛️ Markush

| Symptom | Fix |
| --- | --- |
| NH label shows as "HN" or the H lands on the wrong side | Use an `N` atom with `h: 1`; the writer adds the H as its own caption on the side of the drawing. |
| Label flips to the other side of its bond | Set the label display (Left or Right) from the bond direction; the writer does this from the source layout. |
| A bond drawn hugging a ring circle is lost | The detector reads it as part of the circle. Answer the review task with `missing_bonds` for the two marks. |
| A short double bond between two labels reads as single | Check `bond_orders` in review; short pairs near text are easy to miss. |

For perspective-bond disagreement and abbreviation hydrogen loss, see [stereo diagnosis](figure-validation.md#stereo-disagreement-and-native-save-hydrogen-loss). Workflows: [image reconstruction](image-visual-review.md), [figure manifest](publication-figures.md), [saved-file validation](figure-validation.md).
