# RIFT
**Retrieval, Inference & Fusion Technology**

[![CI](https://github.com/Xatreus/RIFT/actions/workflows/ci.yml/badge.svg)](https://github.com/Xatreus/RIFT/actions/workflows/ci.yml) · [Getting started](#run-locally) · [API & SDK](docs/integration.md) · [Benchmarks](benchmarks/README.md) · [Deployment](docs/deployment.md) · [Apache 2.0](LICENSE)

**[Try RIFT in your browser](https://xatreus.github.io/abdul-rahman-portfolio/rift/)** · [Open the standalone files](apps/playground/) · [Release notes](CHANGELOG.md)

RIFT is a local retrieval and context engine for AI applications. Index your documents, ask a question and see the passages behind the answer. Every response from the inference API includes the assembled prompt, the evidence it used and the input budget. RIFT needs no hosted AI service or model API key.

## Ask your files

Open a README, notes or a CSV in the [browser edition](https://xatreus.github.io/abdul-rahman-portfolio/rift/). RIFT starts with a short summary. Click a citation to read the original lines, then copy the answer or download it as plain text.

| Try this | What you get |
| --- | --- |
| **How do I run it?** in the sample project | The instruction and its adjacent command block, even if the command omits the search term |
| **Find commands** | Examples from your files, displayed as text. Review them before running anything |
| **Action items** or **Dates** | Lines from your notes that contain task or date cues |
| **Average sales** or **Highest temperature** | Per-file calculations on complete numeric CSV columns, with links to the rows |
| **Build a prompt** | An optional byte-limited set of excerpts and citations to use in another tool |

The browser edition uses whole terms, BM25, trigram similarity and reciprocal rank fusion to select passages. It quotes evidence and calculates CSV values locally. It cannot check live weather or answer questions outside the files. Always verify excerpts against their sources.

**Privacy.** GitHub Pages serves the public app and [logs visitor IP addresses](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection). Files and queries stay in the tab. Only the theme preference is saved. Reloading clears your work. For offline use, download the source ZIP, extract it and open **apps/playground/index.html**. See [data handling and limits](SECURITY.md#browser-edition).

## Full engine

The full Python engine adds versioned storage, local inference, graph traversal, memory and developer interfaces. The default CPU setup works offline after installation with SQLite and a signed feature hash. The optional neural profile downloads public encoder weights once and performs scoring locally.

![RIFT graph explorer showing the sample Atlas service notes and their provenance](docs/graph.png)

The screenshot uses the three fictional service notes available through **Index sample notes** in a new namespace. The application starts empty.

## Where RIFT fits

An AI agent decides what to do next. RIFT supplies the infrastructure that an agent or an ordinary application can call. For example, an incident assistant can ask which services depend on Delta, follow the graph to the source sentences, then inspect exactly which evidence survived the context budget. RIFT never autonomously plans or executes tools.

The engine quotes matching text and can combine up to three cited passages. For example, **Who owns Atlas?** returns a passage such as `Meridian owns Atlas. [gateway.md@1#0]` from the sample notes. The citation identifies the source, version and chunk. Check the evidence before acting on an answer. RIFT does not write free-form completions.

**Access keys** protect the self-hosted API. The local default needs none. Shared deployments require a separate RIFT key for each namespace. Read the [single-host guide](docs/deployment.md#single-host-production-profile) and [security boundaries](SECURITY.md) before sharing a service.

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

Open [the console](http://127.0.0.1:3000), select the namespace control at the top right and enter **demo**. Select Orion, inspect the source sentences, then search for Delta in Retrieval. Context lets you select single-passage extraction or multi-passage fusion and inspect the byte budget. Use **Add document** to import text, Markdown, HTML, CSV, JSON or a text PDF up to 4 MB. The **Sources** tab can remove a source and all its indexed versions. Alternatively, start in a new namespace and index the sample notes.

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
| Context | Reserved output space, category shares, sentence compression, recency, deduplication and final serialized prompt count |
| Knowledge | Versioned graph evidence, typed predicates, acronym resolution, NetworkX paths and community summaries |
| Memory | Working, episodic and approved semantic records, TTL, consolidation, optimistic updates, quotas and temporal recall |
| Inference | Cited extraction, multi-source fusion, bounded result cache, optional routing classifier, promotion and rollback |
| Operations | Alembic, independently deployable ingestion worker, request IDs, Prometheus, Grafana, optional OTLP, container and Helm profiles |

Read [Architecture](docs/architecture.md), [Measured retrieval results](benchmarks/README.md), [Build status](BUILD_STATUS.md) and [Contributing](CONTRIBUTING.md). The production profile targets a single private host. Benchmark scope, deployment checks and remaining limitations are documented there.

## License

[Apache License 2.0](LICENSE). External models and datasets retain their own terms and are downloaded separately.

## Follow-up questions

Run `rift migrate` before serving the updated API. Migration 0002 adds a separate conversations table. The Context tab offers **Save up to four exchanges**. The standalone file playground instead keeps follow-ups in the tab and resets them when the files change.

```sh
rift infer "Who owns Atlas?" --remember --route extractive
rift infer "What does it run on?" --conversation-id ID_FROM_FIRST_RESPONSE --route fusion
rift forget-conversation ID_FROM_FIRST_RESPONSE
```

For `POST /v1/{ns}/infer` or the SDK, set `remember` to true to start and pass the returned `conversation_id` on follow-ups. Without either field, requests stay independent. Keep the same namespace, filters, system prompt, graph and fact-memory settings. A changed model route or window reuses the conversation and gets a new cache scope. The latest question remains intact. Earlier turns help locate evidence and compete for the history budget. They cannot supply citations. Only supported answers advance the conversation.

The API stores up to four question and answer excerpts (600 and 900 characters per turn) in the configured database. Each namespace has up to `RIFT_MEMORY_QUOTA` conversations, separate from its fact quota. Conversations expire after `RIFT_WORKING_TTL` seconds (default 3600) or sooner if a recalled fact expires. Expired records are excluded from reads and cleaned on the next conversation write in that namespace. Removing a referenced source or fact invalidates dependent chats. Use **New chat**, `Client.forget_conversation(id)` or POST the ID as `conversation_id` to `/v1/{ns}/conversations/forget` to remove a chat immediately. A missing or expired chat returns 404 and conflicting writes return 409. Keep IDs private and apply your database backup retention policy.
