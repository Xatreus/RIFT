import os

from mcp.server.fastmcp import FastMCP

from .contracts import (
    Answer,
    Assemble,
    Context,
    Graph,
    GraphQuery,
    Memory,
    Recall,
    Results,
    Run,
    Search,
)
from .sdk import Client

server = FastMCP("RIFT")


def connect() -> Client:
    return Client(
        os.getenv("RIFT_URL", "http://127.0.0.1:8000"),
        os.getenv("RIFT_NAMESPACE", "default"),
        os.getenv("RIFT_API_KEY"),
    )


@server.tool()
def search(request: Search) -> Results:
    """Find evidence with attributed scores."""
    with connect() as c:
        return c.search(request)


@server.tool()
def graph(request: GraphQuery) -> Graph:
    """Inspect entities and relationship paths."""
    with connect() as c:
        return c.graph(request)


@server.tool()
def recall(request: Recall) -> list[Memory]:
    """Recall visible facts in this server's namespace."""
    with connect() as c:
        return c.recall(request)


@server.tool()
def assemble(request: Assemble) -> Context:
    """Build an auditable prompt within a token budget."""
    with connect() as c:
        return c.assemble(request)


@server.tool()
def infer(request: Run) -> Answer:
    """Run inference with context, graph and memory."""
    with connect() as c:
        return c.infer(request)


def main() -> None:
    server.run(transport="stdio")
