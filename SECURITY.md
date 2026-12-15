# Security and operations

Use a maintained release of RIFT behind a trusted TLS endpoint. The default local profile is for a single developer. Keep it on loopback. Use the [production profile](docs/deployment.md#single-host-production-profile) for shared services.

## Reporting

Use GitHub private vulnerability reporting if enabled or contact the repository owner privately. Include the version, deployment mode, impact and a minimal reproduction with synthetic data. Do not include credentials, real user prompts, production database exports or sensitive logs in a public issue.

## Boundaries

- Namespace keys grant full data access within a namespace. Keep different tenants on separate keys. Give the MCP client only its assigned key. The service has no per-document permissions within a namespace.
- Inference sends assembled context to the selected model endpoint. An operator must approve data transfer to that endpoint and choose retention settings. Keep the extractive provider for wholly local processing.
- Treat indexed documents, tool responses and generated content as untrusted data. Validate any external action separately. Run parsers in isolated workers and restrict outbound network access to approved dependencies.
- Rotate credentials after suspected exposure. Revoke the old namespace key, restart all API replicas and review access logs. Rotate database and Redis credentials in their own stores before updating the application. A new environment file alone does not rotate a persisted database password.
- Keep environment files, backups and local caches outside source control. Limit Docker access to trusted operators. Preserve the credentials and encryption keys needed to restore backups.
