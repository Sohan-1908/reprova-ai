"""Score the target results and settings that planning extracts, using the configured LLM.

    uv run --project backend python evals/planning/extraction.py [--split dev|test] [--only ID ...]

Uses up to two LLM calls per case. Groq's free limit is 8,000 tokens a minute, so all cases take
about 8 minutes. LLM answers are kept in storage/evals/llm under a hash of the exact request, so
running again only sends requests that changed or that a usage limit stopped. Set REPROVA_LLM_MODEL
to score another model.

target     the first result listed is the labelled number, on its page
correct    settings with the labelled value
wrong      settings with another value, or with a value although the paper gives none
missed     settings the paper gives that were reported as not found
not given  settings the paper does not give that were reported as not found
other      labelled extra settings that were found
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rag"))

from answers import plain
from common import PDFS, cache_model_outputs, paper_database

CASES = json.loads((Path(__file__).parent / "labels.json").read_text(encoding="utf-8"))["cases"]


def cache_llm() -> None:
    from app.core import llm

    complete = llm.complete
    folder = PDFS / "llm"
    folder.mkdir(parents=True, exist_ok=True)

    def cached(model, system, user, output, max_tokens, max_wait):
        request = [model, system, user, llm.strict_schema(output)]
        path = folder / f"{hashlib.sha256(json.dumps(request).encode()).hexdigest()}.json"
        if not path.is_file():
            reply = complete(model, system, user, output, max_tokens, max_wait)
            path.write_text(reply.model_dump_json(), encoding="utf-8")
        return output.model_validate_json(path.read_text(encoding="utf-8"))

    llm.complete = cached


def matches(value, expected) -> bool:
    if isinstance(expected, int | float):
        return value == expected
    text = plain(" ".join(value) if isinstance(value, list) else str(value))
    return any(option.lower() in text for option in expected.split("|"))


def score_case(case: dict, paper_id, score: Counter) -> None:
    from app.db.models import Paper
    from app.db.session import get_sessionmaker
    from app.planning import extract

    print(f"\n{case['id']}: {case['goal']}", flush=True)
    with get_sessionmaker()() as db:
        title = db.get(Paper, paper_id).title
        queries = extract.result_queries(case["goal"])
        passages = extract.gather(db, paper_id, queries, extract.result_budget())
    results = extract.find_results(case["goal"], title, passages)
    for r in results:
        print(f"  result {r.value:g} {r.unit}, {r.method}, {r.dataset} [{r.table_column}]")
    label, first = case["target"], results[0] if results else None
    right = (label is None) == (first is None) and (
        label is None or (first.value == label["value"] and first.evidence[0].page == label["page"])
    )
    score["target"] += right
    score["cases"] += 1
    if not right:
        print("  WRONG TARGET")
    if label is None or first is None:
        return

    target = extract.describe(first)
    with get_sessionmaker()() as db:
        queries = extract.fact_queries(first)
        passages = extract.gather(db, paper_id, queries, extract.fact_budget(), settings=True)
    facts = extract.find_facts(target, title, passages)
    pages = {e.id: e.page for e in facts.evidence}
    for path, field in facts.fields.items():
        shown = f"  {path}: {field.value} {field.rationale or ''}"
        if path not in case["settings"]:
            print(f"{shown} (not labelled)")
            continue
        expected = case["settings"][path]
        if expected is None:
            outcome = "not given" if field.value is None else "wrong"
        elif field.value is None:
            outcome = "missed"
        else:
            outcome = "correct" if matches(field.value, expected["expect"]) else "wrong"
            on_page = {pages[id] for id in field.evidence_ids} & set(expected["pages"])
            score["right page"] += outcome == "correct" and bool(on_page)
        score[outcome] += 1
        score["given" if expected else "absent"] += 1
        print(f"{shown} -> {outcome}")
    for name, field in facts.other.items():
        print(f"  other {name}: {field.value}")
    texts = [f"{name} {field.value}" for name, field in facts.other.items()]
    for name, expected in case["other"].items():
        found = any(matches(text, expected["expect"]) for text in texts)
        score["other"] += found
        score["other labelled"] += 1
        if not found:
            print(f"  MISSED other {name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"])
    parser.add_argument("--only", nargs="*")
    arguments = parser.parse_args()
    cases = [
        c
        for c in CASES
        if (not arguments.split or c["split"] == arguments.split)
        and (not arguments.only or c["id"] in arguments.only)
    ]
    cache_model_outputs()
    cache_llm()
    totals: dict[str, Counter] = {"dev": Counter(), "test": Counter()}
    with paper_database() as papers:
        from app.core.config import get_settings
        from app.core.llm import LlmError

        print(f"model: {get_settings().llm_model}")
        for case in cases:
            try:
                score_case(case, papers[case["paper"]], totals[case["split"]])
            except LlmError as exc:
                print(f"  FAILED: {exc}")
                totals[case["split"]]["failed"] += 1
                if "limit" in str(exc):
                    print("  The scores leave out the rest.")
                    break
    for split, s in totals.items():
        if s["cases"]:
            print(
                f"\n{split}: target {s['target']}/{s['cases']}, correct {s['correct']}/{s['given']}"
                f" (right page {s['right page']}), wrong {s['wrong']}, missed {s['missed']}, "
                f"not given {s['not given']}/{s['absent']}, "
                f"other {s['other']}/{s['other labelled']}, failed cases {s['failed']}"
            )


if __name__ == "__main__":
    main()
