from pathlib import Path

from rift.contracts import Document, Fact, Run, Search
from rift.sdk import Client

with Client(namespace="demo") as rift:
    content = Path(__file__).with_name("atlas.md").read_text(encoding="utf8")
    print(rift.ingest(Document(source="atlas.md", content=content, format="md")))
    rift.remember(Fact(key="request", text="Inspect the Atlas deployment."))
    print(rift.search(Search(query="What runs on Delta?", mode="graph")))
    print(rift.infer(Run(query="Who owns Atlas?")).answer)
