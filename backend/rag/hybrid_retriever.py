
from datetime import date
from typing import Any, Optional

from backend.rag.bm25_retriever import BM25Retriever
from backend.rag.dense_retriever import DenseRetriever
from backend.rag.rrf_fusion import ReciprocalRankFusion
from backend.rag.opensearch_retriever import OpenSearchBM25Retriever


class HybridRetriever:

    def __init__(
        self,
        bm25: Optional[BM25Retriever],
        dense: DenseRetriever,
        fusion: Optional[ReciprocalRankFusion] = None,
        opensearch: Optional[OpenSearchBM25Retriever] = None,
    ):
        self.bm25 = bm25
        self.dense = dense
        self.fusion = fusion or ReciprocalRankFusion()
        self.opensearch = opensearch

        if self.bm25 is None and self.opensearch is None:
            raise ValueError(
                "At least one lexical retriever is required"
            )

    @staticmethod
    def is_applicable(
        item: dict[str, Any],
        jurisdiction: str,
        product_gtin: str,
        as_of_date: date,
    ) -> bool:

        if item.get("approval_status") != "APPROVED":
            return False

        if item.get("jurisdiction") != jurisdiction:
            return False

        product_scope = item.get("product_scope") or []

        if product_scope and product_gtin not in product_scope:
            return False

        effective_from = item.get("effective_from")

        if not effective_from:
            return False

        try:
            if isinstance(effective_from, str):
                effective_from = date.fromisoformat(
                    effective_from[:10]
                )

            if as_of_date < effective_from:
                return False

            effective_to = item.get("effective_to")

            if effective_to:
                if isinstance(effective_to, str):
                    effective_to = date.fromisoformat(
                        effective_to[:10]
                    )

                if as_of_date > effective_to:
                    return False

        except (ValueError, TypeError):
            return False

        return True

    def search(
        self,
        query: str,
        jurisdiction: str,
        product_gtin: str,
        as_of_date: date,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:

        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        if not isinstance(as_of_date, date):
            raise TypeError("as_of_date must be a date")

        candidate_count = max(top_k * 3, top_k)

        # 1. Lexical retrieval: OpenSearch or BM25.
        if self.opensearch is not None:
            lexical_results = self.opensearch.search(
                query=query,
                top_k=candidate_count,
                jurisdiction=jurisdiction,
                product_gtin=product_gtin,
                as_of_date=as_of_date,
            )

            lexical_source = "opensearch_bm25"

        elif self.bm25 is not None:
            lexical_results = self.bm25.search(
                query,
                top_k=candidate_count,
            )

            lexical_source = "bm25"

        else:
            lexical_results = []
            lexical_source = "lexical"

        # 2. Dense retrieval: Qdrant.
        dense_results = self.dense.search(
            query,
            top_k=candidate_count,
            jurisdiction=jurisdiction,
        )

        # 3. Governance validation for lexical evidence.
        lexical_results = [
            item
            for item in lexical_results
            if self.is_applicable(
                item,
                jurisdiction,
                product_gtin,
                as_of_date,
            )
        ]

        # 4. Governance validation for dense evidence.
        dense_results = [
            item
            for item in dense_results
            if self.is_applicable(
                item,
                jurisdiction,
                product_gtin,
                as_of_date,
            )
        ]

        # 5. Reciprocal Rank Fusion.
        return self.fusion.fuse(
            [
                lexical_results,
                dense_results,
            ],
            top_k=top_k,
            source_names=[
                lexical_source,
                "qdrant_dense",
            ],
        )

    def search_exact_identifier(
        self,
        identifier: str,
        identifier_type: Optional[str],
        jurisdiction: str,
        product_gtin: str,
        as_of_date: date,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:

        if self.opensearch is None:
            raise RuntimeError(
                "Exact identifier search requires OpenSearch"
            )

        if not identifier or not identifier.strip():
            raise ValueError("identifier cannot be empty")

        if not jurisdiction or not product_gtin:
            raise ValueError(
                "Jurisdiction and product_gtin are required"
            )

        if not isinstance(as_of_date, date):
            raise TypeError("as_of_date must be a date")

        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        results = self.opensearch.search_exact_identifier(
            identifier=identifier,
            identifier_type=identifier_type,
            top_k=top_k,
            jurisdiction=jurisdiction,
            product_gtin=product_gtin,
            as_of_date=as_of_date,
        )

        # 6. Defense-in-depth governance validation.
        return [
            item
            for item in results
            if self.is_applicable(
                item,
                jurisdiction,
                product_gtin,
                as_of_date,
            )
        ]
