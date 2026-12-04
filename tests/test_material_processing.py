import base64
import zipfile
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfWriter

from classroomgpt.material_processing import (
    MAX_DOCUMENT_TEXT_LENGTH,
    MaterialProcessingError,
    extract_document_text,
    summarize_text,
)


def _encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _pdf_with_text(text: str) -> bytes:
    stream_content = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        (
            b"<< /Length "
            + str(len(stream_content)).encode("ascii")
            + b" >>\nstream\n"
            + stream_content
            + b"\nendstream"
        ),
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{object_number} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(output)


def test_extract_pdf_and_docx_text_with_explicit_provenance():
    pdf_result = extract_document_text(
        "lecture.pdf",
        _encoded(_pdf_with_text("Classroom biology notes.")),
    )
    assert pdf_result == {
        "filename": "lecture.pdf",
        "format": "pdf",
        "text": "Classroom biology notes.",
        "character_count": 24,
        "data_source": "user_provided",
    }

    docx_buffer = BytesIO()
    document = Document()
    document.add_paragraph("Cell biology")
    document.add_paragraph("Study the cell membrane.")
    document.save(docx_buffer)
    docx_result = extract_document_text(
        "week-1.docx",
        _encoded(docx_buffer.getvalue()),
    )
    assert docx_result["format"] == "docx"
    assert docx_result["text"] == "Cell biology\nStudy the cell membrane."
    assert docx_result["data_source"] == "user_provided"


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("notes.pdf", "not-base64", "valid base64"),
        ("notes.exe", _encoded(b"data"), "Supported document types"),
        ("broken.docx", _encoded(b"not-a-zip"), "DOCX document is invalid"),
        ("broken.pdf", _encoded(b"not-a-pdf"), "PDF is invalid"),
    ],
)
def test_document_extraction_rejects_malformed_or_unsupported_inputs(
    filename, content, message
):
    with pytest.raises(MaterialProcessingError, match=message):
        extract_document_text(filename, content)


def test_text_and_summarization_enforce_size_and_sentence_limits():
    text = (
        "Photosynthesis converts light into chemical energy. "
        "Photosynthesis supports plant growth and food webs. "
        "The laboratory meets on Friday."
    )
    result = summarize_text(text, max_sentences=2)

    assert result["method"] == "extractive_frequency"
    assert len(result["key_points"]) == 2
    assert "Photosynthesis" in result["summary"]
    assert result["data_source"] == "user_provided"

    with pytest.raises(MaterialProcessingError, match="at most"):
        summarize_text("x" * (MAX_DOCUMENT_TEXT_LENGTH + 1))
    with pytest.raises(MaterialProcessingError, match="integer from 1 to 12"):
        summarize_text(text, max_sentences=13)


def test_pdf_page_limit_is_enforced():
    writer = PdfWriter()
    for _ in range(201):
        writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)

    with pytest.raises(MaterialProcessingError, match="limited to 200 pages"):
        extract_document_text("large.pdf", _encoded(buffer.getvalue()))


def test_docx_with_malformed_xml_returns_a_safe_extraction_error():
    buffer = BytesIO()
    Document().save(buffer)
    malformed = BytesIO()
    with (
        zipfile.ZipFile(BytesIO(buffer.getvalue())) as source,
        zipfile.ZipFile(malformed, "w") as destination,
    ):
        for entry in source.infolist():
            contents = (
                b"<w:document>"
                if entry.filename == "word/document.xml"
                else source.read(entry.filename)
            )
            destination.writestr(entry.filename, contents)

    with pytest.raises(MaterialProcessingError, match="DOCX document is invalid"):
        extract_document_text("malformed.docx", _encoded(malformed.getvalue()))
