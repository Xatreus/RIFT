import base64
import io
import json
import sys

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from rift.context import assemble
from rift.contracts import Document, Fault, Run
from rift.inference import generate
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


@pytest.mark.parametrize("provider", ["ollama", "compatible"])
async def test_provider_request_contract(config, provider):
    config.provider = provider
    q = Run(query="Trace the path", window=612, reserve=128)
    ctx = assemble(q)

    def simulate(req):
        data = json.loads(req.content)
        assert data["prompt"] == ctx.prompt
        if provider == "ollama":
            assert data["options"]["num_predict"] == 128 and data["raw"]
            return httpx.Response(200, json={"response": "sample"})
        assert req.url.path == "/completions" and data["max_tokens"] == 128
        return httpx.Response(200, json={"choices": [{"text": "sample"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(simulate)) as c:
        assert await generate(c, config, q, ctx) == "sample"
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as c:
        with pytest.raises(Fault, match="provider"):
            await generate(c, config, q, ctx)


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
