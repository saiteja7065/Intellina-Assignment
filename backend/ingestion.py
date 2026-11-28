"""PDF/text extraction, chunking and metadata tagging (Step 2).

Every chunk carries: filename, doc_type, page, section_heading, plus
document_id / chunk_index so it can be traced back and deleted later.
"""
import re
from collections import Counter
from pathlib import Path

import pymupdf

from rag_engine import embed_documents, get_user_collection

CHUNK_TARGET = 700   # preferred chunk length (chars)
CHUNK_MIN = 500      # never cut a chunk shorter than this (unless text ends)
CHUNK_MAX = 800      # hard upper bound
CHUNK_OVERLAP = 100  # chars shared between consecutive chunks

_HEADING_PATTERN = re.compile(
    r"^(chapter|unit|section|module|part|lesson|topic)\s+[\w.]+|^\d+(\.\d+)*\.?\s+[A-Z]",
    re.IGNORECASE,
)


# ---------------------------------------------------------------- headings --

def _looks_like_heading_text(line: str) -> bool:
    line = line.strip()
    if not line or len(line) > 100 or line.endswith((".", ",", ";", "?")):
        return False
    if _HEADING_PATTERN.match(line):
        return True
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters) and len(line) <= 70


# ---------------------------------------------------------------- chunking --

def _clean(text: str) -> str:
    text = re.sub(r"-\n(?=[a-z])", "", text)      # re-join hyphenated line breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_points(text: str) -> list[tuple[int, int]]:
    """Return (start, end) spans of ~500-800 chars with ~100 chars overlap,
    preferring to cut at a paragraph or sentence boundary."""
    spans = []
    n = len(text)
    start = 0
    while start < n:
        if n - start <= CHUNK_MAX:
            spans.append((start, n))
            break
        window = text[start + CHUNK_MIN : start + CHUNK_MAX]
        cut = -1
        for pattern in ("\n\n", ". ", "? ", "! ", "\n", "; ", " "):
            pos = window.rfind(pattern)
            if pos != -1:
                cut = start + CHUNK_MIN + pos + len(pattern)
                break
        end = cut if cut != -1 else start + CHUNK_TARGET
        spans.append((start, end))
        nxt = end - CHUNK_OVERLAP
        space = text.find(" ", nxt, end)          # start overlap on a word boundary
        start = space + 1 if space != -1 else nxt
    return spans


def _chunk_page(text: str, headings: list[tuple[int, str]], current_heading: str):
    """Chunk one page. `headings` are (offset, heading) found on this page.
    Returns (chunks, heading_in_effect_at_page_end)."""
    chunks = []
    for start, end in _split_points(text):
        # The section in effect at the chunk start (a heading printed at the top
        # of the chunk wins), followed by any further sections the chunk runs into,
        # so a citation names every section the text comes from.
        at_top = any(start <= off <= start + CHUNK_OVERLAP for off, _ in headings)
        before = [h for off, h in headings if off < start]
        carried = [] if at_top else [before[-1] if before else current_heading]
        inside = [h for off, h in headings if start <= off < end]
        sections = [s for s in [*carried, *inside] if s]
        heading = " / ".join(dict.fromkeys(sections))
        chunk_text = text[start:end].strip()
        if chunk_text:
            chunks.append((chunk_text, heading))
    for _, h in headings:
        current_heading = h
    return chunks, current_heading


# --------------------------------------------------------------- extraction --

def _pdf_pages(file_path: Path):
    """Yield (page_number, page_text, [(offset, heading), ...]) for each page."""
    doc = pymupdf.open(file_path)
    try:
        pages = [p.get_text("dict") for p in doc]
    finally:
        doc.close()

    # Body font size = the size most characters are printed in.
    sizes = Counter()
    for page in pages:
        for block in page["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    sizes[round(span["size"], 1)] += len(span["text"].strip())
    body_size = sizes.most_common(1)[0][0] if sizes else 11.0

    for page_no, page in enumerate(pages, start=1):
        parts: list[str] = []
        headings: list[tuple[int, str]] = []
        length = 0
        for block in page["blocks"]:
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = "".join(s["text"] for s in line["spans"]).strip()
                big = max(s["size"] for s in spans) >= body_size * 1.15
                bold = all(s["flags"] & 16 for s in spans)
                is_heading = len(text) <= 100 and not text.endswith((".", ",")) and (
                    big or (bold and len(text) <= 80) or _looks_like_heading_text(text)
                )
                if is_heading:
                    headings.append((length, text))
                parts.append(text + "\n")
                length += len(text) + 1
            parts.append("\n")
            length += 1
        raw = "".join(parts)
        cleaned = _clean(raw)
        # cleaning shrinks text slightly; re-locate headings in the cleaned text
        located = []
        for _, h in headings:
            pos = cleaned.find(h)
            if pos != -1:
                located.append((pos, h))
        located.sort()
        yield page_no, cleaned, located


def _txt_pages(file_path: Path):
    """Text files have no pages; form-feed characters are treated as page breaks
    if present, otherwise the whole file is one page (page 0 = 'no page')."""
    data = file_path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    raw_pages = text.split("\f")
    paged = len(raw_pages) > 1
    for idx, raw in enumerate(raw_pages, start=1):
        lines = raw.splitlines()
        headings = []
        offset = 0
        out = []
        for i, line in enumerate(lines):
            stripped = line.strip()
            underline = i + 1 < len(lines) and re.fullmatch(r"[=\-]{3,}", lines[i + 1].strip() or "x")
            if stripped.startswith("#"):
                stripped = stripped.lstrip("#").strip()
                headings.append((offset, stripped))
            elif re.fullmatch(r"[=\-]{3,}", stripped):
                continue  # underline of the previous heading
            elif underline or _looks_like_heading_text(stripped):
                headings.append((offset, stripped))
            out.append(stripped)
            offset += len(stripped) + 1
        cleaned = _clean("\n".join(out))
        located = [(cleaned.find(h), h) for _, h in headings if h and cleaned.find(h) != -1]
        located.sort()
        yield (idx if paged else 0), cleaned, located


# ------------------------------------------------------------------ public --

def extract_chunks_with_metadata(file_path: Path, filename: str, doc_type: str) -> tuple[list[dict], int]:
    """Return (chunks, page_count). Each chunk = {"text", "metadata"}."""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        pages = _pdf_pages(file_path)
    elif suffix == ".txt":
        pages = _txt_pages(file_path)
    else:
        raise ValueError("Only PDF and .txt files are supported")

    chunks: list[dict] = []
    page_count = 0
    current_heading = ""
    for page_no, text, headings in pages:
        page_count += 1
        if not text:
            continue
        page_chunks, current_heading = _chunk_page(text, headings, current_heading)
        for chunk_text, heading in page_chunks:
            chunks.append({
                "text": chunk_text,
                "metadata": {
                    "filename": filename,
                    "doc_type": doc_type,
                    "page": page_no,
                    "section_heading": heading[:200],
                },
            })
    return chunks, page_count


def index_document(user_id: int, document_id: int, file_path: Path, filename: str, doc_type: str) -> tuple[int, int]:
    """Extract, chunk, embed and store a document. Returns (chunk_count, page_count)."""
    chunks, page_count = extract_chunks_with_metadata(file_path, filename, doc_type)
    if not chunks:
        return 0, page_count

    texts = [c["text"] for c in chunks]
    vectors = embed_documents(texts)
    metadatas = []
    for i, c in enumerate(chunks):
        meta = dict(c["metadata"])
        meta.update({"user_id": user_id, "document_id": document_id, "chunk_index": i})
        metadatas.append(meta)

    get_user_collection(user_id).add(
        ids=[f"doc{document_id}_chunk{i}" for i in range(len(chunks))],
        documents=texts,
        embeddings=vectors,
        metadatas=metadatas,
    )
    return len(chunks), page_count


def remove_document_chunks(user_id: int, document_id: int) -> None:
    get_user_collection(user_id).delete(where={"document_id": document_id})
