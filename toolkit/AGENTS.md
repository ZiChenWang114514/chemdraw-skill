# 🤖 Project Instructions

This folder is the runtime of the ChemDraw Skill; the repository-root `AGENTS.md` applies here too. Its tests (`pytest -m "not network" -q`) check tool names, client neutrality, lock files, engine licenses and content-free metrics.

- `cdxml_toolkit.mcp_runtime` is the complete service; touch `cdxml_toolkit.mcp_server` only for compatibility with the 15 core tools.
- Change a structure through `modify_molecule` and read its MCS diff.
