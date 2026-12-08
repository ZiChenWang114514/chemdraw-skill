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

For an image-recognition task, the Skill uploads the task images and relevant crops to remote DECIMER with `confirm_upload=true`, without a second prompt. Explicit offline or no-upload instructions disable this route. The low-level API requires the caller to set the flag. The user is responsible for task authorization and service terms.

Optional local prediction engines verify downloads against pinned SHA-256 values and run offline with `HF_HUB_OFFLINE`. Some load PyTorch checkpoints that can execute code, so install them from the pinned sources. The remote DECIMER service follows the upload rule above. Engine results are labelled as predictions. [Engine reference](../skill/chemdraw/references/engines.md)

### Remote MCP

Streamable HTTP binds to loopback by default. Listening on another interface requires a bearer token and an allowed Host configuration. Use an encrypted private network or an HTTPS reverse proxy to provide transport encryption.

The public `/health` endpoint exposes process status. Authenticated `/metrics` uses fixed tool and status labels. Keep molecule strings, filenames, document text and request parameters out of metrics. [Remote operations](../skill/chemdraw/references/operations.md#remote-http-only-when-asked)
