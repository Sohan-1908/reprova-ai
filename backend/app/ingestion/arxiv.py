"""Fetches papers from arXiv through its official API.

Only an identifier is taken from the user; every URL is built here, so a link cannot make the
server call another host.
"""

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import httpx

API_URL = "https://export.arxiv.org/api/query"
HOSTS = {"arxiv.org", "export.arxiv.org", "www.arxiv.org"}
PAUSE_SECONDS = 3  # requested by arXiv's API terms
SEARCH_TIMEOUT = 45  # a search often takes ten seconds
SEARCH_RESULTS = 40
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_ID = re.compile(r"(?P<id>\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?P<version>v\d+)?")
PREFIX = re.compile(
    r"arxiv:\s*|(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/", re.IGNORECASE
)


class ArxivError(Exception):
    """The paper could not be fetched. The message is shown to the user."""


@dataclass(frozen=True)
class ArxivPaper:
    versioned_id: str
    title: str
    authors: list[str]
    abstract: str
    year: int


def parse_arxiv_id(text: str) -> str | None:
    """Accepts an ID or an abs, pdf or html link."""
    text = re.split(r"[?#]", text.strip())[0].rstrip("/")
    if prefix := PREFIX.match(text):
        text = text[prefix.end() :]
    match = ARXIV_ID.fullmatch(text.removesuffix(".pdf"))
    return match.group() if match else None


def unversioned(text: str) -> str:
    """1607.01759 for the ID or link of any version of that paper; empty for anything else."""
    found = parse_arxiv_id(text)
    return re.sub(r"v\d+$", "", found) if found else ""


def abstract_url(arxiv_id: str) -> str:
    return f"https://arxiv.org/abs/{arxiv_id}"


def _ask(client: httpx.Client, **params: str | int) -> list[ArxivPaper]:
    try:
        response = client.get(API_URL, params=params)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ArxivError("arXiv could not be reached. Try again in a few minutes.") from exc
    return parse_feed(response.text)


def fetch_metadata(client: httpx.Client, arxiv_id: str) -> ArxivPaper:
    found = _ask(client, id_list=arxiv_id)
    if not found:
        raise ArxivError("arXiv has no paper with this ID.")
    return found[0]


def search(client: httpx.Client, words: list[str]) -> list[ArxivPaper]:
    """Papers that have all these words, in arXiv's order. Words are letters and digits only."""
    query = " AND ".join(f"all:{word}" for word in words if word.isalnum())
    return _ask(client, search_query=query, max_results=SEARCH_RESULTS) if query else []


def look_up(client: httpx.Client, arxiv_ids: list[str]) -> list[ArxivPaper]:
    return _ask(client, id_list=",".join(arxiv_ids), max_results=len(arxiv_ids))


def parse_feed(xml: str) -> list[ArxivPaper]:
    try:
        entries = ET.fromstring(xml).findall(f"{ATOM}entry")
    except ET.ParseError as exc:
        raise ArxivError("arXiv sent an unreadable answer.") from exc
    return [paper for entry in entries if (paper := _parse_entry(entry))]


def _parse_entry(entry: ET.Element) -> ArxivPaper | None:
    def text(name: str) -> str:
        words = " ".join((entry.findtext(f"{ATOM}{name}") or "").split())
        return re.sub(r"(?<=\w)~(?=\w)", " ", words)  # LaTeX's fixed space, but not "/~user"

    # Unknown IDs come back as no entry, or as an entry that has no paper link.
    match = re.search(r"arxiv\.org/abs/(.+)$", text("id"))
    if match is None or not ARXIV_ID.fullmatch(match[1]) or not text("published"):
        return None
    authors = [
        " ".join(name.text.split())
        for name in entry.iterfind(f"{ATOM}author/{ATOM}name")
        if name.text
    ]
    return ArxivPaper(match[1], text("title"), authors, text("summary"), int(text("published")[:4]))


def download_pdf(client: httpx.Client, versioned_id: str, target: Path, max_bytes: int) -> None:
    url = httpx.URL(f"https://arxiv.org/pdf/{versioned_id}")
    try:
        for _ in range(4):
            if url.scheme != "https" or url.host not in HOSTS:
                raise ArxivError("arXiv redirected to an unexpected address.")
            with client.stream("GET", url) as response:
                if response.is_redirect:
                    url = url.join(response.headers["location"])
                    continue
                response.raise_for_status()
                size = 0
                with open(target, "wb") as file:
                    for block in response.iter_bytes():
                        size += len(block)
                        if size > max_bytes:
                            raise ArxivError("This PDF is too large.")
                        file.write(block)
                return
    except httpx.HTTPError as exc:
        raise ArxivError("The PDF could not be downloaded from arXiv. Try again later.") from exc
    raise ArxivError("arXiv redirected too many times.")


def fetch(arxiv_id: str, target: Path, max_bytes: int) -> ArxivPaper:
    with httpx.Client(timeout=30) as client:
        paper = fetch_metadata(client, arxiv_id)
        time.sleep(PAUSE_SECONDS)
        download_pdf(client, paper.versioned_id, target, max_bytes)
    return paper
