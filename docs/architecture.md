# Architecture

Sections marked *(planned)* are designs, not code.

```text
React UI --/api--> FastAPI ----> PostgreSQL + pgvector <---- Worker ----> sandbox container
                                 data, vectors, jobs,        ingestion,
                                 graph checkpoints           graphs, runs
```

- **API** validates requests, records approvals and enqueues jobs. It never runs generated code.
- **Worker** is a separate host process and the only component that talks to Docker.
- **PostgreSQL** is the only stateful service. PDFs and run artifacts go in `storage/`.

## Job queue

`app/jobs/queue.py` keeps jobs in Postgres, so they survive restarts. A worker holds a job under a
lease that it renews while working. If the worker dies, the lease expires and the job is retried
until `max_attempts` is used up. The attempt number stops a stale worker from finishing a job that
has moved on. Delivery is at least once, so handlers must be safe to repeat. Experiment runs use
`max_attempts=1`, so they are never repeated.

## Experiment runs

`app/experiments/service.py` owns the lifecycle and `sandbox.py` owns the container.

1. `create_run` copies the code and `config.json` to `storage/runs/<id>/code`, hashes the copy and
   queues a job.
2. The worker re-hashes the copy and refuses to run it if anything changed.
3. `main.py` runs in a fresh container and writes `metrics.json`, plus any other files, to
   `/output`. Its printed output goes to `log.txt`.
4. The container streams `/output` back as a tar. The host keeps only plain files with safe names,
   then validates the metrics.

`/output` is a 64 MB in-memory disk, not a host folder, so code can neither fill the host disk nor
leave links there. The cost is that a run stopped by a limit keeps its log but not its files.

Statuses are `queued`, `running`, `completed`, `failed`, `timed_out`, `out_of_memory` and
`cancelled`. `completed` means the code exited cleanly with valid metrics. It does **not** mean a
result was reproduced.

If the worker dies, its lease expires and the run is marked failed. The container also has its own
timer, so it stops even if no worker returns.

## Workflows *(planned)*

Two LangGraph graphs, with checkpoints in Postgres:

- **Q&A:** retrieve, rerank, check evidence, answer or abstain, verify citations
- **Reproduction:** extract, plan, validate, **plan approval**, generate, test in sandbox,
  **run approval**, run, compare, report

Generated tests are generated code too, so they run in the sandbox. Plan approval authorises
generating the code and testing it there; the full experiment needs the second approval.

An approval stores the hash of the exact plan or code it covers. Editing either invalidates it.

## Retrieval *(planned)*

Section-aware chunks, bge-small embeddings and BM25, fused with RRF, then a cross-encoder reranker.
Each step is kept only if it improves scores on the labelled question set.

## Reproduction status *(planned)*

Set by rules from the recorded run: completion, matching protocol, and difference against the
tolerance fixed at plan approval. An LLM may explain the status but cannot set it.
