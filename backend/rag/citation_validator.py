
import re
from typing import Any


class CitationValidator:

    BRACKET_PATTERN = re.compile(r"\[([^\]]+)\]")
    CITATION_ID_PATTERN = re.compile(r"\bE(\d+)\b")

    def validate(
        self,
        answer: str,
        citations: list[dict[str, Any]],
    ) -> dict[str, Any]:

        available = {
            item["citation_id"]
            for item in citations
            if item.get("citation_id")
        }

        referenced = set()

        for block in self.BRACKET_PATTERN.findall(answer or ""):
            for number in self.CITATION_ID_PATTERN.findall(block):
                referenced.add(f"E{number}")

        invalid = sorted(referenced - available)

        return {
            "valid": bool(referenced) and not invalid,
            "referenced_citations": sorted(referenced),
            "invalid_citations": invalid,
            "missing_citation": not bool(referenced),
        }

    @staticmethod
    def validate_evidence_metadata(
        citations: list[dict[str, Any]],
    ) -> bool:

        if not citations:
            return False

        required = (
            "document_id",
            "version",
            "page_number",
            "file_hash",
        )

        for citation in citations:
            if any(
                citation.get(field) is None
                or str(citation.get(field)).strip() == ""
                for field in required
            ):
                return False

        return True
