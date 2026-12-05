
from pathlib import Path
from html.parser import HTMLParser
from typing import Any
import os

from pypdf import PdfReader


class HTMLTextExtractor(HTMLParser):

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str):
        value = data.strip()
        if value:
            self.parts.append(value)


class DocumentLoader:

    SUPPORTED = {".pdf", ".docx", ".html", ".htm", ".txt"}

    def __init__(
        self,
        enable_ocr: bool | None = None,
        ocr_language: str | None = None,
        ocr_dpi: int = 200,
    ):
        if enable_ocr is None:
            enable_ocr = (
                os.getenv("RAG_OCR_ENABLED", "false").lower()
                == "true"
            )

        self.enable_ocr = enable_ocr
        self.ocr_language = (
            ocr_language
            or os.getenv("RAG_OCR_LANGUAGE", "eng")
        )
        self.ocr_dpi = ocr_dpi

    def load(self, file_path: str | Path) -> list[dict[str, Any]]:
        path = Path(file_path)

        if not path.exists() or not path.is_file():
            raise FileNotFoundError(str(path))

        if path.suffix.lower() not in self.SUPPORTED:
            raise ValueError(
                f"Unsupported document: {path.suffix}"
            )

        extension = path.suffix.lower()

        if extension == ".pdf":
            return self._load_pdf(path)

        if extension == ".docx":
            return self._load_docx(path)

        if extension in {".html", ".htm"}:
            return self._load_html(path)

        return self._load_text(path)

    def _load_pdf(self, path: Path):
        reader = PdfReader(str(path))

        if reader.is_encrypted:
            raise ValueError("Encrypted PDF is not supported")

        pages = []
        pages_requiring_ocr = []

        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""

            if text.strip():
                pages.append({
                    "page_number": number,
                    "text": text,
                    "source_file": path.name,
                    "source_type": "PDF",
                    "extraction_method": "TEXT",
                })
            elif self.enable_ocr:
                pages_requiring_ocr.append(number)
            else:
                pages.append({
                    "page_number": number,
                    "text": "",
                    "source_file": path.name,
                    "source_type": "PDF",
                    "extraction_method": "TEXT_EMPTY",
                })

        if pages_requiring_ocr:
            ocr_pages = self._ocr_pdf_pages(
                path,
                pages_requiring_ocr,
            )
            pages.extend(ocr_pages)

        return sorted(
            pages,
            key=lambda item: item["page_number"],
        )

    def _ocr_pdf_pages(
        self,
        path: Path,
        page_numbers: list[int],
    ) -> list[dict[str, Any]]:
        try:
            from pdf2image import convert_from_path
            import pytesseract
        except ImportError as exc:
            raise RuntimeError(
                "OCR dependencies missing. Install "
                "pytesseract and pdf2image."
            ) from exc

        tesseract_cmd = os.getenv("TESSERACT_CMD")

        if tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

        poppler_path = os.getenv("POPPLER_PATH")

        result = []

        for page_number in page_numbers:
            images = convert_from_path(
                str(path),
                dpi=self.ocr_dpi,
                first_page=page_number,
                last_page=page_number,
                poppler_path=poppler_path or None,
            )

            if not images:
                continue

            text = pytesseract.image_to_string(
                images[0],
                lang=self.ocr_language,
            )

            result.append({
                "page_number": page_number,
                "text": text,
                "source_file": path.name,
                "source_type": "PDF",
                "extraction_method": "OCR",
                "ocr_language": self.ocr_language,
            })

        return result

    def _load_docx(self, path: Path):
        try:
            from docx import Document
        except ImportError as exc:
            raise RuntimeError("Install python-docx") from exc

        document = Document(str(path))
        parts = []

        for paragraph in document.paragraphs:
            if paragraph.text.strip():
                parts.append(paragraph.text.strip())

        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(
                    cell.text.strip()
                    for cell in row.cells
                ))

        text = "\n".join(parts)

        return [{
            "page_number": 1,
            "text": text,
            "source_file": path.name,
            "source_type": "DOCX",
            "extraction_method": "TEXT",
        }] if text.strip() else []

    def _load_html(self, path: Path):
        parser = HTMLTextExtractor()

        parser.feed(
            path.read_text(
                encoding="utf-8",
                errors="replace",
            )
        )

        return [{
            "page_number": 1,
            "text": "\n".join(parser.parts),
            "source_file": path.name,
            "source_type": "HTML",
            "extraction_method": "TEXT",
        }] if parser.parts else []

    def _load_text(self, path: Path):
        text = path.read_text(
            encoding="utf-8",
            errors="replace",
        )

        return [{
            "page_number": 1,
            "text": text,
            "source_file": path.name,
            "source_type": "TXT",
            "extraction_method": "TEXT",
        }] if text.strip() else []
