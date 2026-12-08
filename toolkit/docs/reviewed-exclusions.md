# 🚫 Reviewed Exclusions

## <a id="when-to-load"></a>📌 When To Load

Load before exposing another Python symbol or when a public-looking function appears absent from MCP.

## <a id="preferred-entry-points"></a>🧰 Preferred Entry Points

1. Check the [Skill’s task index](../../skill/chemdraw/SKILL.md) for a supported operation.
2. Open the relevant topic in the [public inventory](public-inventory.md). The [reviewed exclusions list](inventory/reviewed-exclusions.md) records symbols with no corresponding Skill page. `cdx.py sync` writes the inventory.
3. Look for an existing MCP, CLI or Python workflow before proposing a wrapper.

## <a id="inputs-and-outputs"></a>🔌 Inputs And Outputs

A publishable wrapper must own a complete operation, validate inputs, preserve sources, refuse overwrite, run through the isolated worker, return a stable contract, and include a reproducible example of its output.

## <a id="failure-modes"></a>🆘 Failure Modes

Do not publish interfaces whose correctness depends on hidden mutable parser state, raw XML nodes, private subprocess protocols, unrestricted network calls, unverified model output, or developer-only reporting.

## <a id="supporting-apis"></a>🧰 Supporting APIs

Supporting-only categories include atom/bond builders, coordinate transforms, XML node helpers, tokenizers, individual peak/ion algorithms, Office package internals, and parser state models. Legacy pipelines may remain behind a guarded high-level wrapper when no current replacement exists.

## <a id="do-not-use-directly"></a>🆘 Do Not Use Directly

- Raw atom/bond construction as a chemistry source.
- `_chemscript_server` or another private protocol.
- LLM correction/refinement as truth.
- Network CAS/OCSR without explicit policy and bounded transport.
- Developer audits, verification reports, or duplicate internals as user tools.
- `reaction_image_to_cdxml` because candidate ordering and reactant/product assignment are not reliably supported.
