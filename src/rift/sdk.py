"""Typed synchronous REST client. HTTP errors retain status, request ID and JSON details."""

from types import TracebackType
from typing import Any, Self

import httpx
from pydantic import TypeAdapter

from .contracts import (
    Answer,
    Assemble,
    Change,
    Consolidate,
    Context,
    Contract,
    Document,
    Fact,
    ForgetConversation,
    Graph,
    GraphQuery,
    Indexed,
    Job,
    Memory,
    Recall,
    Results,
    Run,
    Search,
    Space,
)


class Client:
    def __init__(
        self,
        url: str = "http://127.0.0.1:8000",
        namespace: str = "default",
        key: str | None = None,
        timeout: float = 90,
        transport: httpx.BaseTransport | None = None,
    ):
        TypeAdapter(Space).validate_python(namespace)
        self.http = httpx.Client(
            base_url=f"{url.rstrip('/')}/v1/{namespace}/",
            timeout=timeout,
            transport=transport,
            headers={"Authorization": "Bearer " + key} if key else {},
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def close(self) -> None:
        self.http.close()

    def _request(
        self, path: str, body: Contract | None = None, method: str = "POST", **params: Any
    ) -> Any:
        r = self.http.request(method, path, json=body.model_dump() if body else None, params=params)
        r.raise_for_status()
        return r.json() if r.content else None

    def ingest(self, doc: Document) -> Indexed:
        return Indexed.model_validate(self._request("documents", doc))

    def documents(self, source: str | None = None) -> list[Indexed]:
        return TypeAdapter(list[Indexed]).validate_python(
            self._request("documents", None, "GET", **({"source": source} if source else {}))
        )

    def remove_source(self, document_id: str) -> None:
        """Remove all indexed versions using the current document ID."""
        if len(document_id) != 32 or any(ch not in "0123456789abcdef" for ch in document_id):
            raise ValueError("Invalid document ID")
        self._request("documents/" + document_id, method="DELETE")

    def enqueue(self, doc: Document) -> Job:
        return Job.model_validate(self._request("jobs", doc))

    def job(self, key: str) -> Job:
        return Job.model_validate(self._request("jobs/" + key, method="GET"))

    def search(self, request: Search) -> Results:
        return Results.model_validate(self._request("search", request))

    def graph(self, request: GraphQuery) -> Graph:
        return Graph.model_validate(self._request("graph", request))

    def assemble(self, request: Assemble) -> Context:
        return Context.model_validate(self._request("context", request))

    def infer(self, request: Run) -> Answer:
        return Answer.model_validate(self._request("infer", request))

    def forget_conversation(self, key: str) -> None:
        self._request("conversations/forget", ForgetConversation(conversation_id=key))

    def remember(self, fact: Fact) -> Memory:
        return Memory.model_validate(self._request("memory", fact))

    def read(self, key: str) -> Memory:
        return Memory.model_validate(self._request("memory/" + key, method="GET"))

    def recall(self, request: Recall) -> list[Memory]:
        return TypeAdapter(list[Memory]).validate_python(self._request("memory/search", request))

    def update(self, key: str, change: Change) -> Memory:
        return Memory.model_validate(self._request("memory/" + key, change, "PUT"))

    def delete(self, key: str, version: int) -> None:
        self._request("memory/" + key, method="DELETE", version=version)

    def consolidate(self, request: Consolidate) -> Memory:
        return Memory.model_validate(self._request("memory/consolidate", request))
