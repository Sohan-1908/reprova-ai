"""Score the answers of the research agent, using the configured LLM.

    uv run --project backend python evals/rag/answers.py [--split dev|test] [--only ID ...] [--more]
    uv run --project backend python evals/rag/answers.py --rescore FILE [--save]

The agent uses two to six LLM calls per question. Groq's free limits are 8,000 tokens a minute, and
200,000 tokens and 100 requests a day per model, so all 40 questions can take more than a day.
Results are saved to storage/evals/answers.json after each question, for reading by hand. --more
keeps the answers in that file and asks only the questions that are not in it. --rescore scores such
a file again without the LLM, and --save puts the scores in evals/results.json.

correct      the answer has every expected fact (answerable questions)
cited        at least one quote comes from a labelled passage (answerable questions)
abstained    no answer, or says what is missing (questions the paper does not answer)
unconfirmed  statements removed because their quote was not in the passage
odd numbers  statements with a number that is not in the passages they cite
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import results as published
from common import PDFS, QUESTIONS, cache_model_outputs, paper_database


def plain(text: str) -> str:
    """Models like to type special hyphens and spaces, which say nothing about correctness."""
    return re.sub(r"\s", " ", re.sub("[\u2010-\u2015\u2212]", "-", text)).lower()


def has(text: str, expected: str) -> bool:
    """`expected` lists alternatives separated by |. Numbers must match as whole numbers."""

    def one(option: str) -> bool:
        pattern = re.escape(option.lower())
        if option[0].isdigit():
            pattern = rf"(?<![\d.]){pattern}(?!\d|\.\d)"
        return re.search(pattern, plain(text)) is not None

    return any(one(option) for option in expected.split("|"))


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


def is_correct(question: dict, statements: list[dict]) -> bool:
    answer = " ".join(s["text"] for s in statements)
    return all(has(answer, expected) for expected in question["must_include"])


def report(results: list[dict]) -> list[list[str]]:
    columns = []
    for split in ("dev", "test"):
        rows = [r for r in results if r["split"] == split]
        asked = [r for r in rows if r["expected"]]
        none = [r for r in rows if not r["expected"]]
        statements = sum(len(r["statements"]) for r in rows)
        scores = {
            "Correct": f"{sum(r['correct'] for r in asked)}/{len(asked)}",
            "Cites a labelled passage": f"{sum(r['cited'] for r in asked)}/{len(asked)}",
            "Gives no answer when the paper has none": (
                f"{sum(r['abstained'] for r in none)}/{len(none)}"
            ),
            "Statements removed because a quote was not found": (
                f"{sum(r['unconfirmed'] for r in rows)}, {statements} kept"
            ),
        }
        columns.append(scores)
        flagged = sum(r["abstained"] or r["flagged"] for r in none)
        odd = sum(len(r["odd_numbers"]) for r in rows)
        print(f"{split}: {scores}")
        print(f"  no answer or gap stated {flagged}/{len(none)}, odd numbers {odd}")
    return [[name, *(column[name] for column in columns)] for name in columns[0]]


def rescore(path: Path, save: bool) -> None:
    results = json.loads(path.read_text(encoding="utf-8"))
    questions = {q["id"]: q for q in QUESTIONS}
    for r in results:
        if r["expected"]:
            r["correct"] = is_correct(questions[r["id"]], r["statements"])
    rows = report(results)
    print("not correct:", [r["id"] for r in results if r["expected"] and not r["correct"]])
    if not save:
        return
    if {r["id"] for r in results} != set(questions):
        raise SystemExit("not saved: the file does not have every question")
    asked = [r for r in results if r["expected"]]
    measured_on = re.search(r"\d{4}-\d\d-\d\d", path.name)
    correct = sum(r["correct"] for r in asked)
    published.save(
        "answers", f"{correct} of {len(asked)}", rows, measured_on[0] if measured_on else ""
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"])
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--more", action="store_true")
    parser.add_argument("--rescore", type=Path)
    parser.add_argument("--save", action="store_true")
    arguments = parser.parse_args()
    if arguments.rescore:
        return rescore(arguments.rescore, arguments.save)
    if arguments.save:
        parser.error("--save needs --rescore")
    questions = [
        q
        for q in QUESTIONS
        if (not arguments.split or q["split"] == arguments.split)
        and (not arguments.only or q["id"] in arguments.only)
    ]
    cache_model_outputs()
    saved = PDFS / "answers.json"
    results = json.loads(saved.read_text(encoding="utf-8")) if arguments.more else []
    done = {r["id"] for r in results}
    with paper_database() as papers:
        from app.agents import research
        from app.core import llm
        from app.core.config import get_settings
        from app.db.models import Paper
        from app.db.session import get_sessionmaker
        from app.retrieval.quotes import contains

        with get_sessionmaker()() as db:
            titles = {name: db.get(Paper, paper_id).title for name, paper_id in papers.items()}
        print(f"model: {get_settings().llm_model}", flush=True)
        for q in questions:
            if q["id"] in done:
                continue
            started, before = time.perf_counter(), llm.spent.copy()
            try:
                found = research.ask(
                    papers[q["paper"]], titles[q["paper"]], q["question"], max_wait=150
                )
            except llm.LlmError as exc:
                print(f"{q['id']}: {exc}\nStopped. Continue later with --more.")
                break
            spent = llm.spent - before
            texts = {p.chunk_id: p.text for p in found.passages}
            odd = [
                s.text
                for s in found.statements
                if numbers(s.text) - numbers(" ".join(texts[c.chunk_id] for c in s.citations))
            ]
            result = {
                "id": q["id"],
                "split": q["split"],
                "question": q["question"],
                "expected": q["answer"],
                "statements": [s.model_dump(mode="json") for s in found.statements],
                "missing": found.missing,
                "steps": [step.model_dump() for step in found.steps],
                "requests": sum(n for name, n in spent.items() if name.endswith("requests")),
                "tokens": sum(n for name, n in spent.items() if name.endswith("tokens")),
                "unconfirmed": len(found.removed),
                "odd_numbers": odd,
                "seconds": round(time.perf_counter() - started, 1),
            }
            if q["answer"]:
                labelled = {
                    chunk_id
                    for chunk_id, text in texts.items()
                    if any(contains(text, e["quote"]) for e in q["evidence"])
                }
                cited = {c.chunk_id for s in found.statements for c in s.citations}
                result["found"] = bool(labelled)
                result["cited"] = bool(labelled & cited)
                result["correct"] = is_correct(q, result["statements"])
            else:
                result["abstained"] = not found.statements
                result["flagged"] = bool(found.missing)
            results.append(result)
            saved.write_text(json.dumps(results, indent=1), encoding="utf-8")
            keys = (
                "found",
                "cited",
                "correct",
                "abstained",
                "flagged",
                "requests",
                "tokens",
                "seconds",
            )
            print(q["id"], {k: result[k] for k in keys if k in result}, flush=True)

    report(results)


if __name__ == "__main__":
    main()
