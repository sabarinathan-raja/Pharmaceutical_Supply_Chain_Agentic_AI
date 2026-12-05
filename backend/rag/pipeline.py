
import os
from datetime import date
from pathlib import Path
from typing import Any, Callable

from backend.rag.document_loader import DocumentLoader
from backend.rag.document_validator import DocumentValidator
from backend.rag.document_registry import DocumentRegistry
from backend.rag.document_security import DocumentSecurityScanner
from backend.rag.chunking import DocumentChunker
from backend.rag.embedding_service import EmbeddingService
from backend.rag.qdrant_store import QdrantEvidenceStore
from backend.rag.bm25_retriever import BM25Retriever
from backend.rag.dense_retriever import DenseRetriever
from backend.rag.hybrid_retriever import HybridRetriever
from backend.rag.rrf_fusion import ReciprocalRankFusion
from backend.rag.cross_encoder import EvidenceReranker
from backend.rag.grounded_generator import GroundedGenerator
from backend.rag.citation_builder import CitationBuilder
from backend.rag.citation_validator import CitationValidator
from backend.rag.opensearch_retriever import OpenSearchBM25Retriever


class RAGPipeline:

    def __init__(
        self,
        storage_path: str = "./qdrant_regulatory",
        generator: Callable[[str, str], str] | None = None,
        enable_reranker: bool = True,
        enable_ocr: bool | None = None,
        malware_scan_mode: str | None = None,
        quarantine_dir: str = "./data/quarantine",
        enable_opensearch: bool | None = None,
        opensearch_retriever: OpenSearchBM25Retriever | None = None,
    ):
        self.loader = DocumentLoader(
            enable_ocr=enable_ocr,
        )

        self.validator = DocumentValidator()
        self.registry = DocumentRegistry()

        self.security_scanner = DocumentSecurityScanner(
            quarantine_dir=quarantine_dir,
            mode=malware_scan_mode,
        )

        self.chunker = DocumentChunker()
        self.embeddings = EmbeddingService()

        self.store = QdrantEvidenceStore(
            vector_size=self.embeddings.vector_size,
            storage_path=storage_path,
        )

        # Existing in-memory BM25 remains available as fallback.
        self.bm25 = BM25Retriever()

        self.dense = DenseRetriever(
            embeddings=self.embeddings,
            store=self.store,
        )

        # OpenSearch can be enabled through configuration
        # or injected directly for testing.
        if enable_opensearch is None:
            enable_opensearch = (
                os.getenv(
                    "RAG_OPENSEARCH_ENABLED",
                    "0",
                ).strip().lower()
                in {"1", "true", "yes", "on"}
            )

        self.opensearch = None

        if opensearch_retriever is not None:
            self.opensearch = opensearch_retriever
        elif enable_opensearch:
            self.opensearch = OpenSearchBM25Retriever()

        # Build hybrid retrieval:
        # OpenSearch BM25 + Qdrant Dense + RRF.
        self.hybrid = HybridRetriever(
            bm25=self.bm25,
            dense=self.dense,
            fusion=ReciprocalRankFusion(),
            opensearch=self.opensearch,
        )

        self.reranker = (
            EvidenceReranker()
            if enable_reranker
            else None
        )

        self.generator = GroundedGenerator(generator)
        self.citation_builder = CitationBuilder()
        self.citation_validator = CitationValidator()

        # Rebuild the local lexical index.
        self._rebuild_bm25()

        # Rebuild OpenSearch from existing Qdrant evidence
        # so previously ingested documents are searchable.
        if self.opensearch is not None:
            self._rebuild_opensearch()

    def _rebuild_bm25(self):
        documents = list(self.store.scroll_all())
        self.bm25.build(documents)

    def _rebuild_opensearch(self):
        if self.opensearch is None:
            return 0

        documents = list(self.store.scroll_all())

        if not documents:
            return 0

        indexed_count = self.opensearch.index_documents(
            documents,
            refresh=True,
        )

        return indexed_count

    def ingest_document(
        self,
        file_path: str | Path,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:

        path = Path(file_path)

        # 1. Validate file before scanning.
        file_info = self.validator.validate_file(path)

        # 2. Validate document metadata.
        clean_metadata = self.validator.validate_metadata(
            metadata
        )

        # 3. Malware scan before reading or indexing content.
        security_result = self.security_scanner.ensure_clean(
            path
        )

        # 4. Register document metadata.
        registration = self.registry.register(
            path,
            clean_metadata,
        )

        # 5. Extract document content, with optional OCR.
        pages = self.loader.load(path)

        readable_pages = [
            page for page in pages
            if page.get("text", "").strip()
        ]

        if not readable_pages:
            raise ValueError(
                "No readable text found in document. "
                "Check whether OCR is required."
            )

        # 6. Create chunks.
        chunks = self.chunker.create_chunks(
            readable_pages,
            registration,
        )

        if not chunks:
            raise ValueError(
                "No chunks were created from the document"
            )

        # 7. Generate embeddings.
        vectors = self.embeddings.embed_documents(
            [chunk["text"] for chunk in chunks]
        )

        # 8. Store chunks in Qdrant.
        stored_count = self.store.upsert(
            chunks,
            vectors,
        )

        # 9. Index chunks in OpenSearch when enabled.
        # Deterministic OpenSearch IDs make repeated indexing
        # of the same document version idempotent.
        opensearch_indexed_count = 0

        if self.opensearch is not None:
            opensearch_indexed_count = (
                self.opensearch.index_documents(
                    chunks,
                    refresh=True,
                )
            )

        # 10. Rebuild in-memory BM25 fallback.
        self._rebuild_bm25()

        extraction_methods = sorted({
            page.get("extraction_method", "TEXT")
            for page in readable_pages
        })

        return {
            "status": "INGESTED",
            "document_id": clean_metadata["document_id"],
            "version": clean_metadata["version"],
            "file_hash": file_info["file_hash"],
            "chunks_created": stored_count,
            "opensearch_enabled": self.opensearch is not None,
            "opensearch_chunks_indexed": (
                opensearch_indexed_count
            ),
            "security_scan": security_result["status"],
            "security_scanner": security_result.get("scanner"),
            "extraction_methods": extraction_methods,
            "pages_processed": len(readable_pages),
        }

    def retrieve(
        self,
        query: str,
        jurisdiction: str,
        product_gtin: str,
        as_of_date: date,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:

        results = self.hybrid.search(
            query=query,
            jurisdiction=jurisdiction,
            product_gtin=product_gtin,
            as_of_date=as_of_date,
            top_k=top_k * 3,
        )

        if self.reranker and results:
            results = self.reranker.rerank(
                query,
                results,
                top_k=top_k,
            )
        else:
            results = results[:top_k]

        return results

    
    def search_exact_identifier(
        self,
        identifier: str,
        identifier_type: str | None,
        jurisdiction: str,
        product_gtin: str,
        as_of_date: date,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:

        if self.opensearch is None:
            raise RuntimeError(
                "Exact identifier search requires OpenSearch. "
                "Enable RAG_OPENSEARCH_ENABLED=1."
            )

        return self.hybrid.search_exact_identifier(
            identifier=identifier,
            identifier_type=identifier_type,
            jurisdiction=jurisdiction,
            product_gtin=product_gtin,
            as_of_date=as_of_date,
            top_k=top_k,
        )


    def query(
        self,
        query: str,
        jurisdiction: str,
        product_gtin: str,
        as_of_date: date,
        top_k: int = 5,
    ) -> dict[str, Any]:

        evidence = self.retrieve(
            query=query,
            jurisdiction=jurisdiction,
            product_gtin=product_gtin,
            as_of_date=as_of_date,
            top_k=top_k,
        )

        if not evidence:
            return {
                "status": "EVIDENCE_NOT_FOUND",
                "answer": None,
                "findings": [],
                "citations": [],
                "applicability_caveats": [
                    "No applicable approved source was retrieved."
                ],
            }

        citations = self.citation_builder.build(evidence)

        generated = self.generator.generate(
            query=query,
            evidence=evidence,
        )
        if generated["status"] == "EVIDENCE_READY":
           return {
                "status": "EVIDENCE_READY",
                "answer": None,
                "findings": [
                    {
                      "document_id": item["document_id"],
                      "version": item["version"],
                      "page_number": item["page_number"],
                       "supporting_text": item["text"],
                      "rrf_score": item.get("rrf_score"),
                      "rerank_score": item.get("rerank_score"),
                    }
                    for item in evidence
                ],
                "citations": citations,
                "validation": {
                     "valid": False,
                    "missing_citation": True,
                    "reason": "LLM generation is not configured.",
                },
                 "human_review_required": True,
        }




         
        answer = generated.get("answer", "")

        citation_check = self.citation_validator.validate(
            answer,
            citations,
        )

        metadata_valid = (
            self.citation_validator.validate_evidence_metadata(
                citations
            )
        )

        if not metadata_valid:
            return {
                "status": "VALIDATION_FAILED",
                "answer": None,
                "findings": [],
                "citations": citations,
                "validation": citation_check,
            }

        if generated["status"] == "GENERATED":
            if not citation_check["valid"]:
                return {
                    "status": "VALIDATION_FAILED",
                    "answer": None,
                    "findings": [],
                    "citations": citations,
                    "validation": citation_check,
                }

        return {
            "status": "EVIDENCE_RETRIEVED",
            "answer": answer,
            "findings": [
                {
                    "document_id": item["document_id"],
                    "version": item["version"],
                    "page_number": item["page_number"],
                    "supporting_text": item["text"],
                    "rrf_score": item.get("rrf_score"),
                    "rerank_score": item.get("rerank_score"),
                }
                for item in evidence
            ],
            "citations": citations,
            "validation": citation_check,
            "human_review_required": True,
        }

    def close(self):
        self.store.close()
