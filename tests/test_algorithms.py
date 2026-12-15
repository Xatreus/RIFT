import base64
import io

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pypdf import PdfWriter

from rift.context import assemble
from rift.contracts import Assemble, Document, Fault, Piece, Search
from rift.ingest import decode, split
from rift.retrieval import fuse
from rift.vectors import Encoder, dot, hash_features


@given(st.integers(145, 1100), st.lists(st.text(min_size=1, max_size=160), max_size=12))
@settings(deadline=None, max_examples=120)
def test_budget(window, items):
    pieces = [Piece(category="tool", text=s + "x") for s in items]
    a = assemble(Assemble(window=window, reserve=16, items=pieces, query="q"))
    assert a.consumed == sum(a.usage.values()) == len(a.prompt.encode())
    assert a.consumed + a.remaining + 16 == window
    assert len(a.selected) + len(a.discarded) == 2 + len(pieces)


def test_compression():
    d = Piece(category="working", text="Banana " * 300 + ". Delta is here.")
    c = assemble(Assemble(items=[d, d], window=300, reserve=100, query="Delta"))
    assert c.discarded[0].reason == "duplicate"
    assert c.compression_ratio < 1 and "Delta is here" in c.prompt


@pytest.mark.parametrize(
    ("format", "content", "expected"),
    [
        ("html", "<title>ABC</title><script>skip</script><b>Delta</b>", "Delta"),
        ("json", '{"a":"Delta"}', "Delta"),
        ("csv", "name,age\nDelta,18", "name = Delta"),
        ("md", "# Delta", "Delta"),
        ("txt", "plain text", "plain"),
    ],
)
def test_formats(format, content, expected):
    result, tags = decode(Document(format=format, content=content, source="a"))
    assert expected in result and "skip" not in result and tags["format"] == format


def test_pdf():
    out = io.BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(width=500, height=500)
    pdf.write(out)
    with pytest.raises(Fault, match="No readable"):
        decode(
            Document(
                source="empty", format="pdf", content=base64.b64encode(out.getvalue()).decode()
            )
        )


@pytest.mark.parametrize("strategy", ["semantic", "recursive"])
def test_parents(config, strategy):
    d = Document(
        source="a",
        strategy=strategy,
        chunk_size=8,
        overlap=2,
        content=" ".join(str(i) + "." for i in range(80)),
    )
    chunks = split(d.content, d, Encoder(config))
    assert len(set(x[0] for x in chunks)) == 3
    assert set(d.content.split()) == set(w for _, s in chunks for w in s.split())


def test_fusion():
    a = hash_features("risk", 384)
    assert dot(a, a) == pytest.approx(1.0)
    for alg in ("rrf", "weighted"):
        result = fuse({"a": 1, "b": 2}, {"a": 1, "c": 0.1}, Search(query="a", fusion=alg), 10)
        assert max(result, key=result.get) == "a"
