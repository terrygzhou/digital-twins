"""One-shot folder source (feature 016, FR-3).

``OneShotFolderSource`` conforms to the ``Source`` contract
(``prerequisites()`` / ``read(since)`` / ``close()``) but takes a
caller-supplied ``Path`` instead of reading a config entry — the folder
arrives at call time via the ``kb_ingest_folder`` tool args, never from
config (FR-6).  Read semantics mirror ``FsSource.read`` exactly
(recursive walk, relative keys, mtime ts, ``errors="replace"`` reads,
``metadata["path"]``) so dedup behaviour matches the config-fixed
``fs`` source (FR-7).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from digital_twins.sources.base import Capability, IngestItem, Source

CAPABILITY = Capability(runtime=None, credential=None, prefix="folder:")

#: Raster images carry binary content — read as bytes and tag the
#: item so the pipeline routes it to image extraction (mirrors
#: ``FsSource.read``).
_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _cjk_fraction(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if "\u4e00" <= c <= "\u9fff") / len(chars)


def _ocr_pdf_text(path: Path) -> str:
    """Render pages with PyMuPDF and OCR them (tesseract chi_sim+eng).

    Needed for Chinese PDFs whose fonts lack a ToUnicode CMap: the
    text layer exists but maps to wrong glyphs, so pypdf yields
    pseudo-CJK garbage.  No-op when fitz/tesseract are unavailable.
    """
    import shutil
    import subprocess

    if not shutil.which("tesseract"):
        return ""
    try:
        import fitz
    except ImportError:
        return ""
    parts = []
    with fitz.open(str(path)) as doc:
        for page in doc:
            try:
                pix = page.get_pixmap(dpi=200)
                out = subprocess.run(
                    ["tesseract", "stdin", "stdout", "-l", "chi_sim+eng"],
                    input=pix.tobytes("png"),
                    capture_output=True, timeout=120,
                )
            except Exception:
                continue
            parts.append(out.stdout.decode("utf-8", "replace"))
    return "\n".join(parts)


def _extract_pdf_text(path: Path) -> str:
    """Real text layer via pypdf, with an OCR fallback.

    Some Chinese PDFs have a text layer whose font encoding maps
    glyphs to wrong codepoints (no ToUnicode CMap): the extracted
    text is mostly non-ASCII yet rarely real CJK.  When that
    signature shows up, OCR the pages instead.  Scanned pages yield
    little/no text layer and fall through to OCR too.
    """
    from pypdf import PdfReader

    parts = []
    for page in PdfReader(str(path)).pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            continue
    text = "\n".join(parts)
    chars = [c for c in text if not c.isspace()]
    non_ascii = (sum(1 for c in chars if ord(c) > 127) / len(chars)
                 if chars else 0.0)
    suspicious = bool(chars) and non_ascii > 0.25 and _cjk_fraction(text) < 0.35
    if suspicious or not text.strip():
        ocr = _ocr_pdf_text(path)
        if ocr.strip():
            return ocr
    return text


def _xml_text_parts(path: Path, members: list[str], tag: str) -> str:
    """Pull text nodes out of OOXML members (stdlib only).

    ``tag`` is the local name to collect (``w:t`` for docx,
    ``a:t`` for pptx, ``t`` for xlsx shared strings).  Members that
    are missing or malformed are skipped.
    """
    import zipfile
    import xml.etree.ElementTree as ET

    chunks = []
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        for member in members:
            if member not in names:
                continue
            try:
                root = ET.fromstring(zf.read(member))
            except ET.ParseError:
                continue
            for el in root.iter():
                if el.tag.rsplit("}", 1)[-1] == tag and el.text:
                    chunks.append(el.text)
    return "\n".join(chunks)


def _extract_office_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".docx":
        return _xml_text_parts(path, ["word/document.xml"], "t")
    if ext == ".pptx":
        import zipfile
        with zipfile.ZipFile(path) as zf:
            slides = sorted(
                n for n in zf.namelist()
                if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        return _xml_text_parts(path, slides, "t")
    if ext in (".xlsx", ".xlsm"):
        return _xml_text_parts(path, ["xl/sharedStrings.xml"], "t")
    return ""


class OneShotFolderSource(Source):
    """A folder chosen at call time, not in config.

    ``source_name`` defaults to ``"folder"`` and is stamped onto
    ``metadata["source_name"]`` so the MCP body can pass it through as
    the pipeline's source tag without a config entry.
    """

    name = "folder"
    capability = CAPABILITY

    def __init__(self, path: Path | str, source_name: str = "folder",
                 recursive: bool = True):
        self.path = Path(path)
        self.source_name = source_name
        self.recursive = recursive

    def prerequisites(self) -> list:
        if not self.path.exists():
            return [
                f"path '{self.path}' does not exist — supply a readable "
                f"directory"
            ]
        if not self.path.is_dir():
            return [
                f"path '{self.path}' is not a directory — supply a "
                f"readable directory"
            ]
        return []

    def read(self, since: str | None) -> Iterator[IngestItem]:
        # NOTE: ``since`` is deliberately ignored.  The pipeline's
        # cursor is a single global MAX(last_key) per source_name,
        # shared across every one-shot folder; a fresh staging dir
        # whose files were staged *before* a previous upload's file
        # would otherwise be silently skipped (ts <= since).  The
        # folder itself is the universe for this run — dedup is by
        # chunk content-hash in the pipeline, before embedding.
        if self.recursive:
            paths = sorted(self.path.rglob("*"))
        else:
            paths = sorted(self.path.glob("*"))
        for path in paths:
            if not path.is_file():
                continue
            mtime = path.stat().st_mtime
            ts = datetime.fromtimestamp(mtime, timezone.utc).isoformat(
                timespec="microseconds")
            ext = path.suffix.lower()
            # Documents: extract the real text layer instead of
            # chunking raw bytes (PDFs/Office files are ZIP/XML or
            # compressed streams — read_text gives garbage chunks
            # that embed and search poorly).  Fall back to a plain
            # text read when extraction yields nothing (e.g. a
            # scanned-only PDF) so the file still ingests.
            if ext in _IMAGE_MIME:
                yield IngestItem(
                    key=str(path.relative_to(self.path)),
                    content=path.read_bytes(),
                    ts=ts,
                    metadata={
                        "path": str(path),
                        "source_name": self.source_name,
                        "is_image": True,
                        "mime": _IMAGE_MIME[ext],
                    },
                )
                continue
            text = ""
            try:
                if ext == ".pdf":
                    text = _extract_pdf_text(path)
                elif ext in (".docx", ".pptx", ".xlsx", ".xlsm"):
                    text = _extract_office_text(path)
            except Exception:
                text = ""
            if not text.strip():
                text = path.read_text(encoding="utf-8", errors="replace")
            yield IngestItem(
                key=str(path.relative_to(self.path)),
                content=text,
                ts=ts,
                metadata={
                    "path": str(path),
                    "source_name": self.source_name,
                },
            )

    def close(self) -> None:
        pass
