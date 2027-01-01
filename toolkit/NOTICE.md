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
202 reagent entries commonly used in medicinal chemistry,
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
the Steinbeck group, or, with the `decimer` extra, runs the
[DECIMER](https://github.com/Kohulan/DECIMER-Image_Transformer) models locally.
DECIMER is licensed under the MIT License; its model weights are not redistributed here: the `decimer` package
downloads them, or `install_decimer_models` fetches the Zenodo archives (records 8300489 and 10781330) and
checks them against pinned SHA-256 hashes. Uploads follow the terms
of the service operator and are refused when `CHEMDRAW_OFFLINE=1` is set.

## <a id="openchemlib-studio-isomeric-smiles"></a>🖌️ OpenChemLib (Studio isomeric SMILES)

The Studio includes the unmodified minimal JavaScript distribution of OpenChemLib 8.21.0.
Copyright (c) 2015–2017, cheminfo. The bundled source and portable Studio outputs carry the
BSD 3-Clause license. The original JavaScript SHA-256 is
`a6f135ae1b104100e6f0ed173162c99cb7310353030537120bc13193a5121d70`.
[Versioned npm distribution](https://registry.npmjs.org/openchemlib/-/openchemlib-8.21.0.tgz)
and [included license](cdxml_toolkit/mcp_runtime/resources/openchemlib-8.21.0-LICENSE.txt).
