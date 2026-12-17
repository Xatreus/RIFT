# Architecture and design choices

RIFT is a modular Python service with one transactional database. The service, worker, SDK, CLI and MCP entry point ship in the same wheel. Keeping contracts and SQL metadata together allows the local and cluster paths to exercise the same indexing code.

~~~mermaid
flowchart LR
  A[Applications] --> B[SDK or MCP]
  B --> C[FastAPI]
  UI[Next.js console] --> C
  C --> D[Ingestion queue]
  D --> W[Worker]
  W --> E[Versioned SQL index]
  C --> E
  E --> R[BM25 and cosine]
  E --> G[NetworkX graph]
  E --> M[Memory recall]
  R --> F[Fusion and reranking]
  F --> T[Context assembly]
  G --> T
  M --> T
  T --> I[Routing and cache]
  I --> L[Local single or multi-passage extraction]
~~~

## Index publication

An ingestion request uses a stable source identifier. SHA-256 over decoded text identifies the content. A second fingerprint includes source, metadata, format, chunk policy and embedding version. Replaying the same input for the same active source returns its ID. Identical passages across different sources remain separately traceable in storage. Search collapses identical normalized passages.

PDF input is base64. The reader extracts an existing text layer. Markdown, CSV, JSON and HTML each have a distinct normalization path. Splitting uses parent sections of four target chunk sizes, with recursive boundary selection inside each section. Semantic mode promotes low-similarity sentence boundaries. Overlap stops at a parent boundary. Every hit carries a parent grouping ID and ordinal.

Parsing and embedding happen off the event loop before the write transaction. The writer serializes on the namespace, rechecks the fingerprint, retires the old active version and commits the document, postings, vectors, graph edges and revision together. Other sources are untouched. Older source versions remain available for provenance. Readers use SQLite transactions or PostgreSQL repeatable-read snapshots. Re-ingest affected sources when changing the embedding identity. Incompatible vectors cause a conflict response.

A queued job starts with an atomic SQL claim. PostgreSQL workers skip locked jobs. Each claim increments an attempt number and takes a five-minute lease. The active worker renews the lease every 30 seconds while it owns the attempt. The worker verifies ownership and commits the successful job acknowledgement in the same transaction as the index. Failed validation ends a job. Unexpected failures retry up to three processing attempts. Expired leases are reclaimable. The API can poll inline or leave the queue to separate workers. Multiple writes to the same source are ordered by commit. Split oversized inputs and monitor pending jobs and worker health.

## Search

For a filtered corpus of N chunks, the term contribution is

~~~text
idf = log(1 + (N - df + 0.5) / (df + 0.5))
BM25(t) = idf × tf × (k1 + 1) / (tf + k1 × (1 - b + b × length / average_length))
~~~

The API returns the contributions by term. The offline encoder projects words, adjacent pairs and boundary trigrams into a signed, normalized vector. This measures lexical similarity. A configured Sentence Transformer supplies learned semantic embeddings. See the [cross-encoder interface](https://www.sbert.net/docs/cross_encoder/usage/usage.html) for the separate pairwise prediction stage. SQLite performs an exact dot-product scan. PostgreSQL uses [pgvector](https://github.com/pgvector/pgvector) cosine distance with HNSW and iterative scans. Approximate results may differ. Cosine candidates below the cutoff are omitted.

RRF combines weighted reciprocal ranks with constant 60 and scales rank one to one. Weighted fusion instead combines peak-normalized BM25 and positive cosine. Pools scale with query length, requested results and rerank depth. Adaptive queries split conjunctions, simplify terms and expand weak initial evidence with terms from leading passages. A retry count and elapsed-time check bound additional retrieval steps. Reranking mixes the normalized pair score with the fused score. The local fallback measures term coverage and proximity. The latency gate controls starting extra work. It cannot interrupt an in-flight model batch.

Confidence combines top-passage query coverage and cosine. Treat it as a heuristic. Consumers can reject insufficient results or inspect individual hits before generating.

## Graph

Rules extract named spans and predicates, with labeled co-occurrence as a fallback. Names use Unicode normalization and case folding. Acronym merges require a unique multiword expansion in the visible snapshot. Edges retain direction, evidence, source version and chunk ID. Neighborhood traversal treats links as undirected for reachability. Communities use greedy modularity. Summaries select observed relationships and preserve their wording. Local and relationship modes are one hop. Global mode prioritizes high-degree entities. Traverse mode exposes shortest paths. Hybrid mode seeds traversal with vector hits.

A historical graph chooses the last version of each source at or before the requested namespace revision. Memory writes also advance that clock. Hybrid vector seeding requires the current graph. The in-memory graph is rebuilt per request and intended for modest corpora.

## Context and memory

The assembler protects system and user content, reserves output space and rejects an impossible budget. It scores optional pieces by weighted relevance, lexical density, recency, importance and reliability divided by a length penalty. It favors matching sentences across several long evidence sources, protects shares for represented categories, redistributes spare capacity and compresses overlong pieces. History retains chronology. High-scoring pieces sit near the prompt boundaries. The API returns original cost, final cost, decisions and reasons. Compression ratio is final input divided by the original framed cost of selected items.

The default unit is a UTF-8 byte, a conservative proxy for common byte-based tokenizers. Two explicit BPE encodings are available. The final prompt including labels and whitespace is recounted in the chosen units. The reported invariant is **consumed + remaining + reserve = window**. Select the correct encoding for the target model and allow room for any server-injected text.

Working memory expires after an hour by default. Episodic consolidation keeps the first sentence of each event plus its outcome. Long-term semantic writes require approval. Keys are unique per namespace and tier. A conflicting write requires an explicit versioned update. This handles keyed contradictions. Unrelated keys are never automatically reconciled. Recall weights positive similarity, importance and exponential recency by 0.60, 0.25 and 0.15 respectively. Time filters apply to the last update. Reads exclude expired rows immediately and writes purge them within the namespace.

## Inference

A request retrieves evidence, expands graph context, recalls memory and assembles a prompt. Local extraction scores query term coverage, context utility and versioned document evidence. The fusion path rewards new query terms and penalizes overlap and repeated sources among the top 100 candidates. It returns up to three lines and counts citations against the output reserve. Pieces cut mid-sentence by the budget are excluded. Matching is lexical, so a related passage can still fail to answer the question. A classifier can override the default automatic choice between these two local paths.

Exact cache keys include the query, selected context, namespace revision, model configuration and budget. A process-local 256-entry LRU can optionally reuse results for similar queries within an identical context scope. Redis shares exact results between processes. Cache checks occur after assembly so TTL changes and retrieval results are observed before reuse. Semantic caching can conflate distinct questions. Keep the default threshold of 1.0 to disable approximate reuse. Production enforces exact matching.
