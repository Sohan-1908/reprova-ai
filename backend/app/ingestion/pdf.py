"""Turns a PDF into sections and located chunks.

Runs in its own process (python -m app.ingestion.pdf FILE) because the file is untrusted: a crash
or endless loop in the PDF library must not take the worker down.

Layout rules were written against LaTeX papers. Coordinates are fractions of the page, with the
origin at the top left, so any viewer can use them at any zoom.
"""

import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from pydantic import BaseModel

from app.db.models import ChunkType

MAX_PAGES = 300
CHUNK_CHARS = 1600  # about 400 tokens: the embedding model reads at most 512
MIN_CHARS_PER_PAGE = 200

NUMBERED = re.compile(r"(?P<number>(?:\d{1,2}|[A-Z])(?:\.\d{1,2}){0,3})\.?\s+(?P<title>[^\W\d_].*)")
NAMED = re.compile(
    r"(abstract|introduction|related work|background|conclusions?|discussion|references"
    r"|bibliography|acknowledge?ments?|appendix|appendices|supplementary materials?)",
    re.IGNORECASE,
)
CAPTION = re.compile(r"(?P<kind>Figure|Fig\.|Table|Algorithm)\s+[A-Z]?\d+\s*[:.]", re.IGNORECASE)


class UnreadablePdf(Exception):
    """The file cannot be processed. The message is shown to the user."""


class Region(BaseModel):
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    start: int = 0  # where this region's text begins in the chunk


class ParsedSection(BaseModel):
    heading: str
    parent: int | None
    page_start: int
    page_end: int


class ParsedChunk(BaseModel):
    section: int | None
    content_type: ChunkType
    text: str
    regions: list[Region]


class ParsedPaper(BaseModel):
    title: str | None
    abstract: str | None
    page_count: int
    warnings: list[str]
    sections: list[ParsedSection]
    chunks: list[ParsedChunk]


@dataclass
class Row:
    """One visual line of text."""

    cells: list[str]  # parts separated by any clear gap
    wide_gap: bool  # at least one gap is too wide for justified prose
    rect: pymupdf.Rect
    size: float  # of most characters
    min_size: float
    max_size: float
    bold: bool  # every visible character

    @property
    def text(self) -> str:
        return " ".join(self.cells)


@dataclass
class Block:
    page: int
    rows: list[Row]
    kind: ChunkType = ChunkType.PARAGRAPH
    page_size: tuple[float, float] = (1, 1)

    @property
    def rect(self) -> pymupdf.Rect:
        rect = pymupdf.Rect(self.rows[0].rect)
        for row in self.rows:
            rect |= row.rect
        return rect

    @property
    def text(self) -> str:
        if self.kind is ChunkType.TABLE:
            return "\n".join(" | ".join(row.cells) for row in self.rows)
        return join_lines([row.text for row in self.rows])

    @property
    def size(self) -> float:
        sizes: Counter[float] = Counter()
        for row in self.rows:
            sizes[row.size] += len(row.text)
        return sizes.most_common(1)[0][0]

    def region(self) -> Region:
        width, height = self.page_size
        rect = self.rect

        def clamp(value: float) -> float:
            return round(min(max(value, 0), 1), 5)

        return Region(
            page=self.page,
            x0=clamp(rect.x0 / width),
            y0=clamp(rect.y0 / height),
            x1=clamp(rect.x1 / width),
            y1=clamp(rect.y1 / height),
        )


@dataclass
class Section:
    heading: str
    level: int
    parent: int | None
    page: int
    blocks: list[Block] = field(default_factory=list)


def clean(text: str) -> str:
    """Drop characters Postgres or JSON cannot store, and collapse whitespace."""
    text = "".join(c for c in text if c >= " " and not 0xD800 <= ord(c) <= 0xDFFF)
    return re.sub(r"\s+", " ", text).strip()


def join_lines(lines: list[str]) -> str:
    text = ""
    for line in lines:
        if re.search(r"\w-$", text):  # drop a line-break hyphen, but keep one in "Batch-Normalized"
            text = (text[:-1] if line[:1].islower() else text) + line
        else:
            text = f"{text} {line}" if text else line
    return text


def join_paragraphs(paragraphs: list[str]) -> str:
    """Rejoin a sentence that a column, page or equation break split in two."""
    text = paragraphs[0]
    for paragraph in paragraphs[1:]:
        if paragraph[:1].islower() and not text.endswith((".", "?", "!", ":")):
            text = join_lines([text, paragraph])
        else:
            text += "\n\n" + paragraph
    return text


def join_spans(spans: list[dict]) -> str:
    """Mark a power after a number, so that 60 × 10 to the 4 does not become 60 × 104."""
    text, size = "", 0.0
    for span in spans:
        raised = span["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT and span["size"] < 0.85 * size
        if raised and text[-1:].isdigit() and re.match(r"[-\u2212]?\d|[-\u2212]$", span["text"]):
            text += "^"
        text += span["text"]
        size = span["size"]
    return text


def read_rows(block: dict) -> list[Row]:
    """Merge fragments on the same baseline. Justified text can arrive one word at a time."""
    grouped: list[list[dict]] = []
    for line in block["lines"]:
        if abs(line["dir"][0] - 1) > 0.01:  # rotated text, such as the arXiv side stamp
            continue
        if not any(span["text"].strip() for span in line["spans"]):
            continue
        y0, y1 = line["bbox"][1], line["bbox"][3]
        if grouped:
            last = grouped[-1][-1]["bbox"]
            overlap = min(y1, last[3]) - max(y0, last[1])
            if overlap > 0.5 * min(y1 - y0, last[3] - last[1]) and line["bbox"][0] >= last[0]:
                grouped[-1].append(line)
                continue
        grouped.append([line])

    rows = []
    for lines in grouped:
        spans = [span for line in lines for span in line["spans"] if span["text"].strip()]
        sizes: Counter[float] = Counter()
        for span in spans:
            sizes[round(span["size"], 1)] += len(span["text"].strip())
        size = sizes.most_common(1)[0][0]
        cells, wide_gap = [""], False
        rect = pymupdf.Rect(lines[0]["bbox"])
        for index, line in enumerate(lines):
            gap = line["bbox"][0] - lines[index - 1]["bbox"][2] if index else 0
            if gap > 0.4 * size:
                cells.append("")
                wide_gap = wide_gap or gap > 1.2 * size
            cells[-1] += " " + join_spans(line["spans"])
            rect |= pymupdf.Rect(line["bbox"])
        cells = [text for cell in cells if (text := clean(cell))]
        if cells:
            bold = all(is_bold(span) for span in spans)
            rows.append(Row(cells, wide_gap, rect, size, min(sizes), max(sizes), bold))
    return rows


def is_bold(span: dict) -> bool:
    return bool(span["flags"] & pymupdf.TEXT_FONT_BOLD) or bool(
        re.search(r"bold|medi|cmbx", span["font"], re.IGNORECASE)
    )


def read_blocks(document: pymupdf.Document) -> list[Block]:
    flags = pymupdf.TEXTFLAGS_DICT
    flags &= ~(pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_PRESERVE_IMAGES)
    blocks = []
    for page in document:
        page.remove_rotation()
        size = (page.rect.width, page.rect.height)
        for raw in page.get_text("dict", flags=flags)["blocks"]:
            if raw["type"] == 0 and (rows := read_rows(raw)):
                blocks.append(Block(page.number + 1, rows, page_size=size))
    return blocks


def body_size(blocks: list[Block]) -> float:
    sizes: Counter[float] = Counter()
    for block in blocks:
        for row in block.rows:
            sizes[row.size] += len(row.text)
    return sizes.most_common(1)[0][0]


def drop_furniture(blocks: list[Block], body: float) -> list[Block]:
    """Remove page numbers, running headers and footers, and tiny labels inside figures."""

    def margin_key(block: Block) -> tuple[bool, str] | None:
        height = block.page_size[1]
        if block.rect.y1 < 0.08 * height or block.rect.y0 > 0.92 * height:
            return block.rect.y0 > height / 2, re.sub(r"\d+", "#", block.text)
        return None

    pages: dict[tuple[bool, str], set[int]] = {}
    for block in blocks:
        if key := margin_key(block):
            pages.setdefault(key, set()).add(block.page)

    kept = []
    for block in blocks:
        key = margin_key(block)
        if key and (key[1] == "#" or len(pages[key]) >= 3):
            continue
        if block.size < 0.6 * body:
            continue
        kept.append(block)
    return kept


def find_title(blocks: list[Block]) -> str | None:
    rows = [row for block in blocks if block.page == 1 for row in block.rows]
    if not rows:
        return None
    size = max(row.size for row in rows)
    title = join_lines([row.text for row in rows if row.size == size])
    return title if 5 <= len(title) <= 300 else None


def is_uppercase(text: str) -> bool:
    """Allows the odd lowercase variable, as in "THE OPTIMAL RANK r"."""
    letters = [c for c in text if c.isalpha()]
    return sum(c.isupper() for c in letters) >= max(1, 0.9 * len(letters))


def split_heading(
    block: Block, body: float, last_number: int | None = None
) -> tuple[str, int, int] | None:
    """If the block starts with a heading, return its text, level and row count."""
    count = 0
    for row in block.rows[:3]:
        # Small capitals mix sizes, so only their first letters are larger than the body text.
        large = row.size >= body + 0.8 or (is_uppercase(row.text) and row.max_size >= body + 0.8)
        # Some styles set subsections in small capitals no larger than the body text.
        small_caps = is_uppercase(row.text) and row.max_size > row.min_size + 0.8
        subsection = small_caps and re.match(r"(\d{1,2}|[A-Z])\.\d", row.text)
        if not (row.bold or large or subsection) or row.max_size < body - 0.2:
            break
        count += 1
    if count == 0:
        return None
    text = join_lines([row.text for row in block.rows[:count]])
    if len(text) > 150:
        return None

    if match := NUMBERED.fullmatch(text):
        first, *rest = match["number"].split(".")
        if not match["title"][0].isupper():
            return None
        # Section numbers go up. Anything else is a table cell or a list item.
        if (
            last_number is not None
            and first.isdigit()
            and not max(last_number, 1) <= int(first) <= last_number + 2
        ):
            return None
        return text, len(rest) + 1, count
    if NAMED.fullmatch(text.rstrip(".:")):
        return text, 1, count
    if block.page > 1 and block.rows[0].bold and block.rows[0].size >= body + 1.5:
        return text, 1, count
    return None


def mark_tables_and_captions(blocks: list[Block], body: float) -> list[Block]:
    result: list[Block] = []
    caption_size = None
    for block in blocks:
        previous = result[-1] if result else None
        gap = block.rect.y0 - previous.rect.y1 if previous else 0
        near = previous is not None and previous.page == block.page
        if CAPTION.match(block.text):
            block.kind = ChunkType.CAPTION
            caption_size = block.size
        elif (
            near
            and -3 <= gap < 4
            and previous.kind is ChunkType.CAPTION
            and block.size == caption_size
            and overlaps(previous, block)
        ):
            previous.rows += block.rows  # the PDF split one caption into several blocks
            continue
        else:
            multi_cell = sum(row.wide_gap for row in block.rows) >= max(1, len(block.rows) / 2)
            if (
                near
                and previous.kind is ChunkType.TABLE
                and (
                    multi_cell or (abs(block.size - body) > 0.3 and not split_heading(block, body))
                )
                and block.rect.y0 > previous.rect.y0 - block.size
                and gap < 12
                and overlaps(previous, block, 0.2)
            ):
                previous.rows += block.rows
                continue
            if multi_cell:
                block.kind = ChunkType.TABLE
        result.append(block)
    return result


def overlaps(a: Block, b: Block, share: float = 0.5) -> bool:
    """Whether two blocks share this much of the narrower one's width."""
    shared = min(a.rect.x1, b.rect.x1) - max(a.rect.x0, b.rect.x0)
    return shared > share * min(a.rect.width, b.rect.width)


def build_sections(blocks: list[Block], body: float) -> tuple[list[Block], list[Section]]:
    """Returns the blocks before the first heading, and the sections."""
    front: list[Block] = []
    sections: list[Section] = []
    last_number = 0
    for block in blocks:
        found = split_heading(block, body, last_number)
        # A title such as "A Neural Model" looks like the heading of appendix A.
        if found and not sections and re.match(r"[A-Z]\s", found[0]):
            found = None
        if found:
            heading, level, count = found
            if (match := NUMBERED.fullmatch(heading)) and match["number"].split(".")[0].isdigit():
                last_number = int(match["number"].split(".")[0])
            parent = next(
                (i for i in range(len(sections) - 1, -1, -1) if sections[i].level < level), None
            )
            sections.append(Section(heading, level, parent, block.page))
            block.rows = block.rows[count:]
            if not block.rows:
                continue
        (sections[-1].blocks if sections else front).append(block)
    return front, sections


def make_chunks(blocks: list[Block], section: int | None, heading: str) -> list[ParsedChunk]:
    name = heading.lower().rstrip(".:")
    if name == "abstract":
        prose = ChunkType.ABSTRACT
    elif re.search(r"references|bibliography", name):
        prose = ChunkType.REFERENCE
    else:
        prose = ChunkType.PARAGRAPH

    chunks: list[ParsedChunk] = []
    pending: list[Block] = []

    def flush() -> None:
        if pending:
            texts = [block.text for block in pending]
            text = join_paragraphs(texts)
            regions = []
            for index, block in enumerate(pending):
                start = len(join_paragraphs(texts[: index + 1])) - len(block.text)
                regions.append(block.region().model_copy(update={"start": start}))
            chunks.append(
                ParsedChunk(section=section, content_type=prose, text=text, regions=regions)
            )
            pending.clear()

    # Tables and captions float, so they are kept out of the prose.
    groups = group_floats([block for block in blocks if block.kind is not ChunkType.PARAGRAPH])
    floating = {id(block) for group in groups for block in group}
    for block in blocks:
        if id(block) in floating:
            continue
        block.kind = ChunkType.PARAGRAPH
        for part in split_long(block):
            if pending and sum(len(b.text) for b in pending) + len(part.text) > CHUNK_CHARS:
                flush()
            pending.append(part)
    flush()

    for group in groups:
        kind = ChunkType.TABLE if any(b.kind is ChunkType.TABLE for b in group) else group[0].kind
        text, regions = "", []
        for block in group:
            text += "\n" if text else ""
            regions.append(block.region().model_copy(update={"start": len(text)}))
            text += block.text
        chunks.append(ParsedChunk(section=section, content_type=kind, text=text, regions=regions))
    return chunks


def group_floats(blocks: list[Block]) -> list[list[Block]]:
    """Pair each table with its caption. Small uncaptioned "tables" are left out: they are
    usually equations or figure labels, and belong with the surrounding text."""
    groups: list[list[Block]] = []
    used: set[int] = set()
    for index, caption in enumerate(blocks):
        if caption.kind is not ChunkType.CAPTION:
            continue
        group = [caption]
        for other in (index - 1, index + 1):
            if not caption.text.lower().startswith("table"):
                break
            if not 0 <= other < len(blocks) or other in used:
                continue
            table = blocks[other]
            gap = max(table.rect.y0 - caption.rect.y1, caption.rect.y0 - table.rect.y1)
            if (
                table.kind is ChunkType.TABLE
                and table.page == caption.page
                and gap < 30
                and overlaps(table, caption)
            ):
                group.append(table)
                used.add(other)
                break
        groups.append(group)
    groups += [
        [block]
        for index, block in enumerate(blocks)
        if block.kind is ChunkType.TABLE and index not in used and len(block.rows) >= 3
    ]
    return groups


def split_long(block: Block) -> list[Block]:
    """Split an oversized paragraph between lines, preferably where a sentence ends."""
    parts: list[Block] = []
    rows: list[Row] = []
    length = 0
    for row in block.rows:
        rows.append(row)
        length += len(row.text) + 1
        sentence_end = row.text.endswith((".", "?", "!"))
        if (length > 0.7 * CHUNK_CHARS and sentence_end) or length > 0.95 * CHUNK_CHARS:
            parts.append(Block(block.page, rows, block.kind, block.page_size))
            rows, length = [], 0
    if rows:
        parts.append(Block(block.page, rows, block.kind, block.page_size))
    return parts


def parse_pdf(path: Path) -> ParsedPaper:
    try:
        document = pymupdf.open(path, filetype="pdf")
    except (pymupdf.FileDataError, pymupdf.EmptyFileError) as exc:
        raise UnreadablePdf("This file is not a readable PDF.") from exc
    with document:
        if document.needs_pass:
            raise UnreadablePdf("This PDF is password protected.")
        if len(document) > MAX_PAGES:
            raise UnreadablePdf(f"This PDF has more than {MAX_PAGES} pages.")
        page_count = len(document)
        blocks = read_blocks(document)

    characters = sum(len(block.text) for block in blocks)
    if not blocks or characters < MIN_CHARS_PER_PAGE * min(page_count, 3):
        raise UnreadablePdf("This PDF has almost no text. It may be scanned; OCR is not supported.")

    body = body_size(blocks)
    title = find_title(blocks)
    blocks = mark_tables_and_captions(drop_furniture(blocks, body), body)
    front, sections = build_sections(blocks, body)

    chunks = make_chunks(front, None, "")
    parsed_sections = []
    for index, section in enumerate(sections):
        chunks += make_chunks(section.blocks, index, section.heading)
        parsed_sections.append(
            ParsedSection(
                heading=section.heading,
                parent=section.parent,
                page_start=section.page,
                page_end=max([section.page, *(block.page for block in section.blocks)]),
            )
        )

    abstract = "\n\n".join(c.text for c in chunks if c.content_type is ChunkType.ABSTRACT) or None
    warnings = []
    if not sections:
        warnings.append("No section headings were found.")
    if abstract is None:
        warnings.append("No abstract was found.")
    if title is None:
        warnings.append("No title was found.")
    return ParsedPaper(
        title=title,
        abstract=abstract,
        page_count=page_count,
        warnings=warnings,
        sections=parsed_sections,
        chunks=chunks,
    )


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(parse_pdf(Path(sys.argv[1])).model_dump_json())
    except UnreadablePdf as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(3) from None


if __name__ == "__main__":
    main()
