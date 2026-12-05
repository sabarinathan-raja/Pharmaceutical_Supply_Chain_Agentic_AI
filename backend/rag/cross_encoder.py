
from sentence_transformers import CrossEncoder
from typing import Any


class EvidenceReranker:

    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
    ):
        self.model = CrossEncoder(model_name)

    def rerank(
        self,
        query: str,
        documents: list[dict[str, Any]],
        top_k: int = 5,
    ) -> list[dict[str, Any]]:

        if not documents:
            return []

        pairs = [
            (query, item.get("text", ""))
            for item in documents
        ]

        scores = self.model.predict(pairs)

        ranked = []

        for item, score in zip(documents, scores):
            ranked.append({
                **item,
                "rerank_score": float(score),
            })

        return sorted(
            ranked,
            key=lambda item: item["rerank_score"],
            reverse=True,
        )[:top_k]
