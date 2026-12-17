# Changelog

## 0.3.0

- Added a standalone browser edition for searching local notes and exporting a cited prompt with a byte limit. No account or installation required.
- Removed hosted text generation and model server configuration. Inference now uses single or multi-passage selection on the local CPU. The API returns **strategy** in place of **provider**. See the [upgrade guide](docs/deployment.md#upgrading-to-03).
- Added file import, strategy and budget controls, and guarded removal of all indexed versions of a source. Stale or cross-namespace document IDs cannot remove data.
- Enforced exact answer caching in production. Added offline, retention and browser tests.

## 0.2.0

- Added a tested single-host profile with per-namespace authentication, Redis admission limits, private metrics, bounded requests and isolated containers.
- Added worker lease renewal, health reporting and backlog limits.
- Added an authenticated deployment smoke test and credential generator.

## 0.1.0 · Local prototype

- Added source versioning, hybrid retrieval, optional neural ranking and a persistent graph.
- Added budgeted context assembly, three memory tiers, local sentence extraction and configurable inference servers.
- Added the REST API, SDK, CLI, MCP tools and graph console.
- Added durable ingestion jobs, classifier training and promotion, observability profiles and reproducible retrieval measurements.
