"""Reads numbers from text, to check that a quote really states a value."""

import math
import re
import unicodedata

from app.retrieval.quotes import fold

WORDS = {
    word: number
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
} | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "eighty": 80, "ninety": 90}
SCALES = {"k": 1e3, "m": 1e6, "b": 1e9, "%": 0.01}
NUMBER = re.compile(
    r"(?P<base>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    r"(?:\s*[x*\u00d7\u00b7]\s*10\s*\^?\s*(?P<power>-?\d+)"
    r"|e(?P<exponent>[+-]?\d+)"
    r"|\s*\^\s*(?P<raised>-?\d+)"
    r"|\s*(?P<scale>%|[kmb]\b))?"
)


def plain(text: str) -> str:
    """Numbers as they are typed on a keyboard: 5e-5, 10^-4 and 15000, whatever signs were used."""
    text = re.sub("(?<=[0-9])(?=[\u2070\u00b9\u00b2\u00b3\u2074-\u207b])", "^", text)
    # Special spaces between groups of three digits. A usual space also separates two numbers.
    text = re.sub("(?<=[0-9])[\u00a0\u2009\u202f](?=[0-9]{3}(?![0-9]))", "", text)
    text = unicodedata.normalize("NFKC", text).lower()
    return re.sub("[\u2010-\u2015\u2212]", "-", text)


def numbers_in(text: str) -> list[float]:
    """Every number written in digits. "10M" is read both as 10 and as 10,000,000."""
    found = []
    for match in NUMBER.finditer(plain(text)):
        base = float(match["base"].replace(",", ""))
        power = match["power"] or match["exponent"]
        try:
            if power:
                found.append(base * 10.0 ** int(power))
            elif match["raised"]:
                found.append(base ** int(match["raised"]))
            else:
                found.append(base)
                if match["scale"]:
                    found.append(base * SCALES[match["scale"]])
        except (OverflowError, ZeroDivisionError):
            continue
    return found


def states(quote: str, value: float) -> bool:
    """Whether the quote contains the number, in digits or as a word such as "five"."""
    words = [WORDS[word] for word in re.findall(r"[a-z]+", quote.lower()) if word in WORDS]
    # Signs are ignored, because a dash before a number is often a hyphen.
    return any(math.isclose(abs(value), n, rel_tol=1e-9) for n in numbers_in(quote) + words)


def not_stated(text: str, source: str) -> list[str]:
    """Numbers in the text that the source does not have. Digits in a name such as word2vec
    are not counted."""
    missing = []
    text = plain(text)
    for match in NUMBER.finditer(text):
        if match.start() and text[match.start() - 1].isalpha():
            continue
        written = match[0].strip()
        if not any(states(source, reading) for reading in numbers_in(written)):
            missing.append(written)
    return missing


def column_of(table: str, quote: str, value: float) -> str | None:
    """The header above a value in a quoted table row, or None when it is not certain.

    Rows with fewer cells than the widest one are not trusted: it is unclear which cell is missing.
    """
    lines = [[cell.strip() for cell in line.split(" | ")] for line in table.split("\n")]
    width = max(map(len, lines))
    for number, cells in enumerate(lines):
        if len(cells) < max(width, 2) or fold("".join(cells)) not in fold(quote):
            continue
        columns = [i for i, cell in enumerate(cells) if i and states(cell, value)]
        if len(columns) != 1:
            continue
        for header in reversed(lines[:number]):
            if len(header) == width and all(re.match(r"[^\W\d]", c) for c in header[1:]):
                return header[columns[0]]
        return None
    return None
