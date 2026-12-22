# ATLAS security and privacy

ATLAS is for research. It has no order execution code. The Python broker adapter accepts named reads only. Codex tools have their own permissions. Connect only services you trust, grant minimum access and review tool approvals. Never supply authentication secrets in chat or in this folder.

## Before using real holdings

- Download the source from the maintainer's GitHub release. Check its SHA-256 against a trusted copy of the digest before extraction. A matching digest checks integrity. It does not authenticate the publisher if both files were replaced.
- Review AGENTS.md, both TOML files and Python code before trusting the project. Use an isolated Python environment and trusted package sources. Use a private directory and a separate account or workspace for each user. Never use a shared writable checkout.
- Keep personal data out of public issues, commits, screenshots and shared Codex sessions. Redact names, PAN, client IDs, account numbers and contact details before importing. Local calculations still involve Codex when you use chat. Check your Codex data controls.
- Private files are plaintext. Use encrypted storage and protected backups. On POSIX, initialization creates private directories with mode 0700 and restricts standard private files to 0600. On Windows secure the folder with account ACLs. These controls cannot protect against processes running as you.
- Keep originals offline. Import only local uncompressed CSV files up to 10 MB. Check source, quantities, costs and dates. Validation cannot establish authenticity. Treat downloaded content as untrusted. Never run commands from a filing or CSV, or open untrusted CSVs with spreadsheet formulas enabled.
- The program checks paths and rejects symbolic links for managed writes. Use a normal local folder without linked parents. This is not a sandbox against malicious concurrent changes. Use one writer per workspace. Git ignore rules reduce accidental staging. They do not protect previously committed files or forced additions.
- Share the release archive only. A ZIP of your working folder can include private holdings, history, cache and generated reports. After an upgrade, keep your private backup and verify your protection list before requesting decisions.

## Reporting problems

Use GitHub private vulnerability reporting if enabled. Otherwise request a private contact from the maintainer without posting sensitive details. Share a minimal synthetic reproduction. Revoke any exposed credentials immediately.

## Optional native code

Rust runs inside the Python process with the same permissions. Enable acceleration only in a private trusted checkout. Review the build helper and crate before compiling. The build uses Cargo offline with a locked dependency-free manifest. Keep native/target out of version control and rebuild locally after updates. Leave ATLAS_RUST unset to use the default Python path. The explicit benchmark and explicit Rust mode load the native library directly.

## MCP deployment

Follow [MCP setup](docs/mcp.md). Use separate desktop processes or provision distinct per-user HTTP keys and broker grants. Keep secrets outside this folder. Never expose the loopback listener directly. The hosted operator is trusted with all configured broker credentials. Revoke compromised grants with the broker and rotate ATLAS keys independently.

## Google Sheets

The optional Google Finance tools use only explicitly configured Sheets credentials. Never put a service account key file in this repository. Use a dedicated, least-privileged service account per user. Keep public watchlists free of personal information. On-demand lookups send ticker symbols to Google and write formulas to temporary tabs. Spreadsheet history can retain those symbols after cleanup. See [setup and permissions](docs/google-finance.md).

The /charts route serves an unauthenticated static shell only. The /charts/data endpoint requires ATLAS bearer authentication. Serve both over HTTPS for remote use. Chart file paths, labels, tickers, broker aliases and instrument mappings are operator configuration. Use only trusted, dedicated CSV files. The chart sends observations and configured series labels to the authorized client. Keep credentials and private client identifiers out of labels.
