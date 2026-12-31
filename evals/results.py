"""Writes measured scores to evals/results.json, which the app shows on its Evaluation page."""

import json
import sys
from datetime import date
from pathlib import Path

RESULTS = Path(__file__).parent / "results.json"
# Models write characters that Windows cannot print when the output goes to a file.
sys.stdout.reconfigure(encoding="utf-8")


def save(section_id: str, headline: str, rows: list[list[str]], measured_on: str = "") -> None:
    """Replace the scores of one section. Its texts are written by hand and stay as they are."""
    results = json.loads(RESULTS.read_text(encoding="utf-8"))
    (section,) = (s for s in results["sections"] if s["id"] == section_id)
    section["date"] = measured_on or date.today().isoformat()
    section["headline"] = headline
    section["rows"] = rows
    text = json.dumps(results, indent=2, ensure_ascii=False)
    RESULTS.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"saved to {RESULTS}")
