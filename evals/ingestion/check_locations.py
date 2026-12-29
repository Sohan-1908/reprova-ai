"""Check on real papers that every chunk points at the place its text came from.

    uv run --project backend python evals/ingestion/check_locations.py FILE.pdf [...]

The parser uses PyMuPDF. This re-reads each chunk's regions with PDFium, a separate engine, and
measures how many of the chunk's words are there. It also reports how much of the document's text
ended up in a chunk, and compares headings with the PDF's own bookmarks when it has any.
"""

import re
import sys
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.ingestion.pdf import parse_pdf  # noqa: E402

THRESHOLD = 0.9


def characters(text: str) -> Counter[str]:
    """Letters and digits only: engines differ on spaces, hyphens, ligatures and symbols."""
    for ligature, plain in {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}.items():
        text = text.replace(ligature, plain)
    return Counter(re.findall(r"[a-z0-9]", text.lower()))


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text.lower()))


def region_text(document: pdfium.PdfDocument, region) -> str:
    page = document[region.page - 1]
    width, height = page.get_size()
    margin = 1.5
    return page.get_textpage().get_text_bounded(
        left=region.x0 * width - margin,
        right=region.x1 * width + margin,
        top=height - region.y0 * height + margin,
        bottom=height - region.y1 * height - margin,
    )


def check(path: Path) -> bool:
    paper = parse_pdf(path)
    document = pdfium.PdfDocument(path)
    bad = []
    for index, chunk in enumerate(paper.chunks):
        found_text = " ".join(region_text(document, region) for region in chunk.regions)
        expected, found = characters(chunk.text), characters(found_text)
        recall = (expected & found).total() / max(expected.total(), 1)
        wanted = words(chunk.text)
        missing = {w for w in wanted if w not in re.sub(r"[^a-z]", "", found_text.lower())}
        # Engines spell math differently, so whole words only count when there are enough.
        if recall < THRESHOLD or (len(wanted) >= 5 and len(missing) > 0.1 * len(wanted)):
            bad.append((index, chunk.regions[0].page, round(recall, 2), chunk.text[:70]))

    everything: Counter[str] = Counter()
    for page in document:
        everything += characters(page.get_textpage().get_text_range())
    chunked = characters(" ".join(c.text for c in paper.chunks))
    chunked += characters(" ".join(s.heading for s in paper.sections))
    coverage = (chunked & everything).total() / everything.total()

    print(f"{path.name}: {paper.title}")
    print(f"  chunks at the right place: {len(paper.chunks) - len(bad)}/{len(paper.chunks)}")
    print(f"  text kept: {coverage:.1%}   sections: {len(paper.sections)}   {paper.warnings}")
    for item in bad:
        print("  WRONG", ascii(item))

    def bare(heading: str) -> str:
        return re.sub(r"^(\d+(\.\d+)*|[A-Z](\.\d+)*)\.?\s+|\W", "", heading).lower()

    bookmarks = [bare(b.get_title()) for b in document.get_toc()]
    if bookmarks:
        ours = [bare(s.heading) for s in paper.sections]
        missed = [b for b in bookmarks if b not in ours]
        print(f"  bookmarks missed as headings: {len(missed)}/{len(bookmarks)} {missed[:6]}")
    return not bad


if __name__ == "__main__":
    results = [check(Path(name)) for name in sys.argv[1:]]
    raise SystemExit(0 if results and all(results) else 1)
