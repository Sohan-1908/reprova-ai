"""Score how the supervisor passes goals on, using the configured small LLM.

    uv run --project backend python evals/agents/routing.py [--only ID ...] [--more] [--save]

The supervisor gets the papers and runs of evals/agents/goals.json and picks agents, which are
replaced by stand-ins that only say they are at work. Results are saved to
storage/evals/routing.json after each goal; --more asks only the goals that are not in it.
--save puts the scores in evals/results.json, once every goal was asked.

right     every piece of work it started is one that the goal calls for, on the right papers or run
finished  it ended by itself, without an error
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import results as published

ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((Path(__file__).parent / "goals.json").read_text("utf-8"))
SAVED = ROOT / "storage" / "evals" / "routing.json"
KINDS = {
    "ask": "A question about one paper",
    "all": "A question about several papers",
    "overview": "An overview of a paper",
    "compare": "A comparison",
    "related": "A search for other papers",
    "plan": "A reproduction",
    "run": "A question about a run",
    "none": "Something it cannot do",
}


def fits(goal: dict, started: list[dict]) -> bool:
    accepted = goal["accept"]
    if not started:
        return any(option["tool"] == "finish" for option in accepted)
    return all(
        any(all(work.get(key) == value for key, value in option.items()) for option in accepted)
        for work in started
    )


def attempt(goal: dict) -> dict:
    from app.agents.supervisor import Hands, PaperItem, RunItem, Supervisor, told
    from app.core import llm

    started: list[dict] = []

    def begin(tool: str, outcome: str, **on: object) -> str:
        started.append({"tool": tool, **on})
        return outcome

    # It has to fit every question: an answer about something else makes the supervisor ask again.
    answered = told(["(two statements with quotes, which answer the whole question)"])
    hands = Hands(
        ask=lambda i, text, watch: begin("ask_paper", answered, papers=[i + 1]),
        ask_all=lambda text, watch: begin("ask_library", answered),
        analyse=lambda i: begin("analyse_paper", "the analyst is reading it", papers=[i + 1]),
        compare=lambda i, focus: begin(
            "compare_papers", "being compared", papers=sorted(n + 1 for n in i)
        ),
        related=lambda i, words: begin("find_related", "being searched", papers=[i + 1]),
        plan=lambda i, text: begin("plan_reproduction", "being planned", papers=[i + 1]),
        review=lambda i: begin("review_run", "the critic is on it", run=i + 1),
    )
    supervisor = Supervisor(
        goal["goal"],
        [PaperItem(title, True) for title in DATA["papers"]],
        [RunItem(text) for text in DATA["runs"]],
        hands,
        max_wait=150,
    )
    with llm.metered() as used:
        supervisor.run()
    return {
        "id": goal["id"],
        "goal": goal["goal"],
        "started": started,
        "right": fits(goal, started),
        "finished": supervisor.done,
        "note": supervisor.note,
        "steps": [step.model_dump() for step in supervisor.steps],
        "tokens": used["tokens"],
    }


def report(results: list[dict]) -> list[list[str]]:
    rows = []
    for kind, words in KINDS.items():
        found = [r for r in results if r["id"].startswith(f"{kind}-")]
        if found:
            rows.append([words, f"{sum(r['right'] for r in found)}/{len(found)}"])
    for words, count in rows:
        print(f"{words:35} {count}")
    print("not right:", [(r["id"], r["started"]) for r in results if not r["right"]])
    refused = sum((s["outcome"] or "").startswith("Refused") for r in results for s in r["steps"])
    steps = sum(len(r["steps"]) for r in results)
    print(f"finished {sum(r['finished'] for r in results)}/{len(results)}, {steps} steps, "
          f"{refused} refused, {sum(r['tokens'] for r in results)} tokens")  # fmt: skip
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--more", action="store_true")
    parser.add_argument("--save", action="store_true")
    arguments = parser.parse_args()
    from app.core import llm

    results = json.loads(SAVED.read_text("utf-8")) if arguments.more and SAVED.is_file() else []
    done = {r["id"] for r in results}
    for goal in DATA["goals"]:
        if goal["id"] in done or (arguments.only and goal["id"] not in arguments.only):
            continue
        try:
            result = attempt(goal)
        except llm.LlmError as exc:
            print(f"{goal['id']}: {exc}\nStopped. Continue later with --more.")
            break
        results.append(result)
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        SAVED.write_text(json.dumps(results, indent=1), encoding="utf-8")
        print(goal["id"], result["right"], result["started"], result["tokens"], flush=True)
    rows = report(results)
    if arguments.save:
        if len(results) < len(DATA["goals"]):
            raise SystemExit("not saved: not every goal was asked")
        right = sum(r["right"] for r in results)
        published.save("agents", f"{right} of {len(results)}", rows)


if __name__ == "__main__":
    main()
