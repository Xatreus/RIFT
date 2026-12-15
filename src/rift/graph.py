import re
import unicodedata
from collections import defaultdict
from typing import Any

import networkx as nx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from .contracts import Edge, Fault, Graph, GraphQuery, Node, Tags
from .db import revision
from .schema_v1 import chunks, docs, edges
from .vectors import words

NAME = r"[A-Z][\w+#-]*(?:[ \t]+[A-Z][\w+#-]*){0,3}"
ENTITY = re.compile(rf"\b{NAME}\b")
LINK = re.compile(
    rf"\b({NAME})\s+((?i:depends on|is part of|is owned by|is connected to|is based in|works (?:at|for|with)|built by|runs on|stores in|is a|uses|owns|leads|manages|supports|routes to|calls|powers|indexes|connects to|serves|feeds|maintains|requires|developed|founded|hosts|runs|contains|integrates with|deploys|joined|created|built|located in))\s+({NAME})"
)


def canonical(label: str) -> str:
    return re.sub(r"[^\w+#]+", " ", unicodedata.normalize("NFKC", label).casefold()).strip()


def clean(label: str) -> str:
    return re.sub(r"^(?:The|An|A) ", "", label.strip())


def extract(body: str) -> list[tuple[str, str, str, str]]:
    triples: set[tuple[str, str, str, str]] = set()
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", body):
        links = [(clean(m[1]), m[2].casefold(), clean(m[3])) for m in LINK.finditer(sentence)]
        if not links:
            names = list(
                dict.fromkeys(
                    clean(x)
                    for x in ENTITY.findall(sentence)
                    if x not in ("The", "This", "It", "We", "I", "An", "A")
                )
            )
            links = [(left, "co-occurs", r) for left, r in zip(names, names[1:], strict=False)]
            if len(names) == 1:
                links = [(names[0], "mentioned", names[0])]
        for left, rel, right in links:
            triples.add((left[:120], rel, right[:120], sentence[:400]))
    return sorted(triples)


def active(ns: str, filters: Tags) -> list[Any]:
    return [
        docs.c.ns == ns,
        docs.c.active.is_(True),
        *(docs.c.tags[k].as_string() == v for k, v in filters.items()),
    ]


async def graph(c: AsyncConnection, ns: str, q: GraphQuery, seeds: set[str] | None = None) -> Graph:
    latest = await revision(c, ns)
    cond = active(ns, q.filters)
    if q.revision is not None:
        if q.mode == "hybrid":
            raise Fault(422, "Vector seeds require the live graph")
        if q.revision > latest:
            raise Fault(422, "Unknown revision")
        versions = (
            select(func.max(docs.c.revision))
            .where(docs.c.ns == ns, docs.c.revision <= q.revision)
            .group_by(docs.c.source)
        )
        cond[1] = docs.c.revision.in_(versions)
        latest = q.revision
    stmt = (
        select(edges, docs.c.source, docs.c.version)
        .join_from(edges, chunks, edges.c.chunk == chunks.c.id)
        .join(docs, docs.c.id == chunks.c.doc)
        .where(*cond)
        .order_by(docs.c.source, chunks.c.position, edges.c.start, edges.c.end)
    )
    if q.relation:
        stmt = stmt.where(edges.c.relation == q.relation.casefold())
    links: list[Edge] = []
    labels: dict[str, str] = {}
    sources: dict[str, set[str]] = defaultdict(set)
    network: nx.Graph[str] = nx.Graph()
    initial: set[str] = set()
    for r in await c.execute(stmt):
        a, b = canonical(r.start), canonical(r.end)
        for key, name in [(a, r.start), (b, r.end)]:
            labels.setdefault(key, name)
            sources[key].add(r.source)
            network.add_node(key)
            if seeds and r.chunk in seeds:
                initial.add(key)
        if a != b:
            network.add_edge(a, b)
            links.append(
                Edge(
                    start=a,
                    end=b,
                    relation=r.relation,
                    source=r.source,
                    version=r.version,
                    chunk=r.chunk,
                    evidence=r.evidence,
                )
            )
    aliases: dict[str, list[str]] = defaultdict(list)
    for key in labels:
        if " " in key:
            aliases["".join(t[0] for t in key.split())].append(key)
    mapping = {
        x: v[0] for x, v in aliases.items() if len(v) == 1 and x in labels and labels[x].isupper()
    }
    if mapping:
        network = nx.relabel_nodes(network, mapping)
        for x, y in mapping.items():
            sources[y].update(sources[x])
            if x in initial:
                initial.add(y)
        for e in links:
            e.start = mapping.get(e.start, e.start)
            e.end = mapping.get(e.end, e.end)
        network.remove_edges_from(list(nx.selfloop_edges(network)))
    question = canonical(q.query)
    query_words = set(words(question))
    for key in network:
        if question and (
            question in key or f" {key} " in f" {question} " or set(words(key)) & query_words
        ):
            initial.add(key)
    initial.update(y for x, y in mapping.items() if x in question.split())
    initial.intersection_update(network)
    order = sorted(network, key=lambda n: (-network.degree[n], n))
    paths: dict[str, list[str]]
    if q.mode == "global" or (not question and q.mode == "relationship"):
        paths = {n: [n] for n in order}
    elif initial:
        paths = nx.multi_source_dijkstra_path(
            network, sorted(initial), cutoff=1 if q.mode in ("local", "relationship") else q.hops
        )
        paths = dict(sorted(paths.items(), key=lambda item: (len(item[1]), item[0])))
    else:
        paths = {}
    visible = list(paths)[: q.limit]
    sub = network.subgraph(visible)
    communities = (
        list(nx.community.greedy_modularity_communities(sub))
        if sub.number_of_edges()
        else [{n} for n in visible]
    )
    group = {n: i for i, members in enumerate(communities) for n in members}
    shown = [e for e in links if e.start in sub and e.end in sub and e.start != e.end]
    summaries = []
    for i, members in enumerate(communities):
        facts = [
            f"{labels[e.start]} {e.relation} {labels[e.end]}"
            for e in shown
            if group[e.start] == i and group[e.end] == i
        ]
        summaries.append(
            ". ".join(list(dict.fromkeys(facts))[:4])
            or ", ".join(labels[x] for x in sorted(members))
        )
    nodes = [
        Node(
            id=n,
            label=labels[n],
            kind="acronym" if labels[n].isupper() else "entity",
            sources=sorted(sources[n]),
            community=group[n],
            path=paths[n],
        )
        for n in visible
    ]
    return Graph(
        nodes=nodes,
        edges=shown[: q.limit * 6],
        summaries=summaries,
        revision=latest,
        truncated=len(paths) > q.limit or len(shown) > q.limit * 6,
    )
