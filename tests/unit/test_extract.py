"""EYWA-398 (Option a): upstream text extraction for OneShotFolderSource.

Stdlib-only extractors: OOXML (ZIP+XML), minimal PDF FlateDecode
stream text, and local tesseract OCR for images.  Metadata is never
extracted: docProps/EXIF are not read, tracked deletions and
comments are excluded.
"""

from __future__ import annotations

import io
import shutil
import zipfile
import zlib

import pytest

from digital_twins.ingest import extract as ex
from digital_twins.ingest.onshot import OneShotFolderSource


def _make_docx(path, body_xml, extra=None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", body_xml)
        z.writestr("docProps/core.xml",
                   "<cp:coreProps><dc:creator>Secret Author</dc:creator></cp:coreProps>")
        for name, data in (extra or {}).items():
            z.writestr(name, data)


def test_docx_extracts_text_and_strips_metadata(tmp_path):
    p = tmp_path / "a.docx"
    _make_docx(
        p,
        '<w:document xmlns:w="urn:x"><w:body>'
        '<w:p><w:r><w:t>EYWA398-DOCX-TEXT</w:t></w:r></w:p>'
        '<w:p><w:del><w:r><w:delText>DELETED-TEXT</w:delText></w:r></w:del></w:p>'
        '</w:body></w:document>',
        extra={"word/comments.xml": "<c:comments><c:comment>SECRET-COMMENT</c:comment></c:comments>"},
    )
    text = ex.extract_text(p)
    assert "EYWA398-DOCX-TEXT" in text
    assert "Secret Author" not in text
    assert "DELETED-TEXT" not in text
    assert "SECRET-COMMENT" not in text


def test_pptx_extracts_slide_text(tmp_path):
    p = tmp_path / "a.pptx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("ppt/slides/slide1.xml",
                   '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><p:cSld><p:sp><p:txBody>'
                   '<a:p><a:r><a:t>EYWA398-PPTX-TEXT</a:t></a:r></a:p>'
                   '</p:txBody></p:sp></p:cSld></p:sld>')
        z.writestr("ppt/notesSlides/notesSlide1.xml",
                   '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><p:cSld><a:p><a:r><a:t>NOTE-SECRET</a:t></a:r></a:p></p:cSld></p:sld>')
    text = ex.extract_text(p)
    assert "EYWA398-PPTX-TEXT" in text
    assert "NOTE-SECRET" not in text


def test_xlsx_extracts_shared_and_inline_strings(tmp_path):
    p = tmp_path / "a.xlsx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("xl/sharedStrings.xml",
                   '<sst xmlns="urn:x"><si><t>EYWA398-XLSX-SHARED</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet xmlns="urn:x"><sheetData><row>'
                   '<c t="s"><v>0</v></c><c t="inlineStr"><is><t>EYWA398-XLSX-INLINE</t></is></c>'
                   '</row></sheetData></worksheet>')
    text = ex.extract_text(p)
    assert "EYWA398-XLSX-SHARED" in text
    assert "EYWA398-XLSX-INLINE" in text


def _make_pdf(path, text):
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    stream = zlib.compress(content)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(buf.tell())
        buf.write(f"{i} 0 obj\n".encode())
        buf.write(obj + b"\nendobj\n")
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode())
    buf.write(b"0000000000 65535 f \n")
    for off in offsets:
        buf.write(f"{off:010d} 00000 n \n".encode())
    buf.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode())
    path.write_bytes(buf.getvalue())


def test_pdf_extracts_flate_stream_text(tmp_path):
    p = tmp_path / "a.pdf"
    _make_pdf(p, "EYWA398-PDF-TEXT")
    assert "EYWA398-PDF-TEXT" in ex.extract_text(p)


def test_plain_text_passthrough(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("EYWA398-PLAIN", encoding="utf-8")
    assert ex.extract_text(p) == "EYWA398-PLAIN"


def test_unknown_extension_keeps_legacy_text_read(tmp_path):
    p = tmp_path / "a.xyz"
    p.write_bytes(b"hello \xff\xfe binary")
    text = ex.extract_text(p)
    assert "hello" in text
    assert "\ufffd" in text  # legacy errors="replace"


def test_image_without_tesseract_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    p = tmp_path / "a.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n")
    assert ex.extract_text(p) == ""


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_image_ocr_via_local_tesseract(tmp_path):
    # 1x1 transparent PNG: OCR yields no text but must not crash.
    import base64
    p = tmp_path / "a.png"
    p.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="))
    assert isinstance(ex.extract_text(p), str)


def test_onshot_source_uses_extraction(tmp_path):
    p = tmp_path / "doc.docx"
    _make_docx(p, '<w:document xmlns:w="urn:x"><w:body><w:p><w:r>'
                  '<w:t>EYWA398-ONSHOT</w:t></w:r></w:p></w:body></w:document>')
    (item,) = list(OneShotFolderSource(tmp_path).read(since=None))
    assert "EYWA398-ONSHOT" in item.content
