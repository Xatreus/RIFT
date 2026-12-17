"""Budget the serialized prompt, including separators and source attributions."""

import re
from collections import defaultdict
from collections.abc import Callable

from .contracts import Assemble, Context, Decision, Fault, Piece
from .vectors import words


def counter(name: str) -> Callable[[str], int]:
    if name == "bytes":
        return lambda s: len(s.encode())
    import tiktoken

    codec = tiktoken.get_encoding(name)
    return lambda s: len(codec.encode_ordinary(s))


def render(d: Decision) -> str:
    origin = f" | {d.source}" if d.source else ""
    return f"[{d.category}{origin}]\n{d.text}\n\n"


def assemble(q: Assemble) -> Context:
    count = counter(q.tokenizer)
    cap = q.window - q.reserve
    wanted = set(words(q.query))

    def decision(i: int, p: Piece) -> Decision:
        terms = words(p.text)
        density = len(set(terms)) / max(len(terms), 1)
        w = q.weights
        n = count(p.text)
        value = (
            w.density * density
            + w.recency * 2 ** (-p.age_hours / 168)
            + w.importance * p.importance
            + w.reliability * p.reliability
            + w.relevance * p.relevance
        ) / (1 + n / 128) ** w.cost
        d = Decision(
            index=i,
            source=p.source,
            text=p.text,
            category=p.category,
            score=value,
            tokens=0,
            original_tokens=0,
            reason="selected",
        )
        d.tokens = d.original_tokens = count(render(d))
        return d

    system = decision(-2, Piece(category="system", text=q.system))
    user = decision(-1, Piece(category="user", text=q.query))
    selected: list[Decision] = []
    discarded: list[Decision] = []

    def order(items: list[Decision]) -> list[Decision]:
        if q.naive:
            return [system, *items, user]
        history = sorted([d for d in items if d.category == "history"], key=lambda d: d.index)
        rest = sorted([d for d in items if d.category != "history"], key=lambda d: d.score)
        # Place the top two pieces close to opposite boundaries.
        return [system, *rest[-2:-1], *history, *rest[:-2], *rest[-1:], user]

    def size(items: list[Decision]) -> int:
        return count("".join(render(d) for d in order(items)))

    available = cap - size([])
    if available < 0:
        raise Fault(422, "System and request exceed input budget")

    ranked = [decision(i, p) for i, p in enumerate(q.items)]
    if not q.naive:
        ranked.sort(key=lambda d: (-d.score, -d.index if d.category == "history" else d.index))
    seen: set[str] = set()
    pending: list[Decision] = []
    for d in ranked:
        key = " ".join(d.text.casefold().split())
        if key in seen and not q.naive:
            d.reason = "duplicate"
            discarded.append(d)
        else:
            seen.add(key)
            pending.append(d)
    weights = {
        "history": 0.15,
        "tool": 0.1,
        "working": 0.1,
        "episodic": 0.08,
        "semantic": 0.12,
        "graph": 0.1,
        "evidence": 0.35,
        **q.shares,
    }
    total = sum(weights[k] for k in {d.category for d in pending}) or 1
    spent: dict[str, int] = defaultdict(int)

    def fits(d: Decision) -> bool:
        return size([*selected, d]) <= cap

    # Avoid spending an entire evidence allocation on the first long source.
    # Keep a query-matching sentence from several sources when the pool overflows.
    evidence = [d for d in pending if d.category == "evidence"]
    allowance = available * weights["evidence"] / total
    if not q.naive and len(evidence) > 1 and sum(d.tokens for d in evidence) > allowance:
        target = max(64, int(allowance / min(len(evidence), 4)))
        for piece in evidence:
            if piece.tokens <= target:
                continue
            sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", piece.text) if s.strip()]
            if len(sentences) < 2:
                continue
            ranked_fragments = sorted(
                enumerate(sentences),
                key=lambda pair: -len(set(words(pair[1])) & wanted) / max(1, len(pair[1])) ** 0.3,
            )
            keep: dict[int, str] = {}
            length = 0
            for index, sentence in ranked_fragments:
                cost = count(sentence) + 1
                if not keep or length + cost <= target:
                    keep[index] = sentence
                    length += cost
            if len(keep) < len(sentences):
                piece.text = " ".join(keep[i] for i in sorted(keep))
                piece.reason = "compressed"
                piece.tokens = count(render(piece))

    # Round one protects each active category. Round two loans unused space by merit.
    if not q.naive:
        for d in pending.copy():
            if spent[d.category] + d.tokens <= available * weights[d.category] / total and fits(d):
                selected.append(d)
                spent[d.category] += d.tokens
                pending.remove(d)
    for d in pending:
        if fits(d):
            selected.append(d)
            continue
        if not q.naive and cap - size(selected) > count(render(d)) - count(d.text) + 6:
            fragments = re.split(r"(?<=[.!?])\s+|\n+", d.text)
            best = max(fragments, key=lambda x: len(set(words(x)) & wanted) / max(1, len(x)) ** 0.3)
            lo, hi = 0, len(best)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                trial = d.model_copy(update={"text": best[:mid]})
                if fits(trial):
                    lo = mid
                else:
                    hi = mid - 1
            if lo >= min(8, len(best)) and lo > 0:
                trial = d.model_copy(
                    update={
                        "text": best[:lo],
                        "reason": "truncated" if lo < len(best) else "compressed",
                    }
                )
                if fits(trial):
                    selected.append(trial)
                    continue
        d.reason = "budget"
        discarded.append(d)
    prompt = ""
    used = 0
    usage: dict[str, int] = defaultdict(int)
    final = order(selected)
    for d in final:
        prompt += render(d)
        n = count(prompt)
        d.tokens = n - used
        usage[d.category] += d.tokens
        used = n
    if used > cap:
        raise Fault(422, "Serialized prompt exceeds budget")
    return Context(
        prompt=prompt,
        selected=final,
        discarded=discarded,
        usage=dict(usage),
        consumed=used,
        remaining=cap - used,
        compression_ratio=used / sum(d.original_tokens for d in final),
        tokenizer=q.tokenizer,
    )
