
from typing import Any


class CitationBuilder:

    @staticmethod
    def build(
        evidence: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:

        citations = []

        for index, item in enumerate(evidence, start=1):
            citations.append({
                "citation_id": f"E{index}",
                "document_id": item.get("document_id"),
                "version": item.get("version"),
                "page_number": item.get("page_number"),
                "source_file": item.get("source_file"),
                "file_hash": item.get("file_hash"),
                "text": item.get("text"),
                "rerank_score": item.get("rerank_score"),
                "rrf_score": item.get("rrf_score"),
            })

        return citations
