# RIFT
**Retrieval, Inference & Fusion Technology**

[![CI](https://github.com/Xatreus/RIFT/actions/workflows/ci.yml/badge.svg)](https://github.com/Xatreus/RIFT/actions/workflows/ci.yml) · [Getting started](#run-locally) · [API & SDK](docs/integration.md) · [Benchmarks](benchmarks/README.md) · [Deployment](docs/deployment.md) · [Apache 2.0](LICENSE)

RIFT gives applications one API for indexing documents, finding evidence, traversing relationships, storing scoped memories and building prompts within a budget. Each search exposes its scoring components. Each inference returns the evidence and the exact serialized context sent to the selected provider.

The default configuration runs on CPU with SQLite, a signed feature hash and extractive sentence selection. It works offline after installation. The neural profile adds Sentence Transformers and a cross-encoder. For generated prose, connect Ollama or a compatible completions server.

![RIFT graph explorer showing the sample Atlas service notes and their provenance](docs/graph.png)

The screenshot uses the three fictional service notes available through **Index sample notes** in a new namespace. The application starts empty.

## Where RIFT fits

An AI agent decides what to do next. RIFT supplies the infrastructure that an agent or an ordinary application can call. For example, an incident assistant can ask which services depend on Delta, follow the graph to the source sentences, then inspect exactly which evidence survived the context budget. RIFT never autonomously plans or executes tools.

| Use case | Provider key |
| --- | --- |
| Indexing, search, graph exploration, memory and local cited extracts | None |
| Local neural search and cross-encoder ranking | None for the public models in the guide. Download weights once |
| Local Ollama text generation | None for a local server running a downloaded model |
| Hosted text generation | Depends on the endpoint. Supply its credential to the backend through **RIFT_PROVIDER_KEY** |

Production clients authenticate to RIFT separately. Never put a model-provider key in the browser. Read the [single-host guide](docs/deployment.md#single-host-production-profile) and [security boundaries](SECURITY.md) before sharing a service.

## Run locally

Install Python 3.12 and [uv](https://docs.astral.sh/uv/). Skip the clone and directory change if you already have a checkout. The project pins direct runtime dependencies and includes the transitive lock.

~~~sh
git clone https://github.com/Xatreus/RIFT.git
cd RIFT
uv sync --frozen
uv run --frozen rift migrate
uv run --frozen rift serve
~~~

Open [the API reference](http://127.0.0.1:8000/docs). The service listens on loopback. No environment file, external server or credential is needed. Run migrations from the same directory as the API when using a relative SQLite path.

From a second terminal in the same checkout, try a complete write and read cycle.

~~~sh
uv run --frozen python examples/quickstart.py
uv run --frozen rift --namespace demo search "Who owns Atlas?" --mode adaptive
uv run --frozen rift --namespace demo graph "Orion"
uv run --frozen rift --namespace demo infer "What runs on Delta?"
~~~

To inspect the same data visually, install Node 24 with npm and start the [Next.js](https://nextjs.org/docs/app/getting-started/installation) console.

~~~sh
cd apps/web
npm ci
npm run dev
~~~

Open [the console](http://127.0.0.1:3000), select the namespace control at the top right and enter **demo**. Select Orion, inspect the source sentences, then search for Delta in Retrieval. Context shows the selected text and the budget by category. Alternatively, start in a new namespace and index the sample notes.

### Docker

~~~sh
docker compose --profile web up --build
~~~

The API container migrates the database before serving. If another app uses port 8000, set **RIFT_PORT=18160** in your shell before starting Compose. The console will still find the API over the internal network. The named volume persists across restarts. More profiles and operational requirements appear in [Deployment](docs/deployment.md).

## Integrate

~~~python
from rift.contracts import Document, Fact, Run, Search
from rift.sdk import Client

with Client(namespace="manuals") as rift:
    rift.ingest(Document(source="services.md", format="md",
                         content="Atlas uses Orion. Orion runs on Delta."))
    result = rift.search(Search(query="What uses Orion?", mode="graph"))
    print(result.hits[0].terms, result.hits[0].path)
    rift.remember(Fact(key="current_task", text="Map the Atlas deployment."))
    run = rift.infer(Run(query="Where does Orion run?", window=2048, reserve=256))
    print(run.answer, run.context.usage)
~~~

Use the same contracts over HTTP. For example, after indexing the demo, send a request to the graph endpoint.

~~~sh
curl -s http://127.0.0.1:8000/v1/demo/graph -H 'Content-Type: application/json' \
  -d '{"mode":"traverse","query":"Atlas","hops":2}'
~~~

For MCP, launch **rift-mcp** from the installed environment with standard input/output transport. Set **RIFT_URL**, **RIFT_NAMESPACE** and optionally **RIFT_API_KEY** on the client process. The server exposes search, graph, assemble, recall and infer. [API and SDK guide](docs/integration.md) covers durable jobs, memory updates, authorization and MCP configuration.

## Engineering notes

| Area | Implementation |
| --- | --- |
| Retrieval | Per-chunk inverted postings, query-time BM25 statistics, cosine similarity, RRF or weighted fusion, adaptive retries and optional cross-encoder ranking |
| Context | Reserved generation space, category shares, sentence compression, recency, deduplication and final serialized prompt count |
| Knowledge | Versioned graph evidence, typed predicates, acronym resolution, NetworkX paths and community summaries |
| Memory | Working, episodic and approved semantic records, TTL, consolidation, optimistic updates, quotas and temporal recall |
| Inference | Provider selection, bounded result cache, optional routing classifier, promotion and rollback |
| Operations | Alembic, independently deployable ingestion worker, request IDs, Prometheus, Grafana, optional OTLP, container and Helm profiles |

Read [Architecture](docs/architecture.md), [Measured retrieval results](benchmarks/README.md), [Build status](BUILD_STATUS.md) and [Contributing](CONTRIBUTING.md). RIFT is an early release. Benchmark scope, deployment checks and remaining limitations are documented there.

## License

[Apache License 2.0](LICENSE). External models and datasets retain their own terms and are downloaded separately.
