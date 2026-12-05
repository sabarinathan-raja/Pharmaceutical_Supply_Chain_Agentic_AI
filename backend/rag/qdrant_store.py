
from pathlib import Path
from typing import Any
from uuid import uuid5, NAMESPACE_URL

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
    DatetimeRange,
)


COLLECTION_NAME = "regulatory_evidence"


class QdrantEvidenceStore:

    def __init__(
        self,
        vector_size: int,
        storage_path: str = "./qdrant_regulatory",
        collection_name: str = COLLECTION_NAME,
    ):
        self.collection_name = collection_name
        Path(storage_path).mkdir(parents=True, exist_ok=True)

        self.client = QdrantClient(path=storage_path)

        collections = {
            item.name
            for item in self.client.get_collections().collections
        }

        if collection_name not in collections:
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(
                    size=vector_size,
                    distance=Distance.COSINE,
                ),
            )

    @staticmethod
    def make_point_id(chunk: dict[str, Any]) -> str:
        identity = "|".join([
            str(chunk["document_id"]),
            str(chunk["version"]),
            str(chunk["file_hash"]),
            str(chunk["page_number"]),
            str(chunk["chunk_index"]),
        ])

        return str(uuid5(NAMESPACE_URL, identity))

    def upsert(
        self,
        chunks: list[dict[str, Any]],
        vectors: list[list[float]],
    ) -> int:

        if len(chunks) != len(vectors):
            raise ValueError("Chunks and vectors count mismatch")

        points = []

        for chunk, vector in zip(chunks, vectors):
            payload = dict(chunk)
            payload.pop("text", None)
            payload["text"] = chunk["text"]

            points.append(
                PointStruct(
                    id=self.make_point_id(chunk),
                    vector=vector,
                    payload=payload,
                )
            )

        if points:
            self.client.upsert(
                collection_name=self.collection_name,
                points=points,
                wait=True,
            )

        return len(points)

    def search(
        self,
        vector: list[float],
        limit: int = 10,
        jurisdiction: str | None = None,
    ) -> list[dict[str, Any]]:

        conditions = []

        if jurisdiction:
            conditions.append(
                FieldCondition(
                    key="jurisdiction",
                    match=MatchValue(value=jurisdiction),
                )
            )

        query_filter = Filter(must=conditions) if conditions else None

        response = self.client.query_points(
            collection_name=self.collection_name,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )

        return [
            {
                "id": str(point.id),
                "score": float(point.score),
                **(point.payload or {}),
            }
            for point in response.points
        ]

    def scroll_all(self, batch_size: int = 256):
        offset = None

        while True:
            records, offset = self.client.scroll(
                collection_name=self.collection_name,
                limit=batch_size,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )

            for record in records:
                yield {
                    "id": str(record.id),
                    **(record.payload or {}),
                }

            if offset is None:
                break

    def close(self):
        self.client.close()
