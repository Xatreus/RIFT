# Security and operations

Use a maintained release of RIFT behind a trusted TLS endpoint. The default local profile is for a single developer. Keep it on loopback. Use the [production profile](docs/deployment.md#single-host-production-profile) for shared services.

## Reporting

Use GitHub private vulnerability reporting if enabled or contact the repository owner privately. Include the version, deployment mode, impact and a minimal reproduction with synthetic data. Do not include credentials, real user prompts, production database exports or sensitive logs in a public issue.

## Boundaries

- Namespace keys grant full data access within a namespace. Keep different tenants on separate keys. Give the MCP client only its assigned key. The service has no per-document permissions within a namespace.
- The inference engine processes context locally. Optional model weights and tokenizer files can require initial downloads. Preload assets, restrict egress and review configured telemetry destinations before processing sensitive text. The browser edition has no data API and uses a content security policy that blocks outbound connections.
- Removing an indexed source deletes its SQL documents, chunks, postings and edges, including previous versions. Drain outstanding indexing jobs first. A new write can recreate a source. Job receipts, independent memories, backups, copies exported by clients and cached answers have separate retention. The namespace revision invalidates cached answers on deletion. Production answer caching defaults to off.
- Treat indexed documents, tool responses and generated content as untrusted data. Validate any external action separately. Run parsers in isolated workers and restrict outbound network access to approved dependencies.
- Rotate credentials after suspected exposure. Revoke the old namespace key, restart all API replicas and review access logs. Rotate database and Redis credentials in their own stores before updating the application. A new environment file alone does not rotate a persisted database password.
- Keep environment files, backups and local caches outside source control. Limit Docker access to trusted operators. Preserve the credentials and encryption keys needed to restore backups.
