
import hashlib
import math
import os
from datetime import date

import pytest

from backend.rag import pipeline as pipeline_module
from backend.rag.document_loader import DocumentLoader
from backend.rag.document_validator import DocumentValidator
from backend.rag.document_registry import DocumentRegistry
from backend.rag.text_cleaner import TextCleaner
from backend.rag.chunking import DocumentChunker
from backend.rag.bm25_retriever import BM25Retriever
from backend.rag.rrf_fusion import ReciprocalRankFusion
from backend.rag.hybrid_retriever import HybridRetriever
from backend.rag.citation_builder import CitationBuilder
from backend.rag.citation_validator import CitationValidator
from backend.rag.grounded_generator import GroundedGenerator

from backend.agents import regulatory_agent
from backend.domain.schemas.agent_contract import AgentOutput


# ============================================================
# TEST CONFIGURATION
# ============================================================

RUN_REAL_MODEL_TESTS = (
    os.getenv("RUN_REAL_RAG_MODEL_TESTS", "0") == "1"
)


# ============================================================
# FAKE EMBEDDING SERVICE
# ============================================================

class FakeEmbeddingService:

    def __init__(self):
        self.model_name = "test-embedding"
        self.vector_size = 16

    def _embed(self, text):
        vector = [0.0] * self.vector_size

        for token in text.lower().split():
            digest = hashlib.sha256(
                token.encode("utf-8")
            ).digest()

            index = int.from_bytes(
                digest[:2], "big"
            ) % self.vector_size

            vector[index] += (
                1.0 if digest[2] % 2 == 0 else -1.0
            )

        magnitude = math.sqrt(
            sum(value * value for value in vector)
        )

        if magnitude == 0:
            vector[0] = 1.0
            magnitude = 1.0

        return [
            value / magnitude
            for value in vector
        ]

    def embed_documents(self, texts):
        return [
            self._embed(text)
            for text in texts
        ]

    def embed_query(self, query):
        return self._embed(query)


# ============================================================
# FIXTURES
# ============================================================

@pytest.fixture
def rag_pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr(
        pipeline_module,
        "EmbeddingService",
        FakeEmbeddingService,
    )

    instance = pipeline_module.RAGPipeline(
        storage_path=str(tmp_path / "qdrant_test"),
        enable_reranker=False,
    )

    yield instance

    instance.close()


@pytest.fixture
def sample_metadata():
    return {
        "document_id": "SOP-001",
        "version": "1",
        "document_type": "SOP",
        "jurisdiction": "IN",
        "approval_status": "APPROVED",
        "effective_from": "2026-01-01",
        "effective_to": "2027-12-31",
        "product_scope": ["08901234567890"],
    }


def create_file(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def stored_documents(pipeline):
    return list(pipeline.store.scroll_all())


def valid_a06_payload():
    return {
        "workflow_id": "WF-TEST-001",
        "case_id": "CASE-TEST-001",
        "tenant_id": "TEST",
        "jurisdiction": "IN",
        "context": {
            "jurisdiction": "IN",
            "product_gtin": "08901234567890",
            "as_of_date": "2026-12-01",
            "identity_result": {
                "gtin": "08901234567890",
                "product_name": "Test Medicine",
                "batch_number": "BATCH-001",
                "status": "VALID",
            },
        },
    }


class FakeRAGPipeline:

    def __init__(self, response=None):
        self.response = response or {}
        self.calls = []

    def query(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


# ============================================================
# 1. DOCUMENT VALIDATION
# ============================================================

def test_document_metadata_validation(sample_metadata):
    result = DocumentValidator().validate_metadata(
        sample_metadata
    )

    assert result["approval_status"] == "APPROVED"
    assert result["jurisdiction"] == "IN"


def test_document_metadata_missing_field(sample_metadata):
    sample_metadata.pop("document_id")

    with pytest.raises(ValueError):
        DocumentValidator().validate_metadata(
            sample_metadata
        )


def test_document_metadata_invalid_status(sample_metadata):
    sample_metadata["approval_status"] = "UNVERIFIED"

    with pytest.raises(ValueError):
        DocumentValidator().validate_metadata(
            sample_metadata
        )


def test_document_metadata_invalid_date_range(sample_metadata):
    sample_metadata["effective_to"] = "2025-01-01"

    with pytest.raises(ValueError):
        DocumentValidator().validate_metadata(
            sample_metadata
        )


def test_document_file_checksum(tmp_path):
    path = create_file(
        tmp_path,
        "sample.txt",
        "Pharmaceutical evidence",
    )

    result = DocumentValidator().validate_file(path)

    assert result["file_name"] == "sample.txt"
    assert len(result["file_hash"]) == 64


def test_empty_document_rejected(tmp_path):
    path = create_file(tmp_path, "empty.txt", "")

    with pytest.raises(ValueError):
        DocumentValidator().validate_file(path)


# ============================================================
# 2. DOCUMENT LOADING
# ============================================================

def test_load_txt_document(tmp_path):
    path = create_file(
        tmp_path,
        "sample.txt",
        "Approved pharmaceutical procedure.",
    )

    pages = DocumentLoader().load(path)

    assert len(pages) == 1
    assert pages[0]["source_type"] == "TXT"
    assert "Approved" in pages[0]["text"]


def test_load_html_document(tmp_path):
    path = create_file(
        tmp_path,
        "sample.html",
        "<html><body><h1>Quality SOP</h1></body></html>",
    )

    pages = DocumentLoader().load(path)

    assert len(pages) == 1
    assert "Quality SOP" in pages[0]["text"]


def test_missing_document_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        DocumentLoader().load(
            tmp_path / "missing.pdf"
        )


def test_unsupported_document_rejected(tmp_path):
    path = create_file(
        tmp_path,
        "sample.exe",
        "not a document",
    )

    with pytest.raises(ValueError):
        DocumentLoader().load(path)


# ============================================================
# 3. DOCUMENT REGISTRY
# ============================================================

def test_document_registry_registration(
    tmp_path,
    sample_metadata,
):
    path = create_file(
        tmp_path,
        "registry.txt",
        "Regulatory evidence.",
    )

    result = DocumentRegistry().register(
        path,
        sample_metadata,
    )

    assert result["document_id"] == "SOP-001"
    assert result["file_hash"]
    assert result["source_file"] == "registry.txt"


# ============================================================
# 4. TEXT CLEANING AND CHUNKING
# ============================================================

def test_text_cleaner():
    result = TextCleaner.clean(
        "  Pharma   evidence  \n\n\n Approved "
    )

    assert result == "Pharma evidence\nApproved"


def test_chunking_creates_overlapping_chunks(
    sample_metadata,
):
    text = " ".join(
        f"word{i}" for i in range(30)
    )

    pages = [{
        "page_number": 1,
        "text": text,
        "source_file": "sample.txt",
        "source_type": "TXT",
    }]

    metadata = {
        **sample_metadata,
        "file_hash": "a" * 64,
    }

    chunks = DocumentChunker(
        chunk_size=10,
        overlap=2,
    ).create_chunks(pages, metadata)

    assert len(chunks) == 4
    assert chunks[0]["page_number"] == 1
    assert chunks[1]["start_word"] == 8


def test_chunking_invalid_overlap():
    with pytest.raises(ValueError):
        DocumentChunker(
            chunk_size=10,
            overlap=10,
        )


# ============================================================
# 5. BM25 RETRIEVAL
# ============================================================

def test_bm25_retrieval():
    retriever = BM25Retriever()

    retriever.build([
        {
            "document_id": "SOP-001",
            "text": "pharmaceutical storage temperature monitoring",
        },
        {
            "document_id": "SOP-002",
            "text": "employee attendance office policy",
        },
    ])

    results = retriever.search(
        "pharmaceutical storage temperature",
        top_k=5,
    )

    assert results
    assert results[0]["document_id"] == "SOP-001"


def test_bm25_empty_query():
    retriever = BM25Retriever()

    retriever.build([
        {"text": "pharmaceutical storage"},
    ])

    assert retriever.search("") == []


# ============================================================
# 6. RRF FUSION
# ============================================================

def test_rrf_fusion():
    first = {
        "document_id": "SOP-001",
        "version": "1",
        "file_hash": "a",
        "page_number": 1,
        "chunk_index": 0,
        "text": "Storage temperature",
    }

    second = {
        "document_id": "SOP-002",
        "version": "1",
        "file_hash": "b",
        "page_number": 2,
        "chunk_index": 0,
        "text": "Transport procedure",
    }

    results = ReciprocalRankFusion().fuse(
        [[first, second], [first]],
        top_k=5,
    )

    assert len(results) == 2
    assert results[0]["document_id"] == "SOP-001"
    assert results[0]["rrf_score"] > results[1]["rrf_score"]


# ============================================================
# 7. CITATION VALIDATION
# ============================================================

def test_citation_builder():
    citations = CitationBuilder.build([{
        "document_id": "SOP-001",
        "version": "1",
        "page_number": 3,
        "source_file": "sop.pdf",
        "file_hash": "a" * 64,
        "text": "Storage must be monitored.",
    }])

    assert citations[0]["citation_id"] == "E1"


def test_valid_citation():
    citations = [{
        "citation_id": "E1",
        "document_id": "SOP-001",
        "version": "1",
        "page_number": 3,
        "file_hash": "a" * 64,
    }]

    result = CitationValidator().validate(
        "Storage must be monitored [E1].",
        citations,
    )

    assert result["valid"] is True


def test_unknown_citation():
    result = CitationValidator().validate(
        "Storage must be monitored [E9].",
        [{"citation_id": "E1"}],
    )

    assert result["valid"] is False
    assert result["invalid_citations"] == ["E9"]


def test_missing_citation():
    result = CitationValidator().validate(
        "Storage must be monitored.",
        [{"citation_id": "E1"}],
    )

    assert result["missing_citation"] is True


def test_citation_metadata_validation():
    citations = [{
        "document_id": "SOP-001",
        "version": "1",
        "page_number": 2,
        "file_hash": "a" * 64,
    }]

    assert CitationValidator.validate_evidence_metadata(
        citations
    )


# ============================================================
# 8. GROUNDED GENERATION
# ============================================================

def test_generator_without_llm_returns_evidence_context():
    generator = GroundedGenerator()

    result = generator.generate(
        query="What is the storage requirement?",
        evidence=[{
            "document_id": "SOP-001",
            "version": "1",
            "page_number": 2,
            "text": "Monitor storage temperature.",
        }],
    )

    assert result["status"] == "EVIDENCE_READY"
    assert result["evidence_ids"] == ["E1"]


def test_generator_without_llm_returns_evidence_context():
    generator = GroundedGenerator(enable_gemini=False)

    result = generator.generate(
        query="What is the storage requirement?",
        evidence=[{
            "document_id": "SOP-001",
            "version": "1",
            "page_number": 2,
            "text": "Monitor storage temperature.",
        }],
    )

    assert result["status"] == "EVIDENCE_READY"
    assert result["answer"] is None
    assert result["evidence_ids"] == ["E1"]
    assert "Monitor storage temperature." in result["context"]


def test_generator_with_injected_llm():
    def fake_generator(system_prompt, user_prompt):
        assert "supplied evidence" in system_prompt.lower()
        return "Storage monitoring is required [E1]."

    generator = GroundedGenerator(
        generator=fake_generator
    )

    result = generator.generate(
        query="Storage requirements?",
        evidence=[{
            "document_id": "SOP-001",
            "version": "1",
            "page_number": 1,
            "text": "Monitor storage.",
        }],
    )

    assert result["status"] == "GENERATED"
    assert "[E1]" in result["answer"]


# ============================================================
# 9. HYBRID RETRIEVAL APPLICABILITY
# ============================================================

def test_approved_document_applicability():
    document = {
        "approval_status": "APPROVED",
        "jurisdiction": "IN",
        "product_scope": ["08901234567890"],
        "effective_from": "2026-01-01",
        "effective_to": "2027-12-31",
    }

    assert HybridRetriever.is_applicable(
        document,
        "IN",
        "08901234567890",
        date(2026, 12, 1),
    )


@pytest.mark.parametrize(
    "status",
    ["DRAFT", "PENDING_APPROVAL", "REJECTED", "EXPIRED"],
)
def test_unapproved_documents_rejected(status):
    document = {
        "approval_status": status,
        "jurisdiction": "IN",
        "product_scope": [],
        "effective_from": "2026-01-01",
    }

    assert not HybridRetriever.is_applicable(
        document,
        "IN",
        "08901234567890",
        date(2026, 12, 1),
    )


def test_wrong_jurisdiction_rejected():
    document = {
        "approval_status": "APPROVED",
        "jurisdiction": "US",
        "product_scope": [],
        "effective_from": "2026-01-01",
    }

    assert not HybridRetriever.is_applicable(
        document,
        "IN",
        "08901234567890",
        date(2026, 12, 1),
    )


def test_wrong_product_rejected():
    document = {
        "approval_status": "APPROVED",
        "jurisdiction": "IN",
        "product_scope": ["11111111111111"],
        "effective_from": "2026-01-01",
    }

    assert not HybridRetriever.is_applicable(
        document,
        "IN",
        "08901234567890",
        date(2026, 12, 1),
    )


def test_expired_document_rejected():
    document = {
        "approval_status": "APPROVED",
        "jurisdiction": "IN",
        "product_scope": [],
        "effective_from": "2024-01-01",
        "effective_to": "2025-12-31",
    }

    assert not HybridRetriever.is_applicable(
        document,
        "IN",
        "08901234567890",
        date(2026, 12, 1),
    )
def make_chunk_test_metadata(document_id, version="1"):
    return {
        "document_id": document_id,
        "version": version,
        "document_type": "SOP",
        "jurisdiction": "IN",
        "approval_status": "APPROVED",
        "effective_from": "2026-01-01",
        "effective_to": None,
        "product_scope": [],
        "file_hash": "a" * 64,
    }

# ============================================================
# 10. QDRANT INGESTION AND RETRIEVAL
# ============================================================

def test_qdrant_document_ingestion(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "storage.txt",
        "Pharmaceutical storage temperature monitoring.",
    )

    result = rag_pipeline.ingest_document(
        document,
        sample_metadata,
    )

    assert result["status"] == "INGESTED"
    assert result["chunks_created"] >= 1


def test_hybrid_retrieval(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "storage.txt",
        (
            "Pharmaceutical storage temperature "
            "must be monitored and recorded."
        ),
    )

    rag_pipeline.ingest_document(
        document,
        sample_metadata,
    )

    results = rag_pipeline.retrieve(
        query="pharmaceutical storage temperature monitoring",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert results
    assert results[0]["document_id"] == "SOP-001"


def test_rag_query_returns_evidence_and_citations(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "quality.txt",
        (
            "Pharmaceutical quality procedures "
            "require batch documentation."
        ),
    )

    rag_pipeline.ingest_document(
        document,
        sample_metadata,
    )

    result = rag_pipeline.query(
        query="pharmaceutical quality batch documentation",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert result["status"] == "EVIDENCE_RETRIEVED"
    assert result["findings"]
    assert result["citations"]
    assert result["human_review_required"] is True


# ============================================================
# 11. QDRANT RESTART PERSISTENCE
# ============================================================

def test_qdrant_and_bm25_persistence(
    tmp_path,
    monkeypatch,
    sample_metadata,
):
    monkeypatch.setattr(
        pipeline_module,
        "EmbeddingService",
        FakeEmbeddingService,
    )

    storage_path = str(tmp_path / "persistent_qdrant")

    first = pipeline_module.RAGPipeline(
        storage_path=storage_path,
        enable_reranker=False,
    )

    document = create_file(
        tmp_path,
        "persistent.txt",
        (
            "Pharmaceutical batch traceability "
            "must be maintained during distribution."
        ),
    )

    first.ingest_document(
        document,
        sample_metadata,
    )

    first.close()

    second = pipeline_module.RAGPipeline(
        storage_path=storage_path,
        enable_reranker=False,
    )

    try:
        results = second.retrieve(
            query="pharmaceutical batch traceability distribution",
            jurisdiction="IN",
            product_gtin="08901234567890",
            as_of_date=date(2026, 12, 1),
        )

        lexical = second.bm25.search(
            "pharmaceutical batch traceability",
            top_k=5,
        )

        assert results
        assert lexical
        assert results[0]["document_id"] == "SOP-001"

    finally:
        second.close()


# ============================================================
# 12. DOCUMENT GOVERNANCE
# ============================================================

def test_duplicate_ingestion_is_idempotent(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "duplicate.txt",
        "Pharmaceutical storage temperature monitoring.",
    )

    first = rag_pipeline.ingest_document(
        document,
        sample_metadata,
    )

    count_before = len(
        stored_documents(rag_pipeline)
    )

    second = rag_pipeline.ingest_document(
        document,
        sample_metadata,
    )

    count_after = len(
        stored_documents(rag_pipeline)
    )

    assert first["file_hash"] == second["file_hash"]
    assert count_before == count_after


def test_new_document_version_preserved(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    first_file = create_file(
        tmp_path,
        "version1.txt",
        "Original pharmaceutical storage procedure.",
    )

    second_file = create_file(
        tmp_path,
        "version2.txt",
        "Updated pharmaceutical storage procedure.",
    )

    rag_pipeline.ingest_document(
        first_file,
        sample_metadata,
    )

    second_metadata = {
        **sample_metadata,
        "version": "2",
    }

    rag_pipeline.ingest_document(
        second_file,
        second_metadata,
    )

    versions = {
        item["version"]
        for item in stored_documents(rag_pipeline)
    }

    assert versions == {"1", "2"}


def test_draft_document_not_retrieved(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "draft.txt",
        "Pharmaceutical storage temperature monitoring.",
    )

    draft_metadata = {
        **sample_metadata,
        "approval_status": "DRAFT",
    }

    rag_pipeline.ingest_document(
        document,
        draft_metadata,
    )

    results = rag_pipeline.retrieve(
        query="pharmaceutical storage temperature monitoring",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert results == []


def test_pending_document_not_retrieved(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "pending.txt",
        "Pharmaceutical batch traceability requirements.",
    )

    pending_metadata = {
        **sample_metadata,
        "approval_status": "PENDING_APPROVAL",
    }

    rag_pipeline.ingest_document(
        document,
        pending_metadata,
    )

    results = rag_pipeline.retrieve(
        query="pharmaceutical batch traceability",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert results == []


def test_wrong_product_not_retrieved(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "wrong_product.txt",
        "Pharmaceutical storage requirements.",
    )

    metadata = {
        **sample_metadata,
        "product_scope": ["11111111111111"],
    }

    rag_pipeline.ingest_document(document, metadata)

    results = rag_pipeline.retrieve(
        query="pharmaceutical storage requirements",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert results == []


def test_wrong_jurisdiction_not_retrieved(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "wrong_jurisdiction.txt",
        "Pharmaceutical storage requirements.",
    )

    metadata = {
        **sample_metadata,
        "jurisdiction": "US",
    }

    rag_pipeline.ingest_document(document, metadata)

    results = rag_pipeline.retrieve(
        query="pharmaceutical storage requirements",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert results == []


def test_expired_document_not_retrieved(
    rag_pipeline,
    tmp_path,
    sample_metadata,
):
    document = create_file(
        tmp_path,
        "expired.txt",
        "Pharmaceutical storage requirements.",
    )

    metadata = {
        **sample_metadata,
        "effective_from": "2024-01-01",
        "effective_to": "2025-12-31",
    }

    rag_pipeline.ingest_document(document, metadata)

    results = rag_pipeline.retrieve(
        query="pharmaceutical storage requirements",
        jurisdiction="IN",
        product_gtin="08901234567890",
        as_of_date=date(2026, 12, 1),
    )

    assert results == []


# ============================================================
# 13. A06 REGULATORY AGENT INTEGRATION
# ============================================================

def test_a06_missing_inputs():
    result = regulatory_agent.run({
        "context": {}
    })

    output = AgentOutput.model_validate(result)

    assert output.status == "REVIEW_REQUIRED"
    assert "JURISDICTION" in output.missing_data


def test_a06_invalid_date():
    payload = valid_a06_payload()
    payload["context"]["as_of_date"] = "invalid-date"

    output = AgentOutput.model_validate(
        regulatory_agent.run(payload)
    )

    assert output.status == "REVIEW_REQUIRED"
    assert "VALID_AS_OF_DATE" in output.missing_data


def test_a06_calls_rag_pipeline(monkeypatch):
    fake = FakeRAGPipeline({
        "status": "EVIDENCE_RETRIEVED",
        "answer": "Evidence retrieved.",
        "findings": [],
        "citations": [],
        "validation": {"valid": True},
        "applicability_caveats": [],
    })

    monkeypatch.setattr(
        regulatory_agent,
        "_get_regulatory_agent",
        lambda: fake,
    )

    output = AgentOutput.model_validate(
        regulatory_agent.run(valid_a06_payload())
    )

    assert output.status == "COMPLETED"
    assert len(fake.calls) == 1
    assert fake.calls[0]["jurisdiction"] == "IN"


def test_a06_maps_evidence_to_finding(monkeypatch):
    fake = FakeRAGPipeline({
        "status": "EVIDENCE_RETRIEVED",
        "answer": "Evidence supports review.",
        "findings": [{
            "document_id": "SOP-001",
            "version": "2",
            "page_number": 4,
            "supporting_text": "Approved storage requirements.",
        }],
        "citations": [],
        "validation": {"valid": True},
        "applicability_caveats": [],
    })

    monkeypatch.setattr(
        regulatory_agent,
        "_get_regulatory_agent",
        lambda: fake,
    )

    output = AgentOutput.model_validate(
        regulatory_agent.run(valid_a06_payload())
    )

    assert output.status == "COMPLETED"
    assert len(output.findings) == 1
    assert output.findings[0].source_agent == "A06"


def test_a06_handles_evidence_not_found(monkeypatch):
    fake = FakeRAGPipeline({
        "status": "EVIDENCE_NOT_FOUND",
        "answer": None,
        "findings": [],
        "citations": [],
        "applicability_caveats": [],
    })

    monkeypatch.setattr(
        regulatory_agent,
        "_get_regulatory_agent",
        lambda: fake,
    )

    output = AgentOutput.model_validate(
        regulatory_agent.run(valid_a06_payload())
    )

    assert output.status == "COMPLETED"
    assert (
        "APPLICABLE_APPROVED_REGULATORY_EVIDENCE"
        in output.missing_data
    )


def test_a06_rejects_invalid_citation_validation(monkeypatch):
    fake = FakeRAGPipeline({
        "status": "VALIDATION_FAILED",
        "answer": None,
        "findings": [],
        "citations": [],
        "validation": {"valid": False},
    })

    monkeypatch.setattr(
        regulatory_agent,
        "_get_regulatory_agent",
        lambda: fake,
    )

    output = AgentOutput.model_validate(
        regulatory_agent.run(valid_a06_payload())
    )

    assert output.status == "REVIEW_REQUIRED"


def test_a06_handles_pipeline_exception(monkeypatch):
    def raise_error():
        raise RuntimeError("Test RAG failure")

    monkeypatch.setattr(
        regulatory_agent,
        "_get_regulatory_agent",
        raise_error,
    )

    output = AgentOutput.model_validate(
        regulatory_agent.run(valid_a06_payload())
    )

    assert output.status == "FAILED"
    assert "REGULATORY_AGENT_ERROR" in output.reason_codes


# ============================================================
# 14. OPTIONAL REAL MODEL TESTS
# ============================================================

@pytest.mark.skipif(
    not RUN_REAL_MODEL_TESTS,
    reason="Set RUN_REAL_RAG_MODEL_TESTS=1",
)
def test_real_embedding_and_reranker():
    from backend.rag.embedding_service import EmbeddingService
    from backend.rag.cross_encoder import EvidenceReranker

    embedding = EmbeddingService()

    vectors = embedding.embed_documents([
        "Pharmaceutical cold chain monitoring.",
        "Batch traceability requirements.",
    ])

    assert len(vectors) == 2
    assert all(
        len(vector) == embedding.vector_size
        for vector in vectors
    )

    reranker = EvidenceReranker()

    results = reranker.rerank(
        query="Pharmaceutical cold chain monitoring",
        documents=[
            {
                "document_id": "SOP-001",
                "text": "Cold chain temperature monitoring.",
            },
            {
                "document_id": "SOP-002",
                "text": "Employee attendance policy.",
            },
        ],
        top_k=2,
    )

    assert len(results) == 2
    assert all("rerank_score" in item for item in results)



# ============================================================
# STEP 9: DOCUMENT SECURITY TESTS
# ============================================================

from backend.rag.document_security import (
    DocumentSecurityScanner,
    DocumentSecurityError,
)


class FakeClamAV:
    def __init__(self, response):
        self.response = response

    def ping(self):
        return True

    def instream(self, file_stream):
        return {"stream": self.response}


def test_malware_scan_disabled(tmp_path):
    document = tmp_path / "clean.txt"
    document.write_text("Pharmaceutical SOP document")

    scanner = DocumentSecurityScanner(
        mode="disabled",
        quarantine_dir=tmp_path / "quarantine",
    )

    result = scanner.scan(document)

    assert result["status"] == "SKIPPED"


def test_clean_document_accepted(tmp_path, monkeypatch):
    document = tmp_path / "clean.txt"
    document.write_text("Approved pharmaceutical SOP")

    scanner = DocumentSecurityScanner(
        mode="required",
        quarantine_dir=tmp_path / "quarantine",
    )

    monkeypatch.setattr(
        scanner,
        "_connect",
        lambda: FakeClamAV(("OK", None)),
    )

    result = scanner.ensure_clean(document)

    assert result["status"] == "CLEAN"


def test_infected_document_quarantined(tmp_path, monkeypatch):
    document = tmp_path / "infected.txt"
    document.write_text("Test malware content")

    quarantine_dir = tmp_path / "quarantine"

    scanner = DocumentSecurityScanner(
        mode="required",
        quarantine_dir=quarantine_dir,
    )

    monkeypatch.setattr(
        scanner,
        "_connect",
        lambda: FakeClamAV(
            ("FOUND", "Eicar-Test-Signature")
        ),
    )

    with pytest.raises(DocumentSecurityError):
        scanner.ensure_clean(document)

    quarantined_files = list(quarantine_dir.iterdir())

    assert len(quarantined_files) == 1
    assert quarantined_files[0].exists()


def test_required_scan_rejects_unavailable_scanner(
    tmp_path,
    monkeypatch,
):
    document = tmp_path / "document.txt"
    document.write_text("Pharmaceutical document")

    scanner = DocumentSecurityScanner(
        mode="required",
        quarantine_dir=tmp_path / "quarantine",
    )

    def unavailable_scanner():
        raise ConnectionError("ClamAV unavailable")

    monkeypatch.setattr(
        scanner,
        "_connect",
        unavailable_scanner,
    )

    with pytest.raises(DocumentSecurityError):
        scanner.ensure_clean(document)



# ============================================================
# STEP 9B: DOCUMENT LOADER OCR TESTS
# ============================================================

import sys
import types

import backend.rag.document_loader as document_loader_module
from backend.rag.document_loader import DocumentLoader


class FakePDFPage:
    def __init__(self, text=""):
        self.text = text

    def extract_text(self):
        return self.text


class FakePDFReader:
    def __init__(self, pages, encrypted=False):
        self.pages = pages
        self.is_encrypted = encrypted


def test_pdf_text_extraction_without_ocr(
    tmp_path,
    monkeypatch,
):
    pdf_file = tmp_path / "text_document.pdf"
    pdf_file.write_bytes(b"fake pdf")

    fake_reader = FakePDFReader([
        FakePDFPage("Pharmaceutical storage SOP"),
        FakePDFPage("Temperature must be monitored"),
    ])

    monkeypatch.setattr(
        document_loader_module,
        "PdfReader",
        lambda path: fake_reader,
    )

    loader = DocumentLoader(enable_ocr=False)

    result = loader.load(pdf_file)

    assert len(result) == 2
    assert result[0]["text"] == "Pharmaceutical storage SOP"
    assert result[1]["text"] == "Temperature must be monitored"
    assert result[0]["extraction_method"] == "TEXT"


def test_pdf_empty_page_without_ocr(
    tmp_path,
    monkeypatch,
):
    pdf_file = tmp_path / "empty_page.pdf"
    pdf_file.write_bytes(b"fake pdf")

    fake_reader = FakePDFReader([
        FakePDFPage(""),
    ])

    monkeypatch.setattr(
        document_loader_module,
        "PdfReader",
        lambda path: fake_reader,
    )

    loader = DocumentLoader(enable_ocr=False)

    result = loader.load(pdf_file)

    assert len(result) == 1
    assert result[0]["text"] == ""
    assert result[0]["extraction_method"] == "TEXT_EMPTY"


def test_pdf_ocr_fallback(
    tmp_path,
    monkeypatch,
):
    pdf_file = tmp_path / "scanned_document.pdf"
    pdf_file.write_bytes(b"fake pdf")

    fake_reader = FakePDFReader([
        FakePDFPage(""),
    ])

    monkeypatch.setattr(
        document_loader_module,
        "PdfReader",
        lambda path: fake_reader,
    )

    fake_pdf2image = types.ModuleType("pdf2image")

    def fake_convert_from_path(
        path,
        dpi,
        first_page,
        last_page,
        poppler_path,
    ):
        assert first_page == 1
        assert last_page == 1
        assert dpi == 200

        return ["fake-image"]

    fake_pdf2image.convert_from_path = fake_convert_from_path

    fake_pytesseract = types.ModuleType("pytesseract")
    fake_pytesseract.pytesseract = types.SimpleNamespace(
        tesseract_cmd=""
    )

    fake_pytesseract.image_to_string = (
        lambda image, lang: "OCR extracted pharmaceutical text"
    )

    monkeypatch.setitem(
        sys.modules,
        "pdf2image",
        fake_pdf2image,
    )

    monkeypatch.setitem(
        sys.modules,
        "pytesseract",
        fake_pytesseract,
    )

    loader = DocumentLoader(
        enable_ocr=True,
        ocr_language="eng",
    )

    result = loader.load(pdf_file)

    assert len(result) == 1
    assert result[0]["text"] == (
        "OCR extracted pharmaceutical text"
    )
    assert result[0]["extraction_method"] == "OCR"
    assert result[0]["ocr_language"] == "eng"


def test_pdf_ocr_only_scans_empty_pages(
    tmp_path,
    monkeypatch,
):
    pdf_file = tmp_path / "mixed_document.pdf"
    pdf_file.write_bytes(b"fake pdf")

    fake_reader = FakePDFReader([
        FakePDFPage("Existing PDF text"),
        FakePDFPage(""),
    ])

    monkeypatch.setattr(
        document_loader_module,
        "PdfReader",
        lambda path: fake_reader,
    )

    fake_pdf2image = types.ModuleType("pdf2image")
    converted_pages = []

    def fake_convert_from_path(
        path,
        dpi,
        first_page,
        last_page,
        poppler_path,
    ):
        converted_pages.append(first_page)
        return ["fake-image"]

    fake_pdf2image.convert_from_path = fake_convert_from_path

    fake_pytesseract = types.ModuleType("pytesseract")
    fake_pytesseract.pytesseract = types.SimpleNamespace(
        tesseract_cmd=""
    )
    fake_pytesseract.image_to_string = (
        lambda image, lang: "OCR page text"
    )

    monkeypatch.setitem(
        sys.modules,
        "pdf2image",
        fake_pdf2image,
    )
    monkeypatch.setitem(
        sys.modules,
        "pytesseract",
        fake_pytesseract,
    )

    loader = DocumentLoader(enable_ocr=True)

    result = loader.load(pdf_file)

    assert len(result) == 2
    assert result[0]["extraction_method"] == "TEXT"
    assert result[1]["extraction_method"] == "OCR"
    assert converted_pages == [2]


def test_encrypted_pdf_rejected(
    tmp_path,
    monkeypatch,
):
    pdf_file = tmp_path / "encrypted.pdf"
    pdf_file.write_bytes(b"fake pdf")

    fake_reader = FakePDFReader(
        pages=[],
        encrypted=True,
    )

    monkeypatch.setattr(
        document_loader_module,
        "PdfReader",
        lambda path: fake_reader,
    )

    loader = DocumentLoader(enable_ocr=False)

    with pytest.raises(
        ValueError,
        match="Encrypted PDF",
    ):
        loader.load(pdf_file)


def test_ocr_missing_dependencies(
    tmp_path,
    monkeypatch,
):
    pdf_file = tmp_path / "scanned.pdf"
    pdf_file.write_bytes(b"fake pdf")

    fake_reader = FakePDFReader([
        FakePDFPage(""),
    ])

    monkeypatch.setattr(
        document_loader_module,
        "PdfReader",
        lambda path: fake_reader,
    )

    monkeypatch.setitem(
        sys.modules,
        "pdf2image",
        None,
    )
    monkeypatch.setitem(
        sys.modules,
        "pytesseract",
        None,
    )

    loader = DocumentLoader(enable_ocr=True)

    with pytest.raises(
        RuntimeError,
        match="OCR dependencies missing",
    ):
        loader.load(pdf_file)



# ============================================================
# STEP 10: STRUCTURE-AWARE CHUNKING TESTS
# ============================================================

from backend.rag.chunking import DocumentChunker


def test_heading_context_preserved():
    chunker = DocumentChunker(
        chunk_size=30,
        overlap=5,
    )

    pages = [{
        "page_number": 1,
        "text": (
            "# Storage Requirements\n"
            "Pharmaceutical products must be stored "
            "under controlled conditions."
        ),
    }]

    result = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-100"),
    )

    assert result
    assert result[0]["section_heading"] == (
        "Storage Requirements"
    )
    assert "heading" in result[0]["content_types"]


def test_numbered_heading_detected():
    chunker = DocumentChunker(
        chunk_size=50,
        overlap=5,
    )

    pages = [{
        "page_number": 1,
        "text": (
            "1. Storage Requirements\n"
            "Temperature monitoring is mandatory."
        ),
    }]

    result = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-101"),
    )

    assert result
    assert result[0]["section_heading"] == (
        "1. Storage Requirements"
    )


def test_markdown_table_preserved():
    chunker = DocumentChunker(
        chunk_size=50,
        overlap=5,
    )

    pages = [{
        "page_number": 2,
        "text": (
            "# Temperature Limits\n"
            "| Product | Temperature |\n"
            "|---|---|\n"
            "| Product A | 2-8 C |\n"
            "| Product B | 15-25 C |"
        ),
    }]

    result = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-102"),
    )

    assert result

    table_chunks = [
        item for item in result
        if item["contains_table"]
    ]

    assert table_chunks
    assert "Product A" in table_chunks[0]["text"]
    assert "Product B" in table_chunks[0]["text"]


def test_page_metadata_preserved():
    chunker = DocumentChunker(
        chunk_size=50,
        overlap=5,
    )

    pages = [{
        "page_number": 7,
        "source_file": "quality.pdf",
        "source_type": "PDF",
        "extraction_method": "TEXT",
        "text": "Quality documentation must be maintained.",
    }]

    result = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-103", "2"),
    )

    assert result
    assert result[0]["page_number"] == 7


def test_chunk_ids_are_deterministic():
    chunker = DocumentChunker(
        chunk_size=50,
        overlap=5,
    )

    pages = [{
        "page_number": 1,
        "text": "Pharmaceutical batch traceability.",
    }]

    metadata = make_chunk_test_metadata("SOP-104")

    first = chunker.create_chunks(pages, metadata)
    second = chunker.create_chunks(pages, metadata)

    assert first[0]["chunk_id"] == second[0]["chunk_id"]


def test_chunk_ids_change_for_new_version():
    chunker = DocumentChunker(
        chunk_size=50,
        overlap=5,
    )

    pages = [{
        "page_number": 1,
        "text": "Pharmaceutical batch traceability.",
    }]

    first = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-105", "1"),
    )

    second = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-105", "2"),
    )

    assert first[0]["chunk_id"] != second[0]["chunk_id"]


def test_empty_page_skipped():
    chunker = DocumentChunker()

    result = chunker.create_chunks(
        [{"page_number": 1, "text": "   "}],
        {"document_id": "SOP-106", "version": "1"},
    )

    assert result == []


def test_chunk_overlap_preserved():
    chunker = DocumentChunker(
        chunk_size=10,
        overlap=3,
    )

    pages = [{
        "page_number": 1,
        "text": " ".join(
            f"word{i}" for i in range(25)
        ),
    }]

    result = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-107"),
    )

    assert len(result) > 1

    first_words = result[0]["text"].split()
    second_words = result[1]["text"].split()

    assert first_words[-3:] == second_words[:3]


def test_chunk_size_limit():
    chunker = DocumentChunker(
        chunk_size=10,
        overlap=2,
    )

    pages = [{
        "page_number": 1,
        "text": " ".join(
            f"word{i}" for i in range(35)
        ),
    }]

    result = chunker.create_chunks(
        pages,
        make_chunk_test_metadata("SOP-108"),
    )

    assert result

    for chunk in result:
        assert len(chunk["text"].split()) <= 10

