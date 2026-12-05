
from typing import Any


class MetadataExtractor:

    @staticmethod
    def build_chunk_metadata(
        document_metadata: dict[str, Any],
        page: dict[str, Any],
    ) -> dict[str, Any]:

        return {
            "document_id": document_metadata["document_id"],
            "version": document_metadata["version"],
            "document_type": document_metadata["document_type"],
            "jurisdiction": document_metadata["jurisdiction"],
            "approval_status": document_metadata["approval_status"],
            "effective_from": document_metadata["effective_from"],
            "effective_to": document_metadata.get("effective_to"),
            "product_scope": document_metadata.get("product_scope", []),
            "page_number": page["page_number"],
            "source_file": page["source_file"],
            "source_type": page["source_type"],
            "file_hash": document_metadata["file_hash"],
        }
