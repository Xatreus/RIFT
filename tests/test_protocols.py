import base64
import io
import sys

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from rift.contracts import Document
from rift.ingest import decode


async def test_stdio_contract():
    server = StdioServerParameters(
        command=sys.executable, args=["-c", "from rift.mcp import main; main()"]
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        info = await session.initialize()
        assert info.serverInfo.name == "RIFT"
        tools = await session.list_tools()
        assert {t.name for t in tools.tools} == {"assemble", "search", "infer", "graph", "recall"}


@pytest.mark.parametrize("strategy", ["fusion", "extractive"])
def test_inference_offline(api, strategy, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr("socket.socket.connect", fail)
    monkeypatch.setattr(httpx.AsyncClient, "send", fail)
    body = {
        "query": "Compare Atlas and Orion",
        "route": strategy,
        "items": [
            {"category": "evidence", "source": "atlas.md", "text": "Meridian owns Atlas."},
            {"category": "evidence", "source": "orion.md", "text": "Orion runs on Delta."},
            {"category": "graph", "text": "Meridian owns Atlas"},
            {"category": "history", "text": "Atlas has no owner."},
        ],
    }
    data = api.post("/v1/a/infer", json=body).json()
    assert data["strategy"] == strategy
    answers = set(data["answer"].splitlines())
    expected = {"Meridian owns Atlas. [atlas.md]", "Orion runs on Delta. [orion.md]"}
    assert answers <= expected and len(answers) == (2 if strategy == "fusion" else 1)
    assert api.post("/v1/a/infer", json={**body, "route": "model"}).status_code == 422
    for change in ({"query": "Jupiter"}, {"reserve": 26}):
        reply = api.post("/v1/a/infer", json={**body, **change}).json()
        assert reply["answer"] == "Insufficient evidence."


def test_never_quote_a_budget_cutoff(api):
    body = {
        "query": "Atlas",
        "window": 240,
        "reserve": 54,
        "items": [{"category": "evidence", "text": "Atlas is " + ("very " * 30) + "small."}],
    }
    response = api.post("/v1/a/infer", json=body).json()
    assert response["answer"] == "Insufficient evidence."
    assert "truncated" in [p["reason"] for p in response["context"]["selected"]]


def test_remove_source_and_invalidate(api):
    root = "/v1/a/"
    doc = {"source": "first", "content": "Atlas uses Orion."}
    first = api.post(root + "documents", json=doc).json()["id"]
    doc["content"] = "Meridian owns Atlas."
    current = api.post(root + "documents", json=doc).json()["id"]
    assert api.delete(root + "documents/" + first).status_code == 404
    assert api.delete("/v1/b/documents/" + current).status_code == 404
    q = {"query": "Who owns Atlas?"}
    assert "Meridian" in api.post(root + "infer", json=q).json()["answer"]
    assert api.post(root + "infer", json=q).json()["cached"]
    assert api.delete(root + "documents/" + current).status_code == 204
    assert not api.get(root + "documents?source=first").json()
    assert not api.post(root + "graph", json={}).json()["edges"]
    after = api.post(root + "infer", json=q).json()
    assert not after["cached"] and not after["retrieval"]["hits"]
    assert after["answer"] == "Insufficient evidence."


def test_read_pdf_with_title():
    writer = PdfWriter()
    page = writer.add_blank_page(width=240, height=240)
    writer.add_metadata({"/Title": "Service notes"})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 140 Td (Atlas uses Orion.) Tj ET")
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    page[NameObject("/Contents")] = stream
    buf = io.BytesIO()
    writer.write(buf)
    text, metadata = decode(
        Document(format="pdf", source="notes", content=base64.b64encode(buf.getvalue()).decode())
    )
    assert "Atlas uses Orion." in text and metadata["pages"] == "1"
    assert metadata["title"] == "Service notes"


def test_filtered_search_and_budget(api):
    url = "/v1/a/"
    for team in ("east", "west"):
        assert api.post(
            url + "documents",
            json={"source": team, "content": "Atlas uses Orion.", "metadata": {"team": team}},
        ).is_success
    r = api.post(url + "search", json={"query": "Atlas", "filters": {"team": "east"}}).json()
    assert [h["source"] for h in r["hits"]] == ["east"]
    body = {
        "query": "Atlas",
        "window": 170,
        "reserve": 20,
        "items": [{"category": "tool", "text": "test " * 50}],
    }
    ctx = api.post(url + "context", json=body).json()
    assert len(ctx["prompt"].encode()) == ctx["consumed"] <= 150
