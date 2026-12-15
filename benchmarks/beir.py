"""BEIR-layout evaluator. Input stays local. No model or corpus downloads here."""

import argparse
import asyncio
import csv
import json
import math
import os
import platform
import random
import statistics
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from rift.config import Settings
from rift.context import assemble
from rift.contracts import Assemble, Document, Piece, Search
from rift.db import lifespan_db, migrate, snapshot
from rift.ingest import ingest
from rift.retrieval import search
from rift.vectors import Encoder


def metrics(pred, truth, k):
    ranked = pred[:k]
    relevant = [i for i, x in enumerate(ranked, 1) if truth.get(x, 0) > 0]
    ideal = sorted(truth.values(), reverse=True)[:k]

    def dcg(scores):
        return sum((2**score - 1) / math.log2(i + 2) for i, score in enumerate(scores))

    return {
        "precision": len(relevant) / k,
        "recall": len(relevant) / len(truth),
        "mrr": 1 / relevant[0] if relevant else 0,
        "ndcg": dcg([truth.get(x, 0) for x in ranked]) / dcg(ideal),
    }


def dataset(args):
    def load(name):
        with (args.dataset / (name + ".jsonl")).open(encoding="utf8") as f:
            return {
                str(r["_id"]): (r.get("title", "") + "\n" + r["text"]).strip()
                for r in map(json.loads, f)
            }

    labels = defaultdict(dict)
    with (args.dataset / "qrels/test.tsv").open(encoding="utf8") as f:
        reader = csv.reader(f, delimiter="\t")
        next(reader)
        for q, d, score in reader:
            if int(score) > 0:
                labels[q][d] = int(score)
    corpus = load("corpus")
    queries = load("queries")
    selected = list(labels)[: args.queries or None]
    positives = {doc for q in selected for doc in labels[q]}
    pool = sorted(set(corpus) - positives)
    subset = positives | set(
        random.Random(42).sample(pool, min(args.negatives, len(pool)))
        if args.negatives >= 0
        else pool
    )
    return {d: corpus[d] for d in sorted(subset)}, [(queries[q], labels[q]) for q in selected]


async def evaluate(args):
    cfg = Settings()
    enc = Encoder(cfg)
    docs, questions = dataset(args)
    rows = defaultdict(list)
    async with lifespan_db(cfg) as db:
        for key, content in docs.items():
            await ingest(
                db, "bench", Document(source=key, content=content, chunk_size=512, overlap=24), enc
            )
        for query, truth in questions:
            for mode in ("bm25", "dense", "hybrid", "rerank", "adaptive", "graph"):
                start = time.perf_counter()
                async with snapshot(db) as c:
                    result = await search(
                        c,
                        "bench",
                        Search(query=query, mode=mode, k=min(100, 3 * args.k), latency_ms=60000),
                        enc,
                    )
                elapsed = 1000 * (time.perf_counter() - start)
                ids = list(dict.fromkeys(h.source for h in result.hits))
                rows[mode].append({**metrics(ids, truth, args.k), "ms": elapsed})
                if mode != "hybrid":
                    continue
                pieces = [
                    Piece(
                        source=h.source, text=h.text, category="evidence", relevance=min(h.score, 1)
                    )
                    for h in result.hits
                ]
                for naive in (True, False):
                    start = time.perf_counter()
                    ctx = assemble(
                        Assemble(query=query, items=pieces, window=2048, reserve=256, naive=naive)
                    )
                    used = {x.source for x in ctx.selected}
                    rows["naive" if naive else "optimized"].append(
                        {
                            "ms": 1000 * (time.perf_counter() - start),
                            "input_units": ctx.consumed,
                            "source_recall": len(set(truth) & used) / len(truth),
                        }
                    )

    def summary(samples):
        return {
            **{k: round(statistics.mean(s[k] for s in samples), 5) for k in samples[0]},
            "p95_ms": round(
                sorted(s["ms"] for s in samples)[math.ceil(0.95 * len(samples)) - 1], 4
            ),
        }

    return dict(
        dataset=args.dataset.name,
        questions=len(questions),
        documents=len(docs),
        negative_limit=args.negatives,
        k=args.k,
        embedding=cfg.version,
        reranker=cfg.cross_encoder or "token-proximity",
        platform=platform.platform(),
        python=platform.python_version(),
        results={m: summary(v) for m, v in rows.items()},
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dataset", type=Path)
    p.add_argument("--queries", type=int, default=20, help="0 for full test split")
    p.add_argument("--negatives", type=int, default=100, help="-1 for full corpus")
    p.add_argument("--k", type=int, default=5, choices=range(1, 34))
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["RIFT_DATABASE_URL"] = (
            "sqlite+aiosqlite:///" + (Path(tmp) / "bench.db").as_posix()
        )
        migrate()
        report = json.dumps(asyncio.run(evaluate(args)), indent=2)
        if args.output:
            args.output.write_text(report + "\n", encoding="utf8")
        print(report)
