"""Heading-aware chunking with character overlap.

Each Markdown heading starts a new section.  Within a section, the text is cut
at natural boundaries where possible (paragraph, line, sentence), with a small
overlap so an answer that straddles a boundary is still recoverable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Chunk
from .text import clean_document, md_heading, stable_short_id


@dataclass
class _Section:
    heading: str
    content: str
    start: int


def split_sections(text: str) -> list[_Section]:
    """Split a Markdown-like document into ``(heading path, content, offset)``."""

    text = clean_document(text)
    lines = text.splitlines(keepends=True)
    line_starts: list[int] = []
    cursor = 0
    for line in lines:
        line_starts.append(cursor)
        cursor += len(line)

    stack: dict[int, str] = {}
    heading = ""
    content_start = 0
    sections: list[_Section] = []

    def flush(end: int) -> None:
        if end <= content_start:
            return
        raw = text[content_start:end]
        stripped = raw.strip()
        if not stripped:
            return
        leading = len(raw) - len(raw.lstrip())
        sections.append(_Section(heading=heading, content=stripped, start=content_start + leading))

    for index, line in enumerate(lines):
        found = md_heading(line.rstrip("\n"))
        if not found:
            continue
        flush(line_starts[index])
        level, title = found
        stack[level] = title
        for old_level in list(stack):
            if old_level > level:
                del stack[old_level]
        heading = " > ".join(stack[key] for key in sorted(stack))
        content_start = line_starts[index] + len(line)

    flush(len(text))
    if not sections and text.strip():
        sections.append(_Section(heading="", content=text, start=0))
    return sections


_BREAKS = ("\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; ")


def _chunk_section(
    content: str, base_offset: int, max_chars: int, overlap: int
) -> list[tuple[str, int, int]]:
    pieces: list[tuple[str, int, int]] = []
    n = len(content)
    start = 0
    while start < n:
        if not content[start:].strip():
            break
        hard_end = min(start + max_chars, n)
        end = hard_end
        if end < n:
            window_start = start + int(max_chars * 0.55)
            best = -1
            for separator in _BREAKS:
                position = content.rfind(separator, window_start, end)
                if position != -1:
                    candidate = position + len(separator)
                    if candidate > best:
                        best = candidate
            if best > start:
                end = best

        raw = content[start:end]
        stripped = raw.strip()
        if stripped:
            leading = len(raw) - len(raw.lstrip())
            trailing = len(raw) - len(raw.rstrip())
            char_start = start + leading
            char_end = end - trailing
            pieces.append((content[char_start:char_end], base_offset + char_start, base_offset + char_end))
        if end >= n:
            break

        next_start = end - overlap if overlap > 0 else end
        if next_start <= start:
            next_start = end
        if next_start > start:
            # Move the overlap start to just after a nearby boundary so a new
            # chunk does not begin in the middle of a word or sentence.
            window_end = min(end, next_start + max(12, overlap))
            boundary_match = re.search(r"(?:\n|[。！？；!?;])", content[next_start:window_end])
            if boundary_match:
                boundary = next_start + boundary_match.end()
                if boundary < end:
                    next_start = boundary
        start = max(start + 1, next_start)
    return pieces


def chunk_document(
    text: str,
    doc_id: str,
    title: str,
    max_chars: int = 480,
    overlap: int = 72,
) -> list[Chunk]:
    """Return deterministic chunks with stable IDs and character offsets."""

    clean = clean_document(text)
    if max_chars < 80:
        raise ValueError("max_chars 不能小于 80")
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap 必须大于等于 0 且小于 max_chars")

    chunks: list[Chunk] = []
    ordinal = 0
    for section in split_sections(clean):
        heading = section.heading or title
        for text_piece, char_start, char_end in _chunk_section(
            section.content, section.start, max_chars, overlap
        ):
            chunk_id = stable_short_id(
                "chk_", doc_id, str(ordinal), heading, text_piece, length=12
            )
            chunks.append(
                Chunk(
                    id=chunk_id,
                    doc_id=doc_id,
                    ordinal=ordinal,
                    text=text_piece,
                    heading=heading,
                    char_start=char_start,
                    char_end=char_end,
                )
            )
            ordinal += 1
    return chunks
