"""Score the answers the app gives, using the configured LLM.

    uv run --project backend python evals/rag/answers.py [--split dev|test] [--only ID ...]

Uses one LLM call per question (two if a quote had to be corrected). Groq's free limit is 8,000
tokens a minute and 200,000 a day per model, so all 40 questions take about 25 minutes. Results are
saved to storage/evals/answers.json after each question, for reading by hand.

correct      the answer has every expected fact (answerable questions)
cited        at least one quote comes from a labelled passage (answerable questions)
abstained    no answer, or says what is missing (questions the paper does not answer)
unconfirmed  statements removed because their quote was not in the passage
odd numbers  statements with a number that is not in the passages they cite
"""

import argparse
import json
import re
import time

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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"])
    parser.add_argument("--only", nargs="*")
    arguments = parser.parse_args()
    questions = [
        q
        for q in QUESTIONS
        if (not arguments.split or q["split"] == arguments.split)
        and (not arguments.only or q["id"] in arguments.only)
    ]
    cache_model_outputs()
    results = []
    with paper_database() as papers:
        from app.chat import graph
        from app.chat.quotes import contains
        from app.core.config import get_settings
        from app.db.models import Paper
        from app.db.session import get_sessionmaker

        with get_sessionmaker()() as db:
            titles = {name: db.get(Paper, paper_id).title for name, paper_id in papers.items()}
        print(f"model: {get_settings().llm_model}", flush=True)
        for q in questions:
            started = time.perf_counter()
            state = graph.ask(papers[q["paper"]], titles[q["paper"]], q["question"], max_wait=120)
            texts = {p.chunk_id: p.text for p in state["passages"]}
            answer = " ".join(s.text for s in state["statements"])
            odd = [
                s.text
                for s in state["statements"]
                if numbers(s.text) - numbers(" ".join(texts[c.chunk_id] for c in s.citations))
            ]
            result = {
                "id": q["id"],
                "split": q["split"],
                "question": q["question"],
                "expected": q["answer"],
                "statements": [s.model_dump(mode="json") for s in state["statements"]],
                "missing": state["reply"].missing,
                "answers": state["answers"],
                "unconfirmed": len(state["removed"]),
                "odd_numbers": odd,
                "seconds": round(time.perf_counter() - started, 1),
            }
            if q["answer"]:
                labelled = {
                    chunk_id
                    for chunk_id, text in texts.items()
                    if any(contains(text, e["quote"]) for e in q["evidence"])
                }
                cited = {c.chunk_id for s in state["statements"] for c in s.citations}
                result["found"] = bool(labelled)
                result["cited"] = bool(labelled & cited)
                result["correct"] = all(has(answer, e) for e in q["must_include"])
            else:
                result["abstained"] = not state["statements"]
                result["flagged"] = bool(state["reply"].missing)
            results.append(result)
            (PDFS / "answers.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
            keys = ("found", "cited", "correct", "abstained", "flagged", "answers", "seconds")
            print(q["id"], {k: result[k] for k in keys if k in result}, flush=True)

    for split in ("dev", "test"):
        rows = [r for r in results if r["split"] == split]
        asked = [r for r in rows if r["expected"]]
        none = [r for r in rows if not r["expected"]]
        print(
            f"{split}: correct {sum(r['correct'] for r in asked)}/{len(asked)}"
            f"  cited {sum(r['cited'] for r in asked)}/{len(asked)}"
            f"  no answer given {sum(r['abstained'] for r in none)}/{len(none)}"
            f"  no answer or gap stated {sum(r['abstained'] or r['flagged'] for r in none)}"
            f"/{len(none)}"
            f"  unconfirmed {sum(r['unconfirmed'] for r in rows)}"
            f"  odd numbers {sum(len(r['odd_numbers']) for r in rows)}"
            f"  statements {sum(len(r['statements']) for r in rows)}"
        )


if __name__ == "__main__":
    main()
