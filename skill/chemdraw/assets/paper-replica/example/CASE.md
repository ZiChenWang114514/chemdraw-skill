# 📄 Drawing arrows, labels and stereo groups in ChemDraw

The example combines six reaction-arrow styles, electron arrows, formatted text, a highlighted chiral molecule, an enhanced AND stereo group and atom numbering on one editable page.

[![ChemDraw reference showing reaction arrows, numbered atoms and an enhanced stereo group](reference.png)](reference.png)

[Editable reference](reference.cdxml) / [Figure specification](figure.json) / [Replay script](replay.py)

## <a id="replay"></a>▶️ Replay

Run the example offline in the skill runtime, then render the new file with desktop ChemDraw. Replace `<skill>` with the installed skill folder and `NEW_DIR` with a new output directory.

```bash
cdx.py py <skill>/assets/paper-replica/example/replay.py NEW_DIR
cdx.py render NEW_DIR/figure.cdxml
```

Compare the result with the reference rendering above. The coordinates describe this page only. For optical structure recognition and reconstruction from papers, see the [image review guide](../../../references/image-visual-review.md).
