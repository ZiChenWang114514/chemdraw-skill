# 🔒 Security policy

Report a suspected vulnerability privately. Include enough detail for a maintainer to identify the affected tool and reproduce the issue with synthetic data.

## <a id="reporting"></a>📮 Reporting

1. Use the repository's private vulnerability reporting or open a private GitHub security advisory. If neither is available, contact the owner privately through GitHub.
2. Identify the affected version and tool, the expected impact, and whether the issue involves a third-party upload or file overwrite.
3. Include the smallest synthetic reproduction you can share. Keep credentials, private chemistry, laboratory records and exploit details out of public issues. When contacting the owner outside an advisory, omit sensitive attachments.

## <a id="supported-versions"></a>📦 Supported versions

Security fixes target the latest commit on the default branch and the latest GitHub release when one exists. Backports to older snapshots are not guaranteed.

## <a id="security-boundaries"></a>🛡️ Security boundaries

### Files and desktop software

- **Local access.** The Skill runs with its host user's access. MCP tools can read or write files that user can reach. Review paths and use a least-privilege account for untrusted input.
- **Native applications.** ChemDraw, Microsoft Office, Python dependencies and the agent host run in their own normal environments. The repository supplies no sandbox for them.
- **Input documents.** Treat CDXML, Office, RDF, PDF and images as untrusted. Keep dependencies patched and use an isolated environment to open generated files until validation succeeds.
- **Secrets.** Provide API keys and proxy credentials through local secret storage or environment variables.

### Recognition and optional engines

Check the [recognition route](../skill/chemdraw/references/image-visual-review.md) before processing a structure image. The user picks it with `CHEMDRAW_VISION`. The default assisted route allows a local reader or an approved remote service. The native route uses the active model's vision and makes no OCSR request.

Before a remote request, run `cdx.py decimer crop.png --preflight` and check the destination and file digest. Send only the approved crop, using `--confirm-upload` on the command line or `confirm_upload=true` in the API. Keep offline and no-upload work local. Choosing an engine does not grant upload permission.

Optional local prediction engines verify downloads against pinned SHA-256 values and run offline with `HF_HUB_OFFLINE`. Some load PyTorch checkpoints that can execute code, so install them from the pinned sources. The remote DECIMER service follows the upload rule above. Engine results are labelled as predictions. [Engine reference](../skill/chemdraw/references/engines.md)

### Remote MCP

Streamable HTTP binds to loopback by default. Listening on another interface requires a bearer token and an allowed Host configuration. Use an encrypted private network or an HTTPS reverse proxy to provide transport encryption.

The public `/health` endpoint exposes process status. Authenticated `/metrics` uses fixed tool and status labels. Keep molecule strings, filenames, document text and request parameters out of metrics. [Remote operations](../skill/chemdraw/references/operations.md#remote-http-only-when-asked)
