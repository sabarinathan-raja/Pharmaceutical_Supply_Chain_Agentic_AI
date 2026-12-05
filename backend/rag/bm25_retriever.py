
import re
from typing import Any

from rank_bm25 import BM25Okapi


class BM25Retriever:

    def __init__(self):
        self.documents: list[dict[str, Any]] = []
        self.tokenized_documents: list[list[str]] = []
        self.index = None

    @staticmethod
    def tokenize(text: str) -> list[str]:
        return re.findall(
            r"[a-zA-Z0-9._:/-]+",
            text.lower(),
        )

    def build(self, documents: list[dict[str, Any]]):
        self.documents = documents or []

        self.tokenized_documents = [
            self.tokenize(item.get("text", ""))
            for item in self.documents
        ]

        valid_documents = [
            index
            for index, tokens in enumerate(self.tokenized_documents)
            if tokens
        ]

        self.valid_document_indices = valid_documents

        valid_tokens = [
            self.tokenized_documents[index]
            for index in valid_documents
        ]

        self.index = (
            BM25Okapi(valid_tokens)
            if valid_tokens
            else None
        )

    def search(
        self,
        query: str,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:

        if self.index is None or not self.documents:
            return []

        if top_k <= 0:
            return []

        query_tokens = self.tokenize(query)

        if not query_tokens:
            return []

        scores = self.index.get_scores(query_tokens)

        ranked = []

        for local_index, score in enumerate(scores):
            original_index = self.valid_document_indices[
                local_index
            ]

            document_tokens = set(
                self.tokenized_documents[original_index]
            )

            matched_terms = sorted(
                set(query_tokens) & document_tokens
            )

            # Ignore documents without any query-term match.
            if not matched_terms:
                continue

            ranked.append({
                "document": self.documents[original_index],
                "score": float(score),
                "matched_terms": matched_terms,
            })

        ranked.sort(
            key=lambda item: (
                len(item["matched_terms"]),
                item["score"],
            ),
            reverse=True,
        )

        results = []

        for item in ranked[:top_k]:
            results.append({
                **item["document"],
                "bm25_score": item["score"],
                "matched_terms": item["matched_terms"],
            })

        return results
