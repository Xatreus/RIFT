# RIFT build status

## 0.2.0 · Production profile

The CPU service and the single-host Docker production profile have been exercised locally. No public inference endpoint has been deployed.

| Area | Implemented | Verification |
| --- | --- | --- |
| Foundation | FastAPI, Pydantic, SQLAlchemy, Alembic, health, readiness, request IDs, structured request logs, optional Redis, API keys | Installed a non-editable default environment, migrated twice, indexed and inferred with SQLite |
| Retrieval | Six input formats, versioned per-source indexing, durable jobs, parent grouping, sparse and dense search, weighted fusion, RRF, graph, adaptive queries and reranking | Unit and integration tests, real MiniLM inference and two [SciFact sample runs](benchmarks/README.md) |
| Context | Nine categories, budget checks, protected mandatory pieces, compression, deduplication, audit trail and baseline | Hypothesis budget checks, 30 additional multilingual windows for each of cl100k_base and o200k_base |
| Graph | Predicate extraction, co-occurrence, provenance, entity merging, historical snapshots, traversal, communities and interactive exploration | Multi-hop and historical tests, React Flow browser test |
| Memory | Three persistent tiers, TTL, recall, approval checks, consolidation, quotas, conflict handling and versioned writes | Restart, isolation, quota, expiration and stale-update tests |
| Inference | Extractive CPU path, Ollama and compatible adapters, cache, routing classifier | Real local extraction. Provider payloads and error handling tested with simulated HTTP transports |
| Lifecycle | Dataset and artifact digests, training, shared SQL registry, promotion, rollback, feature-shift report and optional MLflow logging | Local classifier, promotion and rollback tests. Logged a router artifact to a local MLflow file store with the fictional examples |
| Interfaces | REST, Python SDK, CLI, MCP stdio, Next.js console | Live SDK quickstart, MCP negotiation and tool discovery, production web build, Playwright graph, retrieval and prompt inspection with a mobile overflow check |
| Deployment | Compose profiles, pgvector schema and ANN path, Redis exact cache, Prometheus, Grafana, OTLP, Helm and Terraform | Compose parsing, Helm lint and resource rendering, Terraform initialization without backend and validation |

### Checks run

- Python 3.12.16 on Windows. Ruff formatting and lint, strict mypy on 21 source files, and 40 passing pytest cases. Starlette emitted a deprecation warning for its current HTTPX test client integration.
- A fresh runtime-only install successfully loaded the packaged migration and ran the API. The Python wheel includes the engine, SDK, CLI, migration and MCP server. The web app and deployment files are in the source tree.
- Clean npm installation with Node 24, TypeScript and Next.js production build. The graph screenshot was captured from the live console with explicitly indexed sample notes.
- Feature hash and real CPU Sentence Transformer embeddings tested separately. The cross-encoder processed actual query and passage pairs. Sample-level results are development measurements. Source retention is a proxy and does not measure generated answer correctness.

### Single-host deployment verification

- Built and ran the API, worker and standalone Next.js container with PostgreSQL 17, pgvector and Redis. The production smoke test passed through the live API and console proxy. Authentication, metadata filters, all six retrieval modes, worker indexing and cross-namespace denial were exercised.
- Confirmed that documents and semantic memory survived an API and worker restart. Verified Redis rate limiting and a Retry-After response. A short test with four concurrent clients returned evidence for all 40 hybrid queries against one indexed source. This was a functional concurrency check.

### Remaining verification and limits

- Kubernetes, GPU acceleration, Grafana and OTLP delivery have not been exercised end to end. The Docker checks are local and do not establish an availability guarantee or a production capacity target.
- No live text-generation server was connected. A compatible endpoint must support raw completions. The default extractor quotes evidence and the default hash encoder is lexical. Learned semantic retrieval requires the neural profile.
- The graph extractor uses English naming and relationship rules. It misses implicit relations. Acronym resolution and co-occurrence can be wrong. NetworkX rebuilds the requested graph from SQL. SQLite vector scans, SQL posting aggregation and memory ranking target individual developers and modest corpora.
- Memory conflicts are resolved by key and version. Semantic approval is a caller-provided assertion. Upstream applications must enforce meaningful user consent. The API has no built-in tenant identity service. Use namespace-specific credentials for shared environments.
- The model lifecycle manages the routing classifier. Deployment of generative model weights remains external. Object storage, Neo4j and GitOps controllers are optional extensions and are not bundled.
- Published latency figures come from a shared development machine. Time gates do not cancel model batches. The worker renews its five-minute lease while processing. Model cold starts and large inputs can require smaller submissions or pre-warmed caches.
