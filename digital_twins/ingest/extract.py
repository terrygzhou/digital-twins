"""Text extraction for ``OneShotFolderSource`` (EYWA-398, Option a).

Stdlib-only extractors so ``kb_ingest_folder`` can ingest the
document formats the upload feature accepts:

- plain text / markdown: UTF-8, ``errors="replace"`` (legacy behaviour)
- DOCX / PPTX / XLSX: ZIP + XML; only body/slide/cell text is read.
  ``docProps/*`` (author, timestamps), comments, notes, and tracked
  deletions (``w:del``/``w:delText``) are never extracted — that is
  the FR-18 metadata-stripping contract.
- PDF: FlateDecode content streams, ``Tj``/``TJ`` string operands.
  The Info dictionary (author/title) is never read.
- images (PNG/JPEG): local ``tesseract`` OCR subprocess only — no
  network, no external service.  When tesseract is unavailable the
  result is ``""`` so the caller can report no extractable content
  instead of ingesting garbage.

Any other extension falls back to the legacy plain-text read
(``errors="replace"``), preserving ``FsSource`` read semantics for
non-document files (feature 016 FR-7).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

_TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".csv"}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
_OOXML_SUFFIXES = {".docx", ".pptx", ".xlsx"}
_OCR_TIMEOUT_SECONDS = 30


def extract_text(path: Path) -> str:
    """Extract plain text from ``path``; ``""`` when none is available."""
    suffix = Path(path).suffix.lower()
    try:
        if suffix in _TEXT_SUFFIXES:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        if suffix == ".docx":
            return _extract_docx(Path(path))
        if suffix == ".pptx":
            return _extract_pptx(Path(path))
        if suffix == ".xlsx":
            return _extract_xlsx(Path(path))
        if suffix == ".pdf":
            return _extract_pdf(Path(path))
        if suffix in _IMAGE_SUFFIXES:
            return _ocr_image(Path(path))
    except (OSError, zipfile.BadZipFile, ET.ParseError, ValueError):
        return ""
    return Path(path).read_text(encoding="utf-8", errors="replace")


# ── OOXML ──────────────────────────────────────────────────────────────

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _read_xml(zf: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        return ET.fromstring(zf.read(name))
    except (KeyError, ET.ParseError, zlib.error):
        return None


def _join_texts(root: ET.Element, text_tags: set[str], skip_tags: set[str]) -> list[str]:
    out: list[str] = []

    def walk(node: ET.Element) -> None:
        if _local(node.tag) in skip_tags:
            return  # tracked deletions and their contents are dropped
        if _local(node.tag) in text_tags and node.text:
            out.append(node.text)
        for child in node:
            walk(child)

    walk(root)
    return out


def _extract_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        root = _read_xml(zf, "word/document.xml")
        if root is None:
            return ""
        # w:delText / w:del contents excluded via skip_tags; comments
        # and docProps parts are never opened.
        parts = _join_texts(root, {"t"}, {"del", "delText", "ins"})
        return " ".join(parts)


def _extract_pptx(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = sorted(n for n in zf.namelist()
                       if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        for name in names:
            root = _read_xml(zf, name)
            if root is not None:
                parts.extend(_join_texts(root, {"t"}, set()))
    return " ".join(parts)


def _extract_xlsx(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        root = _read_xml(zf, "xl/sharedStrings.xml")
        if root is not None:
            for si in root.iter():
                if _local(si.tag) == "si":
                    shared.append("".join(t.text or "" for t in si.iter()
                                          if _local(t.tag) == "t"))
        sheet_names = sorted(n for n in zf.namelist()
                             if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        for name in sheet_names:
            sroot = _read_xml(zf, name)
            if sroot is None:
                continue
            for cell in sroot.iter():
                if _local(cell.tag) != "c":
                    continue
                t = cell.get("t")
                if t == "s":
                    for v in cell:
                        if _local(v.tag) == "v" and v.text and v.text.isdigit():
                            idx = int(v.text)
                            if 0 <= idx < len(shared):
                                parts.append(shared[idx])
                elif t == "inlineStr":
                    parts.extend(t.text or "" for t in cell.iter()
                                 if _local(t.tag) == "t")
                elif t == "str":
                    for v in cell:
                        if _local(v.tag) == "v" and v.text:
                            parts.append(v.text)
    return " ".join(parts)


# ── PDF (minimal FlateDecode stream text) ─────────────────────────────

def _unescape_pdf_literal(body: bytes) -> str:
    out = bytearray()
    i = 0
    while i < len(body):
        c = body[i]
        if c == 0x5C and i + 1 < len(body):  # backslash
            nxt = body[i + 1]
            if nxt in b"nrtbf":
                out.append({0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}[nxt])
                i += 2
                continue
            if nxt in b"()\\":
                out.append(nxt)
                i += 2
                continue
            if 0x30 <= nxt <= 0x37:  # octal, up to 3 digits
                j = i + 1
                oct_digits = b""
                while j < len(body) and len(oct_digits) < 3 and 0x30 <= body[j] <= 0x37:
                    oct_digits += bytes([body[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
                continue
            i += 2
            continue
        out.append(c)
        i += 1
    return out.decode("latin-1", errors="replace")


def _extract_pdf(path: Path) -> str:
    data = Path(path).read_bytes()
    chunks: list[str] = []
    for m in re.finditer(rb"stream\r?\n", data):
        start = m.end()
        end = data.find(b"endstream", start)
        if end == -1:
            continue
        raw = data[start:end].rstrip(b"\r\n")
        try:
            decoded = zlib.decompress(raw)
        except zlib.error:
            continue  # uncompressed/other filters: skip, never mojibake
        # Literal strings shown via Tj, hex strings via <...>, TJ arrays.
        for sm in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*Tj", decoded):
            chunks.append(_unescape_pdf_literal(sm.group(0)[:-2].lstrip(b"(")))
        for sm in re.finditer(rb"<([0-9A-Fa-f\s]+)>\s*Tj", decoded):
            hex_str = re.sub(rb"\s+", b"", sm.group(1))
            if len(hex_str) % 2 == 0:
                try:
                    chunks.append(bytes.fromhex(hex_str.decode()).decode("latin-1", errors="replace"))
                except ValueError:
                    pass
        for sm in re.finditer(rb"\[(.*?)\]\s*TJ", decoded, re.DOTALL):
            for lm in re.finditer(rb"\((?:\\.|[^\\()])*\)", sm.group(1)):
                chunks.append(_unescape_pdf_literal(lm.group(0)[1:-1]))
    return " ".join(c for c in chunks if c.strip())


# ── Images: local OCR only ────────────────────────────────────────────

def _ocr_image(path: Path) -> str:
    if shutil.which("tesseract") is None:
        return ""
    try:
        result = subprocess.run(
            ["tesseract", str(path), "stdout", "--psm", "6"],
            capture_output=True, text=True, timeout=_OCR_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()
