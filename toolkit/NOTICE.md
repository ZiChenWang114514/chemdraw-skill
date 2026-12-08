# 📜 Third-Party Notices

## <a id="community-maintenance"></a>🤝 Community maintenance

This repository is maintained by ZiChenWang114514 as an independent community
continuation of Hiu Fung Kevin Lee's original `cdxml-toolkit` project. The
original Git history, copyright notice, MIT license, and attribution are
preserved. Community modifications and additions are copyright (c) 2026 ZiChenWang114514
and licensed under the GNU Affero General Public License, version 3 only (see
LICENSE-AGPL-3.0.txt); original upstream code remains under the MIT
License (see LICENSE).

This project includes data and code derived from the following sources.

## <a id="chemscanner-data-source"></a>🗃️ ChemScanner (data source)

The files `chemscanner_abbreviations.json` and `superatom_data.json` contain
chemical abbreviation-to-SMILES mappings derived from data files in the
[ChemScanner](https://github.com/ComPlat/chem_scanner) project, which is
licensed under AGPL-3.0.

The original data was extracted from ChemScanner's `abbreviations.yaml`,
`solvents.yaml`, and `superatom.txt` configuration files. The extraction
process involved:
- Parsing the original YAML/TXT files
- Validating all SMILES strings with RDKit
- Canonicalizing SMILES to a standard form
- Deduplicating entries by canonical SMILES
- Reorganizing into a different JSON schema with alias support

The resulting JSON files contain factual chemical information (abbreviation
labels mapped to their corresponding SMILES representations). Chemical
abbreviation-to-structure mappings are scientific facts — "OTs" represents
a tosylate group regardless of the source from which it is documented.

## <a id="rdkit-built-in-abbreviations-runtime-data-source"></a>🗃️ RDKit Built-in Abbreviations (runtime data source)

At runtime, `superatom_table.py` supplements its JSON-backed lookup table
with abbreviation data from RDKit's `rdAbbreviations.GetDefaultAbbreviations()`
(approximately 40 entries). RDKit is licensed under the
[BSD 3-Clause License](https://github.com/rdkit/rdkit/blob/master/license.txt).

## <a id="reagent-database"></a>🗃️ Reagent Database

The file `reagent_abbreviations.json` is an original curated database of
approximately 172 reagent entries commonly used in medicinal chemistry,
compiled by the upstream project author under the MIT License; any community additions by ZiChenWang114514 are licensed under the AGPL-3.0-only.

## <a id="opsin-optional-name-to-structure-tool"></a>🏷️ OPSIN (optional name-to-structure tool)

`scripts/install.py --opsin` downloads the OPSIN command-line JAR from the
[OPSIN releases](https://github.com/dan2097/opsin/releases) page, and the
`opsin` extra installs the `py2opsin` wrapper. Neither is redistributed in this
repository. OPSIN is developed by Daniel Lowe and licensed under the
MIT License ([source](https://github.com/dan2097/opsin)).

## <a id="pubchem-online-lookup-service"></a>🌐 PubChem (online lookup service)

Name and identifier lookups query the
[PUG REST](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest) service of
PubChem, run by the US National Center for Biotechnology Information. No
PubChem data is bundled. Use of the service follows the
[NCBI policies](https://www.ncbi.nlm.nih.gov/home/about/policies/) and
PubChem's request-volume limits; `CHEMDRAW_OFFLINE=1` turns these requests off.

## <a id="decimer-structure-recognition"></a>🔍 DECIMER (structure recognition)

Image recognition uploads the image to the DECIMER endpoint of the
[Cheminformatics Microservice](https://api.naturalproducts.net/) maintained by
the Steinbeck group, or, with the `decimer` extra or the `decimer-local` engine, runs the
[DECIMER](https://github.com/Kohulan/DECIMER-Image_Transformer) models locally.
DECIMER is licensed under the MIT License; its model weights are not redistributed here: the `decimer` package
downloads them, and `decimer-local` fetches the Zenodo archives (records 8300489 and 10781330) into its own
environment and checks them against pinned SHA-256 hashes. Uploads follow the terms
of the service operator and are refused when `CHEMDRAW_OFFLINE=1` is set.

## <a id="optional-prediction-engines"></a>📦 Optional prediction engines

Nothing below is bundled. `cdx.py install-engines` downloads each engine and its model files from the
project's own distribution into a separate environment on the user's machine, checks them against pinned
SHA-256 hashes, and runs them locally; only the remote DECIMER engine contacts a service. Each engine's
licence is that of its project; model files carry their own terms.

## <a id="molscribe-structure-recognition"></a>🔍 MolScribe (structure recognition)

[MolScribe](https://github.com/thomas0809/MolScribe) by Yujie Qian and colleagues, MIT License; the
`swin_base_char_aux_1m` checkpoint is downloaded from the project's Hugging Face repository.

## <a id="molnextr-structure-recognition"></a>🔍 MolNexTR (structure recognition)

[MolNexTR](https://github.com/CYF2000127/MolNexTR) by Yufan Chen and colleagues, Apache License 2.0, installed
from a pinned commit; its checkpoint is downloaded from the project's Hugging Face dataset repository
(Apache-2.0) and loaded with PyTorch's `weights_only` mode.

## <a id="molparser-structure-recognition"></a>🔍 MolParser (structure recognition)

[MolParser](https://github.com/dptech-corp/MolParser) by the UniParser team (DP Technology), Apache License 2.0,
installed from a pinned commit and checked against a pinned hash. The `MolParser-Mobile-V2` weights are downloaded
from Hugging Face at a pinned revision and are licensed **CC BY-NC-SA 4.0: non-commercial use only**. The model
repository includes Python files that transformers runs when the model loads; they are pinned by hash. The YOLO
detector (ultralytics, AGPL-3.0) is not installed or used.

## <a id="molvec-structure-recognition"></a>🔍 MolVec (structure recognition)

[MolVec](https://github.com/ncats/molvec) by the NCATS informatics group, Apache License 2.0. The release jar
with dependencies is downloaded from Maven Central and checked against a pinned hash.

## <a id="decimer-segmentation-structure-detection"></a>🔍 DECIMER Segmentation (structure detection)

[DECIMER Segmentation](https://github.com/Kohulan/DECIMER-Image-Segmentation) by the Steinbeck group, MIT
License. Its Mask R-CNN model is downloaded from Zenodo at install time.

## <a id="aizynthfinder-retrosynthesis"></a>🔁 AiZynthFinder (retrosynthesis)

[AiZynthFinder](https://github.com/MolecularAI/aizynthfinder) by AstraZeneca's Molecular AI group, MIT
License, with the public USPTO policy models and ZINC stock it publishes.

## <a id="synplanner-retrosynthesis"></a>🔁 SynPlanner (retrosynthesis)

[SynPlanner](https://github.com/Laboratoire-de-Chemoinformatique/SynPlanner) by the Laboratoire de
Chemoinformatique (University of Strasbourg), MIT License, with its published USPTO-based reaction rules and
MCULE/Molport building-block list. Its checkpoints are PyTorch files from the project.

## <a id="reactiont5-reaction-prediction"></a>⚗️ ReactionT5 (reaction prediction)

[ReactionT5v2](https://github.com/sagawatatsuya/ReactionT5v2) by Tatsuya Sagawa and Ryosuke Kojima, MIT
License; the forward and retrosynthesis models are downloaded from Hugging Face as safetensors.

## <a id="magnet-nmr-shift-prediction"></a>🧲 MagNET (NMR shift prediction)

[MagNET](https://huggingface.co/ekwan16/MagNET) by the Kwan group, MIT License, with PyTorch Geometric
extension wheels from the PyG project.

## <a id="retrochimera-and-syntheseus-retrosynthesis"></a>🔁 RetroChimera and Syntheseus (retrosynthesis)

[RetroChimera](https://github.com/microsoft/retrochimera) and [Syntheseus](https://github.com/microsoft/syntheseus) by
Microsoft Research, MIT License, installed from PyPI at pinned versions. The Pistachio checkpoints are downloaded from
the authors' figshare record and checked against pinned hashes. The authors release the model for research and
experiments and ask that an expert check every suggestion. The building-block list is the MCULE/Molport file of
SynPlanner (MIT), checked against a pinned hash.

## <a id="nmrnet-and-uni-core-nmr-shift-prediction"></a>🧲 NMRNet++ and Uni-Core (NMR shift prediction)

[NMRNet++](https://github.com/YongqiJin/NMRNetplusplus) by Yongqi Jin and co-authors, MIT License, and
[Uni-Core](https://github.com/dptech-corp/Uni-Core) by DP Technology, MIT License, both installed from pinned archives
checked against pinned hashes. The fine-tuned checkpoints (Zenodo record 18232165, CC BY 4.0) are downloaded at install
time and checked against pinned hashes.

## <a id="reacon-reaction-conditions"></a>⚗️ Reacon (reaction conditions)

[Reacon](https://github.com/wzhstat/Reaction-Condition-Selector) by its authors (Chem. Sci. 2025). **The authors'
repository states no licence.** Nothing from it is included in or redistributed with this project: it is downloaded
from the authors' repository, at a pinned commit and checked against a pinned hash, only when the user installs the
engine, and runs in its own environment. Its dependencies are chemprop (MIT), PyTorch Geometric (MIT), PyTorch and RDKit.

## <a id="openchemlib-studio-isomeric-smiles"></a>🖌️ OpenChemLib (Studio isomeric SMILES)

The Studio includes the unmodified minimal JavaScript distribution of OpenChemLib 8.21.0.
Copyright (c) 2015–2017, cheminfo. The bundled source and portable Studio outputs carry the
BSD 3-Clause license. The original JavaScript SHA-256 is
`a6f135ae1b104100e6f0ed173162c99cb7310353030537120bc13193a5121d70`.
[Versioned npm distribution](https://registry.npmjs.org/openchemlib/-/openchemlib-8.21.0.tgz)
and [included license](cdxml_toolkit/mcp_runtime/resources/openchemlib-8.21.0-LICENSE.txt).
