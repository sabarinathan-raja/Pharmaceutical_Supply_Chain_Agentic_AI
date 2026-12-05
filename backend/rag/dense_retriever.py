
from backend.rag.embedding_service import EmbeddingService
from backend.rag.qdrant_store import QdrantEvidenceStore


class DenseRetriever:

    def __init__(
        self,
        embeddings: EmbeddingService,
        store: QdrantEvidenceStore,
    ):
        self.embeddings = embeddings
        self.store = store

    def search(
        self,
        query: str,
        top_k: int = 10,
        jurisdiction: str | None = None,
    ):
        vector = self.embeddings.embed_query(query)

        return self.store.search(
            vector=vector,
            limit=top_k,
            jurisdiction=jurisdiction,
        )
