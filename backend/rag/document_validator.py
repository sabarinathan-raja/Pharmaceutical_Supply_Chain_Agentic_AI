
from datetime import date
from pathlib import Path
from typing import Any
import hashlib


REQUIRED_METADATA = {
    "document_id",
    "version",
    "document_type",
    "jurisdiction",
    "approval_status",
    "effective_from",
}


class DocumentValidator:

    ALLOWED_APPROVAL_STATUSES = {
        "DRAFT",
        "PENDING_APPROVAL",
        "APPROVED",
        "REJECTED",
        "EXPIRED",
    }

    def validate_file(self, file_path: str | Path) -> dict[str, Any]:
        path = Path(file_path)

        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"File not found: {path}")

        if path.stat().st_size == 0:
            raise ValueError("Empty document is not allowed")

        return {
            "file_name": path.name,
            "file_size": path.stat().st_size,
            "file_hash": self.calculate_sha256(path),
            "extension": path.suffix.lower(),
        }

    def validate_metadata(
        self,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:

        if not isinstance(metadata, dict):
            raise TypeError("Metadata must be a dictionary")

        missing = REQUIRED_METADATA - set(metadata)

        if missing:
            raise ValueError(
                f"Missing required metadata: {sorted(missing)}"
            )

        cleaned = dict(metadata)

        for field in REQUIRED_METADATA:
            value = cleaned.get(field)

            if value is None or not str(value).strip():
                raise ValueError(
                    f"Metadata field '{field}' cannot be empty"
                )

        approval_status = str(
            cleaned["approval_status"]
        ).upper()

        if approval_status not in self.ALLOWED_APPROVAL_STATUSES:
            raise ValueError("Invalid approval_status")

        cleaned["approval_status"] = approval_status

        try:
            effective_from = date.fromisoformat(
                str(cleaned["effective_from"])
            )

            effective_to_value = cleaned.get("effective_to")

            if effective_to_value:
                effective_to = date.fromisoformat(
                    str(effective_to_value)
                )

                if effective_to < effective_from:
                    raise ValueError(
                        "effective_to cannot be earlier than effective_from"
                    )

        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid document effective date: {exc}"
            ) from exc

        product_scope = cleaned.get("product_scope", [])

        if not isinstance(product_scope, list):
            raise ValueError("product_scope must be a list")

        cleaned["product_scope"] = product_scope

        return cleaned

    @staticmethod
    def calculate_sha256(file_path: str | Path) -> str:
        digest = hashlib.sha256()

        with open(file_path, "rb") as file:
            for block in iter(
                lambda: file.read(1024 * 1024),
                b"",
            ):
                digest.update(block)

        return digest.hexdigest()
