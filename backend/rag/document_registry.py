
from pathlib import Path
from typing import Any

from backend.rag.document_validator import DocumentValidator


class DocumentRegistry:
    """Tracks document identity, version and checksum."""

    def __init__(self):
        self.validator = DocumentValidator()

    def register(
        self,
        file_path: str | Path,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:

        file_info = self.validator.validate_file(file_path)
        clean_metadata = self.validator.validate_metadata(metadata)

        return {
            **file_info,
            **clean_metadata,
            "source_file": Path(file_path).name,
        }

    @staticmethod
    def document_key(metadata: dict[str, Any]) -> str:
        return (
            f"{metadata['document_id']}:"
            f"{metadata['version']}:"
            f"{metadata['file_hash']}"
        )
