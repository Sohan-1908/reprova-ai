"""Builds small PDFs with a known layout, so no copyrighted paper is needed in the repository."""

from functools import cache

import pymupdf

LOREM = (
    "The method trains a linear classifier on averaged word vectors and compares "
    "it with stronger baselines on held-out data."
)


@cache
def make_paper(title: str = "A Small Paper About Classifiers", rate: str = "0.25") -> bytes:
    """Two pages: two columns, headings, a captioned table, a running header and page numbers."""
    document = pymupdf.open()
    for _ in range(3):
        document.new_page(width=600, height=800)
    first, second, third = pages = list(document)  # adding a page detaches earlier page objects

    def text(page, x, y, content, size=10.0, font="tiro"):
        page.insert_text((x, y), content, fontsize=size, fontname=font)

    def paragraph(page, x, y, content, width=230):
        rect = pymupdf.Rect(x, y, x + width, y + 200)
        assert page.insert_textbox(rect, content, fontsize=10, fontname="tiro") > 0

    for number, page in enumerate(pages, start=1):
        text(page, 200, 30, "Published at a test venue", 8)
        text(page, 297, 780, str(number), 10)
    first.insert_text((25, 500), "arXiv:0000.00000v1 stamp", fontsize=18, rotate=90)

    text(first, 150, 90, title, 16, "tibo")
    text(first, 270, 130, "Abstract", 12, "tibo")
    paragraph(first, 60, 145, "We study a tiny model. " + LOREM, 480)
    text(first, 60, 240, "1", 12, "tibo")
    text(first, 80, 240, "Introduction", 12, "tibo")
    paragraph(first, 60, 250, "Alpha section starts here. " + LOREM * 2)
    text(first, 320, 240, "2 Experiments", 12, "tibo")
    paragraph(first, 320, 250, "Bravo section starts here. " + LOREM)
    text(first, 320, 400, "2.1 Setup", 10, "tibo")
    paragraph(first, 320, 410, f"We used a learning rate of {rate} for five epochs. " + LOREM)

    table = [("Model", "AG", "DBP"), ("ours", "91.5", "98.1"), ("bow", "88.8", "96.6")]
    for row, cells in enumerate(table):
        for column, cell in enumerate(cells):
            text(second, 60 + column * 80, 100 + row * 14, cell, 9)
    text(second, 60, 150, "Table 1: Test accuracy in percent.", 9)
    text(second, 60, 200, "3 Conclusion", 12, "tibo")
    paragraph(second, 60, 210, "Charlie section starts here. " + LOREM)
    text(second, 60, 400, "References", 12, "tibo")
    paragraph(second, 60, 410, "A. Author. 2016. An earlier paper about classifiers. Journal.")

    text(third, 60, 200, "A Extra Details", 12, "tibo")
    paragraph(third, 60, 210, "Delta section starts here. " + LOREM)
    return document.tobytes()


def make_scan() -> bytes:
    """Pages with no text, like a scanned paper."""
    document = pymupdf.open()
    document.new_page().draw_rect(pymupdf.Rect(50, 50, 300, 300))
    return document.tobytes()


def make_locked() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((50, 50), "secret")
    return document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")


def make_landscape() -> bytes:
    """A page stored sideways with a rotation flag, so that viewers show it upright."""
    document = pymupdf.open()
    page = document.new_page(width=600, height=800)
    rect = pymupdf.Rect(100, 60, 200, 700)
    left = page.insert_textbox(
        rect, "Sideways page. " + LOREM * 3, fontsize=10, fontname="tiro", rotate=90
    )
    assert left > 0
    page.set_rotation(90)
    return document.tobytes()
