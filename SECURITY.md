# Security and operations

Use a maintained release of RIFT behind a trusted TLS endpoint. The default local profile is for a single developer. Keep it on loopback. Use the [production profile](docs/deployment.md#single-host-production-profile) for shared services.

## Reporting

Use GitHub private vulnerability reporting if enabled or contact the repository owner privately. Include the version, deployment mode, impact and a minimal reproduction with synthetic data. Do not include credentials, real user prompts, production database exports or sensitive logs in a public issue.

## Browser edition

The GitHub Pages workspace is a public, static site. [GitHub logs IP addresses](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection). The browser edition uses no backend, third-party scripts, analytics, account or model key. It reads files only when you select, drop or paste them. It renders file content as text and blocks scripted connections through its content security policy. It stores only a theme preference. Browser extensions, someone with access to an open tab, or compromised site code could still read data. Use a trusted local copy for sensitive work. Keep secrets out of notes.

Reload to clear the workspace. Downloaded files, copied text, browser history and any data you share with other tools are outside the app's control. Source text and commands may be misleading or unsafe. Review highlighted lines and their context before using them.

- Up to 12 UTF-8 files totaling 256 KB and 6,000 passages. Text, Markdown, CSV, JSON and logs are supported. PDFs require the self-hosted engine.
- CSV summaries work on comma-delimited tables with unique headers, at most 128 columns and one record per line. Use complete decimal columns with no unit symbols, up to 15 integer digits and eight fractional digits. Missing or mixed values prevent calculation for that column. Means use up to four additional decimal places and indicate rounding. Minimums and maximums link to the first matching row. Results stay separate by file.
- Source matches use lexical heuristics. Ranking can omit important passages or assign the wrong meaning to similar terms. Use the citations to check the original text.

## Boundaries

- Namespace keys grant full data access within a namespace. Keep different tenants on separate keys. Give the MCP client only its assigned key. The service has no per-document permissions within a namespace.
- The inference engine processes context locally. Optional model weights and tokenizer files can require initial downloads. Preload assets, restrict egress and review configured telemetry destinations before processing sensitive text. The browser edition has no data API and uses a content security policy that blocks outbound connections.
- Removing an indexed source deletes its SQL documents, chunks, postings and edges, including previous versions. Drain outstanding indexing jobs first. A new write can recreate a source. Job receipts, independent memories, backups, copies exported by clients and cached answers have separate retention. The namespace revision invalidates cached answers on deletion. Production answer caching defaults to off.
- Treat indexed documents, tool responses and generated content as untrusted data. Validate any external action separately. Run parsers in isolated workers and restrict outbound network access to approved dependencies.
- Rotate credentials after suspected exposure. Revoke the old namespace key, restart all API replicas and review access logs. Rotate database and Redis credentials in their own stores before updating the application. A new environment file alone does not rotate a persisted database password.
- Keep environment files, backups and local caches outside source control. Limit Docker access to trusted operators. Preserve the credentials and encryption keys needed to restore backups.
