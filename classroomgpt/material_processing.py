import base64
import binascii
import re
import zipfile
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Any

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_DOCUMENT_BASE64_LENGTH = 2_800_000
MAX_DOCUMENT_TEXT_LENGTH = 50_000
MAX_PDF_PAGES = 200
MAX_DOCX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_SUMMARY_SENTENCES = 12

_WORD_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_SENTENCE_PATTERN = re.compile(r"(?<=[.!?])\s+")
_STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "was",
    "were",
    "with",
}


class MaterialProcessingError(ValueError):
    """A safe, user-facing document extraction or summarization failure."""


def _check_text_size(text: str) -> str:
    normalized = text.strip()
    if not normalized:
        raise MaterialProcessingError("No readable text was found in the document.")
    if len(normalized) > MAX_DOCUMENT_TEXT_LENGTH:
        raise MaterialProcessingError(
            f"Extracted text exceeds the {MAX_DOCUMENT_TEXT_LENGTH}-character limit."
        )
    return normalized


def _extract_pdf(content: bytes) -> str:
    try:
        reader = PdfReader(BytesIO(content), strict=True)
        if len(reader.pages) > MAX_PDF_PAGES:
            raise MaterialProcessingError(f"PDFs are limited to {MAX_PDF_PAGES} pages.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except MaterialProcessingError:
        raise
    except (PdfReadError, FileNotDecryptedError, ValueError, OSError):
        raise MaterialProcessingError(
            "The PDF is invalid, encrypted, or could not be read."
        ) from None
    return _check_text_size(text)


def _extract_docx(content: bytes) -> str:
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 500 or sum(entry.file_size for entry in entries) > (
                MAX_DOCX_UNCOMPRESSED_BYTES
            ):
                raise MaterialProcessingError("The document package is too large.")
        document = Document(BytesIO(content))
    except MaterialProcessingError:
        raise
    except (
        zipfile.BadZipFile,
        PackageNotFoundError,
        XMLSyntaxError,
        KeyError,
        ValueError,
        OSError,
    ):
        raise MaterialProcessingError(
            "The DOCX document is invalid or could not be read."
        ) from None

    text_parts = [paragraph.text for paragraph in document.paragraphs]
    text_parts.extend(
        cell.text
        for table in document.tables
        for row in table.rows
        for cell in row.cells
    )
    return _check_text_size("\n".join(text_parts))


def extract_document_text(filename: str, content_base64: str) -> dict[str, Any]:
    if not filename or len(filename) > 255:
        raise MaterialProcessingError("Filename must be 1 to 255 characters.")
    if len(content_base64) > MAX_DOCUMENT_BASE64_LENGTH:
        raise MaterialProcessingError("Encoded document exceeds the upload limit.")
    try:
        content = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise MaterialProcessingError(
            "Document content must be valid base64."
        ) from None
    if not content or len(content) > MAX_DOCUMENT_BYTES:
        raise MaterialProcessingError(
            f"Documents must be between 1 byte and {MAX_DOCUMENT_BYTES} bytes."
        )

    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        document_format = "pdf"
        text = _extract_pdf(content)
    elif extension == ".docx":
        document_format = "docx"
        text = _extract_docx(content)
    elif extension in {".txt", ".md"}:
        document_format = "text"
        try:
            text = _check_text_size(content.decode("utf-8"))
        except UnicodeDecodeError:
            raise MaterialProcessingError(
                "Text documents must use UTF-8 encoding."
            ) from None
    else:
        raise MaterialProcessingError(
            "Supported document types are PDF, DOCX, TXT, and Markdown."
        )

    return {
        "filename": Path(filename).name,
        "format": document_format,
        "text": text,
        "character_count": len(text),
        "data_source": "user_provided",
    }


def summarize_text(text: str, max_sentences: int = 5) -> dict[str, Any]:
    if not text.strip():
        raise MaterialProcessingError("Text to summarize must not be empty.")
    if len(text) > MAX_DOCUMENT_TEXT_LENGTH:
        raise MaterialProcessingError(
            f"Text to summarize must be at most {MAX_DOCUMENT_TEXT_LENGTH} characters."
        )
    if (
        isinstance(max_sentences, bool)
        or not isinstance(max_sentences, int)
        or not 1 <= max_sentences <= MAX_SUMMARY_SENTENCES
    ):
        raise MaterialProcessingError(
            f"max_sentences must be an integer from 1 to {MAX_SUMMARY_SENTENCES}."
        )

    sentences = [
        sentence.strip()
        for sentence in _SENTENCE_PATTERN.split(" ".join(text.split()))
        if sentence.strip()
    ]
    if len(sentences) <= max_sentences:
        selected = sentences
    else:
        tokenized = [
            [
                word.lower()
                for word in _WORD_PATTERN.findall(sentence)
                if word.lower() not in _STOP_WORDS
            ]
            for sentence in sentences
        ]
        frequencies = Counter(word for words in tokenized for word in words)
        scored = [
            (
                sum(frequencies[word] for word in words) / max(len(words), 1),
                index,
            )
            for index, words in enumerate(tokenized)
        ]
        selected_indexes = {
            index
            for _, index in sorted(scored, key=lambda item: (-item[0], item[1]))[
                :max_sentences
            ]
        }
        selected = [
            sentence
            for index, sentence in enumerate(sentences)
            if index in selected_indexes
        ]

    return {
        "summary": " ".join(selected),
        "key_points": selected,
        "method": "extractive_frequency",
        "data_source": "user_provided",
    }
