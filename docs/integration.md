# Integration guide

Start the API as described in the [README](../README.md). Open **/docs** for interactive schemas and **/openapi.json** for the machine-readable contract. Operational routes are **/health**, **/ready** and **/metrics**.

All data routes use **/v1/{namespace}**. Namespace names contain up to 63 lowercase letters, digits, hyphens or underscores and start with a letter or digit. Requests and responses are JSON. Include the bearer header when authentication is enabled. The response contains **X-Request-ID**. Error objects have an integer status and message under **error**.

| Method and relative path | SDK call | Purpose |
| --- | --- | --- |
| POST /documents | ingest | Publish a version synchronously |
| GET /documents | documents | List active sources or supply a source to list versions |
| DELETE /documents/{id} | remove_source | Remove all indexed versions by current document ID |
| POST /jobs | enqueue | Return an ingestion job and HTTP 202 |
| GET /jobs/{id} | job | Inspect attempts, result and error |
| POST /search | search | Rank by bm25, dense, hybrid, graph, rerank or adaptive |
| POST /graph | graph | Explore local, global, relationship, traverse or hybrid mode |
| POST /context | assemble | Budget explicitly supplied items |
| POST /infer | infer | Retrieve, assemble and extract cited evidence locally |
| POST /memory | remember | Write a fact |
| GET /memory/{id} | read | Read one live memory |
| POST /memory/search | recall | Filter, rank or list memories |
| PUT /memory/{id} | update | Replace with expected_version |
| DELETE /memory/{id}?version=N | delete | Remove the expected version |
| POST /memory/consolidate | consolidate | Create an episodic summary |

## Durable indexing and memory

~~~python
import time
from rift.sdk import Client
from rift.contracts import Document, Fact, Change, Recall, Consolidate, GraphQuery

with Client(namespace="guide") as rift:
    job = rift.enqueue(Document(source="events.txt", content="Orion uses Delta."))
    for _ in range(60):
        job = rift.job(job.id)
        if job.status in {"done", "failed"}:
            break
        time.sleep(1)
    if not job.result:
        raise RuntimeError(job.error or "Still processing")
    print(rift.graph(GraphQuery(mode="global", revision=job.result.revision)))
    item = rift.remember(Fact(key="incident", text="Index delayed", ttl=600))
    item = rift.update(item.id, Change(key="incident", text="Index recovered",
                                       expected_version=item.version))
    episode = rift.consolidate(Consolidate(ids=[item.id], key="incident-log",
                                            outcome="Backfill succeeded"))
    print(rift.recall(Recall(query="backfill", tier="episodic")))
    rift.delete(item.id, item.version)
~~~

To remove a source, list the current documents and supply the active ID to **remove_source**. Expect HTTP 204 on success. A stale ID, unknown ID or ID from another namespace returns 404. Removal deletes every indexed version and its graph evidence. Drain pending writes first and review [retention](../SECURITY.md#boundaries).

Use a stable source name across versions. Supported formats are txt, md, csv, json, html and pdf. Encode PDF bytes as a single base64 string in **content**, or use the CLI. A source changing metadata or chunk policy creates a new version. Metadata is a flat string dictionary. Filters are exact matches combined with AND. Filters apply to evidence and graph documents. Disable **memory** for requests that should exclude namespace-wide memories.

## Picking an inference path

Choose **extractive** for the best matching excerpt, **fusion** for up to three complementary excerpts or **auto** for rule-based or classifier routing. For example, run **rift --namespace demo infer "What runs on Delta?" --route fusion**. A passage must share a meaningful query term and fit with its citation. Inspect **retrieval.insufficient** and the selected context before relying on results. Treat indexed text as untrusted data.

As of 0.3 the **strategy** field replaces **provider** in the response. **model** identifies the local sentence selection algorithm. Requests for the old **model** route receive HTTP 422. The service does not forward prompts to a model server. The default limit of 4,096 bytes includes a 512-byte output reserve.

For the context endpoint, supply **query**, **system**, **window**, **reserve**, and an **items** array. Optional categories are history, evidence, graph, working, episodic, semantic and tool. Pass history oldest first. Relevance, importance and reliability are in [0,1]. **shares** changes soft category allocations. **naive** enables the in-order packing baseline. The two BPE tokenizer options are **cl100k_base** and **o200k_base**. First use can require downloading the encoding tables.

## MCP

Run the API separately. RIFT uses the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk). An example stdio client entry follows. Use an absolute checkout path. Omit secrets from checked-in files and supply any credential via client-managed environment injection.

~~~json
{
  "mcpServers": {
    "rift": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/rift", "run", "--frozen", "rift-mcp"],
      "env": {"RIFT_URL": "http://127.0.0.1:8000", "RIFT_NAMESPACE": "demo"}
    }
  }
}
~~~

Each tool receives a nested **request** matching the corresponding REST contract. The MCP process fixes the namespace and provides no document or memory mutation tools.
