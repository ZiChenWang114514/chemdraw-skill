# 🖌️ ChemDraw 2D Studio and Mol* 3D Workbench

Edit ChemDraw (.cdxml), MOL and SDF structures in a 2D studio, or inspect PDB, mmCIF and XYZ models in 3D with Mol*, in any VS Code-family editor. From the drawing canvas, **Transfer to Agent** saves an editable structure and copies a prompt for the active chat.

## <a id="building--installing-the-vsix"></a>🛠️ Building & installing the `.vsix`

From the repository root, build the extension package.

```bash
python vscode/scripts/build_vsix.py
```

The JSON result includes the package location as `vsix_path`. Choose **Extensions → Install from VSIX…** in your editor and select that file. To build and install into all detected VS Code-family IDEs, run the following command instead.

```bash
python vscode/scripts/build_vsix.py --install-all
```

Open a workspace folder. Press **Ctrl+Alt+M** (**Cmd+Option+M** on macOS) for the 2D Studio. Draw a structure, then use **Transfer to Agent** to save its working files under `.chemdraw/`.

## <a id="key-features"></a>✨ Key features

| Starting point | What opens |
| --- | --- |
| A `.cdxml`, `.mol` or `.sdf` file | A 2D canvas for editing structures. When rich CDXML features need protection, the editor saves changes to a separate copy. |
| A `.pdb`, `.cif`, `.mmcif` or `.xyz` file | A read-only 3D viewer for structures and macromolecules. Open the standalone viewer with **Ctrl+Alt+3** (**Cmd+Option+3** on macOS). |
| A canvas drawing for an agent | **Transfer to Agent** writes the available CDXML and MOL plus a JSON record. It copies the SMILES or SMARTS and the editable file path, then opens a supported chat or leaves the prompt on the clipboard. |

### Draw and query structures

- **Build.** Place elements and isotopes, select from 18 ring and conformation templates, preview fused and spiro rings, or draw a C2–C24 alkane chain. Bond drawing supports 30° snapping and 120° or 180° growth.
- **Edit.** Use rectangle, lasso or whole-molecule selection, rotate a selection and clean up the 2D coordinates. Switch between Kekulé and circle depictions. Expand common abbreviations such as Boc, CF3 and Ph.
- **Describe a query.** Use variable atoms and atom lists, R groups, ring and substitution constraints, and query bonds including aromatic or coordination bonds.
- **Annotate.** Add reaction arrows, atom mapping, one- or two-electron curved arrows, polymer brackets and variable ring-position Markush bonds.

### Exchange structures with an agent

In an open workspace the transfer writes `.chemdraw/studio-live.cdxml`, `.chemdraw/studio-live.mol` and `.chemdraw/studio-live.json` for a drawing with both exports. A file watcher can load updates written by the agent. Chat focus and prefilling depend on the commands provided by the editor or chat extension. Supported integrations include VS Code, Cursor, Windsurf, Cline, Roo Code, Continue, Trae, Kiro, Qoder and Antigravity. Set `chemdraw.preferredChatTarget` to `clipboardOnly` to keep focus in the canvas.
