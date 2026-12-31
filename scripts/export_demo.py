"""Record the API's answers for the read-only online demo, into frontend/demo/data.

    uv run --project backend python scripts/export_demo.py <workspace id>

Reprova must be running. The script asks for your name and password. Everything in the workspace
becomes public with the demo, so give it one that you made for this. The PDF is not copied, and of
its text only the passages that are quoted.
"""

import argparse
import getpass
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import httpx

OUT = Path(__file__).resolve().parents[1] / "frontend" / "demo" / "data"
MAX_FILE = 500_000  # bytes; larger outputs, such as trained weights, stay out


def chunk_ids(value) -> Iterator[str]:
    """Every passage that something recorded points to."""
    if isinstance(value, dict):
        if value.get("chunk_id"):
            yield value["chunk_id"]
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from chunk_ids(item)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workspace")
    parser.add_argument("--api", default="http://127.0.0.1:8000/api")
    args = parser.parse_args()
    client = httpx.Client(base_url=args.api, timeout=60)
    who = {"name": input("Name: "), "password": getpass.getpass("Password: ")}
    client.post("/session", json=who).raise_for_status()

    answers: dict[str, object] = {}

    def record(path: str):
        answers[path] = client.get(path).raise_for_status().json()
        return answers[path]

    workspace = record(f"/workspaces/{args.workspace}")
    summaries = client.get("/workspaces").raise_for_status().json()
    answers["/workspaces"] = [w for w in summaries if w["id"] == workspace["id"]]
    for path in ("/chat/settings", "/evaluations", "/datasets/catalog", "/agent-usage"):
        record(path)

    record(f"/workspaces/{workspace['id']}/goals")
    for comparison in record(f"/workspaces/{workspace['id']}/comparisons"):
        record(f"/comparisons/{comparison['id']}")

    files: dict[str, bytes] = {}
    runs, datasets = set(), {}
    for paper in record(f"/workspaces/{workspace['id']}/papers"):
        record(f"/papers/{paper['id']}")
        record(f"/papers/{paper['id']}/questions")
        record(f"/papers/{paper['id']}/analysis")
        record(f"/papers/{paper['id']}/related")
        for conversation in record(f"/papers/{paper['id']}/conversations"):
            record(f"/conversations/{conversation['id']}")
        for plan in record(f"/papers/{paper['id']}/reproduction-plans"):
            record(f"/plans/{plan['id']}")
            for summary in record(f"/plans/{plan['id']}/projects"):
                project = record(f"/projects/{summary['id']}")
                datasets[project["dataset"]["id"]] = project["dataset"]
                runs.update(run["id"] for run in project["runs"])

    for run_id in runs:
        run = record(f"/runs/{run_id}")
        record(f"/runs/{run_id}/log?offset=0")
        record(f"/runs/{run_id}/usage")
        if client.get(f"/runs/{run_id}/report").is_success:
            record(f"/runs/{run_id}/report")
            report = client.get(f"/runs/{run_id}/report.md").raise_for_status()
            files[f"/runs/{run_id}/report.md"] = report.content
        kept = [a for a in run["artifacts"] if a["size"] <= MAX_FILE]
        for artifact in kept:
            path = f"/runs/{run_id}/files/{artifact['name']}"
            files[path] = client.get(quote(path)).raise_for_status().content
        run["artifacts"] = kept

    quoted = set(chunk_ids(answers))
    for paper in answers[f"/workspaces/{workspace['id']}/papers"]:
        content = record(f"/papers/{paper['id']}/content")
        content["chunks"] = [c for c in content["chunks"] if c["id"] in quoted]
    recent = client.get("/runs").raise_for_status().json()
    answers["/runs"] = [run for run in recent if run["id"] in runs]
    answers["/datasets"] = list(datasets.values())
    # Nobody can decide anything in the demo, and other workspaces stay private.
    papers = client.get("/overview").raise_for_status().json()["papers"]
    answers["/overview"] = {
        "waiting": [],
        "papers": [paper for paper in papers if paper["workspace_id"] == workspace["id"]],
    }

    for path, answer in answers.items():
        name = path.split("?")[0] + ".json"
        files[name] = json.dumps(answer, ensure_ascii=False, indent=1).encode() + b"\n"
    shutil.rmtree(OUT, ignore_errors=True)
    for path, content in files.items():
        target = OUT / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    print(f"{len(files)} files, {sum(map(len, files.values())) // 1000} kB in {OUT}")


if __name__ == "__main__":
    main()
