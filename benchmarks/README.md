# Retrieval and context measurements

These are **development sample** results from the [BEIR SciFact test split](https://github.com/beir-cellar/beir). The evaluator takes the first 20 test queries with positive judgments, includes their 19 unique positive documents and samples 100 additional corpus documents with seed 42. The resulting 119-document task is intentionally small. Its results cannot be compared with a complete BEIR run. Unjudged documents are scored as irrelevant.

Both runs used a temporary SQLite database, Python 3.12.16 and CPU execution on Windows. The neural run used four OpenMP threads. Timings reflect single requests on a shared workstation, including the first reranker load. They exclude ingestion, HTTP transport and generation. The machine also performed build and test work. Repeat on an idle target host before making capacity decisions.

| Neural profile, K = 5 | Recall | Precision | MRR | nDCG | Mean ms | P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.950 | 0.210 | 0.879 | 0.893 | 12.9 | 29.6 |
| Dense | 0.950 | 0.210 | 0.925 | 0.932 | 69.2 | 128.8 |
| Hybrid | 0.950 | 0.210 | 0.925 | 0.928 | 58.4 | 97.0 |
| Hybrid + cross-encoder | 0.950 | 0.210 | 0.900 | 0.913 | 2366.5 | 4559.1 |
| Adaptive | 0.950 | 0.210 | 0.900 | 0.913 | 2239.5 | 3311.9 |
| Graph-assisted hybrid | 0.950 | 0.210 | 0.829 | 0.853 | 163.4 | 298.5 |

All six neural-profile methods tied on sample recall. Dense search produced the best nDCG. The reranker increased latency and lowered MRR compared with hybrid. The lightweight profile uses feature hashing and token proximity. Its BM25 Recall@5 was 0.950, compared with 0.825 for hybrid and 0.925 after proximity reranking. Do not assume extra stages improve quality.

[Lightweight results](scifact-sample.json) · [Neural results](scifact-neural.json)

## Context trade-off

The same hybrid candidates are packed in order or selected under a 2,048-byte window with 256 bytes reserved. Source recall counts whether a relevant source ID appears in the selected prompt, including compressed pieces. This proxy cannot establish whether a particular claim survived compression or whether an answer is correct. The sample informed development of the compression policy, so it is not held-out validation.

| Candidates | Policy | Mean source recall | Mean input bytes | Mean assembly ms |
| --- | --- | ---: | ---: | ---: |
| Hash hybrid | Naive | 0.525 | 1459 | 2.45 |
| Hash hybrid | Optimized | 0.600 | 1789 | 5.82 |
| Neural hybrid | Naive | 0.575 | 1511 | 2.37 |
| Neural hybrid | Optimized | 0.600 | 1787 | 6.08 |

The optimized mode retained more sources at the cost of extra bytes and assembly time. Validate downstream answers against an independent labeled set before selecting a production policy.

## Reproduce

Download the [BEIR archive](https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip) and extract it under data. The measured archive SHA-256 is **536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165**. The directory should contain **corpus.jsonl**, **queries.jsonl** and **qrels/test.tsv**. The evaluator creates its own database and never edits the serving index.

~~~sh
uv run --frozen python benchmarks/beir.py data/scifact --output data/lightweight.json
~~~

For neural reproduction, set both model IDs and revisions from [Deployment](../docs/deployment.md), set **OMP_NUM_THREADS=4** and run the following command.

~~~sh
uv run --frozen --extra neural python benchmarks/beir.py data/scifact --output data/neural.json
~~~

The runner overfetches three times K chunks up to 100, deduplicates sources, scores the first K, and computes reciprocal rank within that cutoff. Precision always divides by K. nDCG uses exponential gain and logarithmic discount. For a full run use **--queries 0 --negatives -1**. Expect much higher runtime from repeated local vector scans and graph reconstruction. The same loader accepts other BEIR-layout corpora. For load testing, run **examples/quickstart.py** against a disposable local instance, then **k6 run benchmarks/load.js**.
