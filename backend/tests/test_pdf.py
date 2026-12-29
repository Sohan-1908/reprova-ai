import re

import pypdfium2 as pdfium
import pytest

from app.db.models import ChunkType
from app.ingestion import pdf
from app.ingestion.pdf import UnreadablePdf, parse_pdf
from tests.pdfs import make_landscape, make_locked, make_paper, make_scan


def parse(tmp_path, content):
    path = tmp_path / "paper.pdf"
    path.write_bytes(content)
    return parse_pdf(path)


@pytest.fixture
def paper(tmp_path):
    return parse(tmp_path, make_paper())


def chunk_with(paper, text):
    [chunk] = [c for c in paper.chunks if text in c.text]
    return chunk


def test_structure(paper):
    assert paper.title == "A Small Paper About Classifiers"
    assert paper.abstract.startswith("We study a tiny model.")
    assert paper.page_count == 3
    assert paper.warnings == []
    assert [(s.heading, s.page_start) for s in paper.sections] == [
        ("Abstract", 1),
        ("1 Introduction", 1),
        ("2 Experiments", 1),
        ("2.1 Setup", 1),
        ("3 Conclusion", 2),
        ("References", 2),
        ("A Extra Details", 3),
    ]
    assert [s.parent for s in paper.sections] == [None, None, None, 2, None, None, None]


def test_text_is_filed_under_its_section(paper):
    for text, heading in {
        "Alpha": "1 Introduction",
        "Bravo": "2 Experiments",
        "learning rate of 0.25": "2.1 Setup",
        "Charlie": "3 Conclusion",
        "Delta": "A Extra Details",
    }.items():
        assert paper.sections[chunk_with(paper, text).section].heading == heading
    assert chunk_with(paper, "earlier paper").content_type is ChunkType.REFERENCE


def test_table_keeps_its_cells_and_caption(paper):
    table = chunk_with(paper, "Table 1")
    assert table.content_type is ChunkType.TABLE
    assert "Model | AG | DBP\nours | 91.5 | 98.1\nbow | 88.8 | 96.6" in table.text


def test_headers_page_numbers_and_side_stamps_are_dropped(paper):
    text = "\n".join(c.text for c in paper.chunks)
    assert "Published at" not in text
    assert "stamp" not in text
    assert not re.search(r"^\d$", text, re.M)


def letters(text):
    return re.sub(r"\W", "", text)


def test_regions_hold_the_chunk_text_according_to_another_engine(tmp_path):
    content = make_paper()
    chunk = chunk_with(parse(tmp_path, content), "learning rate of 0.25")
    [region] = chunk.regions
    page = pdfium.PdfDocument(content)[region.page - 1]
    width, height = page.get_size()
    found = page.get_textpage().get_text_bounded(
        region.x0 * width - 1,
        height - region.y1 * height - 1,
        region.x1 * width + 1,
        height - region.y0 * height + 1,
    )
    assert letters(found) == letters(chunk.text)


def test_regions_on_a_rotated_page_match_what_the_viewer_shows(tmp_path):
    content = make_landscape()
    chunk = chunk_with(parse(tmp_path, content), "Sideways page")
    [region] = chunk.regions
    page = pdfium.PdfDocument(content)[0]
    assert page.get_rotation() == 90
    shown_width, shown_height = page.get_size()
    assert (shown_width, shown_height) == (800, 600)
    # PDFium searches the page as stored: 90 degrees clockwise maps stored (x, y) to shown (y, x),
    # measuring stored y from the bottom and shown y from the top.
    found = page.get_textpage().get_text_bounded(
        region.y0 * shown_height - 1,
        region.x0 * shown_width - 1,
        region.y1 * shown_height + 1,
        region.x1 * shown_width + 1,
    )
    assert letters(found) == letters(chunk.text)
    assert (region.x1 - region.x0) * shown_width > (region.y1 - region.y0) * shown_height


def test_long_sections_are_split_without_losing_text(tmp_path, monkeypatch):
    whole = chunk_with(parse(tmp_path, make_paper()), "Alpha").text
    monkeypatch.setattr(pdf, "CHUNK_CHARS", 120)
    paper = parse(tmp_path, make_paper())
    parts = [c for c in paper.chunks if c.section == 1]
    assert len(parts) > 1
    assert all(len(c.text) <= 180 for c in parts)
    assert re.sub(r"\W", "", "".join(c.text for c in parts)) == re.sub(r"\W", "", whole)


def test_broken_words_are_rejoined():
    assert pdf.join_lines(["classi-", "fier for Batch-", "Normalized nets"]) == (
        "classifier for Batch-Normalized nets"
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (make_scan(), "scanned"),
        (make_locked(), "password"),
        (b"%PDF-1.7 nonsense", "not a readable PDF|almost no text"),
    ],
)
def test_unusable_files_are_explained(tmp_path, content, message):
    with pytest.raises(UnreadablePdf, match=message):
        parse(tmp_path, content)


def test_page_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "MAX_PAGES", 2)
    with pytest.raises(UnreadablePdf, match="more than 2 pages"):
        parse(tmp_path, make_paper())
