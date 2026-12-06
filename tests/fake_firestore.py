"""A small in-memory stand-in for the async Firestore client: only the calls FirestoreRepository makes.

It lets the Firestore code run in unit tests with no emulator, no Java and no network. It also records the shape of
what was asked (sizes of "in" filters, sizes of delete batches) so tests can check Firestore's limits are respected.
The real emulator tests (`pytest -m emulator`) remain the check against Firestore itself.
"""
from collections.abc import AsyncIterator
from typing import Any

from google.api_core.exceptions import NotFound


class FakeSnapshot:
    def __init__(self, reference: "FakeDocument", data: dict[str, Any] | None) -> None:
        self.reference = reference
        self.id = reference.id
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict[str, Any] | None:
        return None if self._data is None else dict(self._data)


class FakeDocument:
    def __init__(self, client: "FakeFirestore", collection: str, doc_id: str) -> None:
        self._client, self._collection, self.id = client, collection, doc_id

    @property
    def _docs(self) -> dict[str, dict[str, Any]]:
        return self._client.data.setdefault(self._collection, {})

    async def set(self, data: dict[str, Any]) -> None:
        self._docs[self.id] = dict(data)

    async def update(self, data: dict[str, Any]) -> None:
        if self.id not in self._docs:
            raise NotFound(f"no document {self._collection}/{self.id}")
        self._docs[self.id].update(data)

    async def get(self) -> FakeSnapshot:
        return FakeSnapshot(self, self._docs.get(self.id))


class FakeQuery:
    def __init__(self, client: "FakeFirestore", collection: str, filters: tuple[Any, ...] = ()) -> None:
        self._client, self._collection, self._filters = client, collection, filters

    def where(self, *, filter: Any) -> "FakeQuery":  # noqa: A002  (the real client's keyword)
        if filter.op_string == "in":
            self._client.in_sizes.append(len(filter.value))
        return FakeQuery(self._client, self._collection, (*self._filters, filter))

    def _matches(self, doc: dict[str, Any]) -> bool:
        for f in self._filters:
            have = doc.get(f.field_path)
            if f.op_string == "==" and have != f.value:
                return False
            if f.op_string == "in" and have not in f.value:
                return False
        return True

    async def stream(self) -> AsyncIterator[FakeSnapshot]:
        for doc_id, doc in list(self._client.data.get(self._collection, {}).items()):
            if self._matches(doc):
                yield FakeSnapshot(FakeDocument(self._client, self._collection, doc_id), doc)


class FakeCollection(FakeQuery):
    def document(self, doc_id: str) -> FakeDocument:
        return FakeDocument(self._client, self._collection, doc_id)


class FakeBatch:
    def __init__(self, client: "FakeFirestore") -> None:
        self._client = client
        self._refs: list[FakeDocument] = []

    def delete(self, ref: FakeDocument) -> None:
        self._refs.append(ref)

    async def commit(self) -> None:
        self._client.batch_sizes.append(len(self._refs))
        for ref in self._refs:
            ref._docs.pop(ref.id, None)


class FakeFirestore:
    def __init__(self) -> None:
        self.data: dict[str, dict[str, dict[str, Any]]] = {}
        self.in_sizes: list[int] = []
        self.batch_sizes: list[int] = []

    def collection(self, name: str) -> FakeCollection:
        return FakeCollection(self, name)

    def batch(self) -> FakeBatch:
        return FakeBatch(self)
