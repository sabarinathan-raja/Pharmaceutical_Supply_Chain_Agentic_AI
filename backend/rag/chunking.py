
import re
import hashlib
from typing import Any

from backend.rag.text_cleaner import TextCleaner
from backend.rag.metadata_extractor import MetadataExtractor


class DocumentChunker:

    HEADING_PATTERNS = [
        re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$"),
        re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+.+$"),
        re.compile(
            r"^\s*(SECTION|CHAPTER)\s+\w+.*$",
            re.IGNORECASE,
        ),
    ]

    def __init__(
        self,
        chunk_size: int = 700,
        overlap: int = 100,
    ):
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")

        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap must be smaller than chunk_size")

        self.chunk_size = chunk_size
        self.overlap = overlap
        self.cleaner = TextCleaner()
        self.metadata_extractor = MetadataExtractor()

    def _is_heading(self, line: str) -> bool:
        return any(
            pattern.match(line)
            for pattern in self.HEADING_PATTERNS
        )

    def _is_table_row(self, line: str) -> bool:
        value = line.strip()

        return (
            (value.startswith("|") and value.endswith("|"))
            or (
                "\t" in value
                and len(value.split("\t")) >= 2
            )
        )

    def _is_table_separator(self, line: str) -> bool:
        value = line.strip()

        return (
            "-" in value
            and bool(re.fullmatch(r"\|?[\s:|-]+\|?", value))
        )

    def _extract_blocks(
        self,
        text: str,
    ) -> list[dict[str, Any]]:

        blocks = []
        heading = None
        paragraph = []
        table = []

        def flush_paragraph():
            if paragraph:
                value = "\n".join(paragraph).strip()
                if value:
                    blocks.append({
                        "text": value,
                        "type": "paragraph",
                        "section_heading": heading,
                    })
                paragraph.clear()

        def flush_table():
            if table:
                value = "\n".join(table).strip()
                if value:
                    blocks.append({
                        "text": value,
                        "type": "table",
                        "section_heading": heading,
                    })
                table.clear()

        for raw_line in text.splitlines():
            line = raw_line.strip()

            if not line:
                flush_paragraph()
                flush_table()
                continue

            if self._is_heading(line):
                flush_paragraph()
                flush_table()

                heading = line.lstrip("#").strip()

                blocks.append({
                    "text": heading,
                    "type": "heading",
                    "section_heading": heading,
                })
                continue

            if self._is_table_row(line):
                flush_paragraph()
                table.append(line)
                continue

            if self._is_table_separator(line) and table:
                table.append(line)
                continue

            flush_table()
            paragraph.append(line)

        flush_paragraph()
        flush_table()

        return blocks

    def _split_words(
        self,
        words: list[str],
    ) -> list[list[str]]:
        """Split long text with overlap exactly once."""

        step = self.chunk_size - self.overlap
        result = []

        for start in range(0, len(words), step):
            part = words[start:start + self.chunk_size]

            if part:
                result.append(part)

            if start + self.chunk_size >= len(words):
                break

        return result

    def _split_table(
        self,
        block: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Split oversized tables by rows and repeat table headers."""

        lines = block["text"].splitlines()

        if len(lines) <= 2:
            words = block["text"].split()
            return [
                {
                    **block,
                    "text": " ".join(part),
                }
                for part in self._split_words(words)
            ]

        header = lines[:2]
        data_rows = lines[2:]

        header_words = len(" ".join(header).split())

        if header_words >= self.chunk_size:
            words = block["text"].split()
            return [
                {
                    **block,
                    "text": " ".join(part),
                }
                for part in self._split_words(words)
            ]

        results = []
        current_rows = []
        current_count = header_words

        for row in data_rows:
            row_count = len(row.split())

            if current_rows and (
                current_count + row_count > self.chunk_size
            ):
                results.append({
                    **block,
                    "text": "\n".join(header + current_rows),
                })
                current_rows = []
                current_count = header_words

            current_rows.append(row)
            current_count += row_count

        if current_rows:
            results.append({
                **block,
                "text": "\n".join(header + current_rows),
            })

        return results

    def _expand_block(
        self,
        block: dict[str, Any],
    ) -> list[dict[str, Any]]:

        words = block["text"].split()

        if len(words) <= self.chunk_size:
            return [block]

        if block["type"] == "table":
            return self._split_table(block)

        return [
            {
                **block,
                "text": " ".join(part),
            }
            for part in self._split_words(words)
        ]

    def _make_chunk_id(
        self,
        metadata: dict[str, Any],
        page_number: Any,
        chunk_index: int,
        text: str,
    ) -> str:

        identity = "|".join([
            str(metadata.get("document_id", "")),
            str(metadata.get("version", "")),
            str(page_number),
            str(chunk_index),
            text,
        ])

        return hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()

    def create_chunks(
        self,
        pages: list[dict[str, Any]],
        metadata: dict[str, Any],
    ) -> list[dict[str, Any]]:

        chunks = []
        global_index = 0

        for page in pages:
            cleaned = self.cleaner.clean(
                page.get("text", "")
            )

            if not cleaned:
                continue

            page_number = page.get("page_number", 1)

            # Preserve source metadata expected by MetadataExtractor.
            page_context = {
                **page,
                "page_number": page_number,
                "source_file": page.get(
                    "source_file", "unknown"
                ),
                "source_type": page.get(
                    "source_type", "UNKNOWN"
                ),
            }

            blocks = self._extract_blocks(cleaned)

            expanded = []

            for block in blocks:
                expanded.extend(self._expand_block(block))

            current_blocks = []
            current_count = 0
            previous_words = []
            page_offset = 0

            def emit_chunk():
                nonlocal global_index
                nonlocal current_blocks
                nonlocal current_count
                nonlocal previous_words
                nonlocal page_offset

                if not current_blocks:
                    return

                chunk_text = "\n".join(
                    item["text"] for item in current_blocks
                ).strip()

                if not chunk_text:
                    return

                words = chunk_text.split()

                chunk_metadata = (
                    self.metadata_extractor.build_chunk_metadata(
                        metadata,
                        page_context,
                    )
                )

                headings = list(dict.fromkeys(
                    item["section_heading"]
                    for item in current_blocks
                    if item.get("section_heading")
                ))

                content_types = list(dict.fromkeys(
                    item["type"]
                    for item in current_blocks
                ))

                chunk_id = self._make_chunk_id(
                    metadata,
                    page_number,
                    global_index,
                    chunk_text,
                )

                chunks.append({
                    "chunk_id": chunk_id,
                    "text": chunk_text,
                    "chunk_index": global_index,
                    "start_word": page_offset,
                    "end_word": page_offset + len(words),
                    "section_heading": (
                        headings[-1] if headings else None
                    ),
                    "section_headings": headings,
                    "content_types": content_types,
                    "contains_table": "table" in content_types,
                    **chunk_metadata,
                })

                global_index += 1

                page_offset += max(
                    1,
                    len(words) - self.overlap,
                )

                previous_words = (
                    words[-self.overlap:]
                    if self.overlap
                    else []
                )

                current_blocks = []
                current_count = 0

            for block in expanded:
                block_words = block["text"].split()
                block_count = len(block_words)

                if not block_words:
                    continue

                # Oversized source blocks have already been split.
                if block_count > self.chunk_size:
                    raise ValueError(
                        "Block exceeds configured chunk size"
                    )

                # A split long block is emitted independently.
                # Do not add a second overlap to it.
                is_split_block = block_count == self.chunk_size

                if is_split_block:
                    emit_chunk()

                    current_blocks = [block]
                    current_count = block_count
                    emit_chunk()
                    continue

                if (
                    current_blocks
                    and current_count + block_count > self.chunk_size
                ):
                    emit_chunk()

                    if previous_words:
                        overlap_text = " ".join(previous_words)

                        current_blocks.append({
                            "text": overlap_text,
                            "type": "overlap",
                            "section_heading": block.get(
                                "section_heading"
                            ),
                        })

                        current_count = len(previous_words)

                if (
                    current_blocks
                    and current_count + block_count > self.chunk_size
                ):
                    emit_chunk()

                current_blocks.append(block)
                current_count += block_count

            emit_chunk()

        return chunks
