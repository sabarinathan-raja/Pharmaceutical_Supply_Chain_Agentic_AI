
from typing import Any, Optional


class ReciprocalRankFusion:

    def __init__(self, k: int = 60):
        if not isinstance(k, int) or k < 1:
            raise ValueError("k must be a positive integer")

        self.k = k

    @staticmethod
    def _key(item: dict[str, Any]) -> str:
        """
        Generate a stable identity for an evidence chunk.

        Prefer document/version/page/chunk identity.
        Fall back to chunk_id or text when metadata is incomplete.
        """
        identity_fields = (
            "document_id",
            "version",
            "file_hash",
            "page_number",
            "chunk_index",
        )

        if all(item.get(field) is not None for field in identity_fields):
            return "|".join(
                str(item[field])
                for field in identity_fields
            )

        chunk_id = item.get("chunk_id")

        if chunk_id:
            return f"chunk_id:{chunk_id}"

        text = item.get("text")

        if text:
            return f"text:{text.strip()}"

        raise ValueError(
            "Cannot identify evidence item: missing chunk identity "
            "and text"
        )

    def fuse(
        self,
        result_lists: list[list[dict[str, Any]]],
        top_k: int = 10,
        source_names: Optional[list[str]] = None,
    ) -> list[dict[str, Any]]:
        """
        Combine ranked retrieval lists using Reciprocal Rank Fusion.

        RRF score:
            score(d) = sum(1 / (k + rank))

        Duplicate evidence chunks are merged.
        A chunk contributes at most once per retrieval list.
        """

        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        if source_names is not None:
            if len(source_names) != len(result_lists):
                raise ValueError(
                    "source_names must match the number of result lists"
                )

        combined: dict[str, dict[str, Any]] = {}
        scores: dict[str, float] = {}
        sources: dict[str, list[str]] = {}

        for list_index, result_list in enumerate(result_lists):

            if source_names is not None:
                source_name = source_names[list_index]
            else:
                source_name = f"retrieval_{list_index + 1}"

            seen_in_list: set[str] = set()

            for rank, item in enumerate(result_list, start=1):

                if not isinstance(item, dict):
                    raise TypeError(
                        "Every retrieval result must be a dictionary"
                    )

                key = self._key(item)

                # Avoid duplicate score contribution from the same
                # retrieval source.
                if key in seen_in_list:
                    continue

                seen_in_list.add(key)

                contribution = 1.0 / (self.k + rank)

                scores[key] = (
                    scores.get(key, 0.0) + contribution
                )

                if key not in combined:
                    combined[key] = dict(item)
                    sources[key] = []
                else:
                    # Preserve useful fields from both retrievers.
                    for field, value in item.items():
                        if (
                            field not in combined[key]
                            or combined[key][field] is None
                        ):
                            combined[key][field] = value

                if source_name not in sources[key]:
                    sources[key].append(source_name)

        ranked = sorted(
            scores.items(),
            key=lambda entry: entry[1],
            reverse=True,
        )

        results = []

        for key, score in ranked[:top_k]:
            results.append({
                **combined[key],
                "rrf_score": score,
                "retrieval_sources": sources[key],
            })

        return results
