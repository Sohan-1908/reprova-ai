"""Score how well search finds the passages that answer each question.

    uv run --project backend python evals/rag/retrieval.py [--misses] [--variant NAME] [--save]

--save puts the scores in evals/results.json.

A passage counts as relevant if it is on the labelled page and contains the labelled quote.
hit@k: share of questions with a relevant passage in the top k. MRR: mean of 1 / rank of the first
relevant passage. recall@k: share of a question's relevant passages found in the top k.

Variants change one design choice, to show what it is worth:
no-heading  passages are indexed without their section heading
overlap     passages are indexed with the last 300 characters of the one before
minilm      all-MiniLM-L6-v2 embeddings instead of bge-small
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import results
from common import QUESTIONS, cache_model_outputs, paper_database

DEPTH = 20
NAMES = {
    "dense": "Embeddings",
    "keyword": "Keywords (BM25)",
    "hybrid": "Both",
    "reranked": "Both, then reranker (used)",
}


def apply_variant(name: str) -> None:
    import numpy as np

    from app.retrieval import models, search

    original = search.index_texts
    if name == "no-heading":
        search.index_texts = lambda passages: [text for _, text in passages]
    elif name == "overlap":

        def overlap(passages):
            before = [("", "")] + list(passages[:-1])
            tails = [
                p[1][-300:] if p[0] == q[0] else "" for p, q in zip(before, passages, strict=False)
            ]
            return original(
                [(h, f"{tail} {t}") for (h, t), tail in zip(passages, tails, strict=True)]
            )

        search.index_texts = overlap
    elif name == "minilm":
        # This model averages its token vectors and uses no question prefix.
        models.EMBEDDER = models.ModelFiles(
            "sentence-transformers/all-MiniLM-L6-v2",
            "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        )
        models.QUERY_PREFIX = ""

        def embed(texts):
            from tokenizers import Truncation

            tokenizer, session, names = models._load(models.EMBEDDER)
            vectors = []
            for text in texts:
                e = tokenizer.encode(text, truncation=Truncation(256), padding=None)
                feed = {
                    "input_ids": e.ids,
                    "attention_mask": e.attention_mask,
                    "token_type_ids": e.type_ids,
                }
                feed = {k: np.array([v], dtype=np.int64) for k, v in feed.items() if k in names}
                vectors.append(session.run(None, feed)[0][0].mean(axis=0))
            vectors = np.array(vectors)
            return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

        models._embed = embed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--misses", action="store_true")
    parser.add_argument("--variant", choices=["no-heading", "overlap", "minilm"])
    parser.add_argument("--save", action="store_true")
    arguments = parser.parse_args()
    if arguments.save and arguments.variant:
        parser.error("only the search that the app uses can be saved")
    cache_model_outputs()
    if arguments.variant:
        apply_variant(arguments.variant)
    answerable = [q for q in QUESTIONS if q["answer"]]
    with paper_database() as papers:
        from sqlalchemy import select

        from app.db.models import PaperChunk
        from app.db.session import get_sessionmaker
        from app.retrieval.quotes import page_of
        from app.retrieval.search import Mode, search

        db = get_sessionmaker()()
        relevant: dict[str, set] = {}
        for q in answerable:
            chunks = db.scalars(select(PaperChunk).where(PaperChunk.paper_id == papers[q["paper"]]))
            chunks = list(chunks)
            relevant[q["id"]] = set()
            for evidence in q["evidence"]:
                found = {
                    c.id
                    for c in chunks
                    if page_of(c.text, c.regions, evidence["quote"]) == evidence["page"]
                }
                if not found:
                    raise SystemExit(f"{q['id']}: no passage has {evidence}")
                relevant[q["id"]] |= found

        print(f"{'':10} {'split':5} {'n':>3} {'hit@1':>6} {'hit@3':>6} {'hit@6':>6} {'MRR':>6} "
              f"{'recall@6':>9}")  # fmt: skip
        rows, read = [], 0
        for mode in Mode:
            ranks, recalls = {}, {}
            for q in answerable:
                passages = search(db, papers[q["paper"]], q["question"], DEPTH, mode)
                hits = [
                    i for i, p in enumerate(passages, start=1) if p.chunk_id in relevant[q["id"]]
                ]
                ranks[q["id"]] = hits[0] if hits else None
                recalls[q["id"]] = sum(i <= 6 for i in hits) / len(relevant[q["id"]])
            for split in ("dev", "test"):
                ids = [q["id"] for q in answerable if q["split"] == split]
                found = [ranks[i] for i in ids]

                def hit(k, found=found):
                    return sum(r is not None and r <= k for r in found) / len(found)

                mrr = sum(1 / r for r in found if r) / len(found)
                recall = sum(recalls[i] for i in ids) / len(ids)
                print(f"{mode:10} {split:5} {len(ids):3} {hit(1):6.2f} {hit(3):6.2f} {hit(6):6.2f} "
                      f"{mrr:6.2f} {recall:9.2f}")  # fmt: skip
                papers_used = "Tuning" if split == "dev" else "Held-out"
                scores = [f"{score:.2f}" for score in (hit(1), hit(3), hit(6), mrr)]
                rows.append([NAMES[mode], papers_used, *scores])
            read = sum(r is not None and r <= 6 for r in ranks.values())  # the last mode is used
            if arguments.misses:
                print(
                    "   not in top 6:",
                    {i: r for i, r in ranks.items() if not r or r > 6},
                )
        db.close()
    if arguments.save:
        results.save("search", f"{read} of {len(answerable)}", rows)


if __name__ == "__main__":
    main()
