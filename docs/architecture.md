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

## Paper ingestion

1. The API stores an uploaded PDF under `storage/papers/<id>/` or records an arXiv ID, then queues
   a job. A file or arXiv ID already in the workspace returns the existing paper.
2. For arXiv, the worker gets the metadata from the official API, then the PDF.
3. `app/ingestion/pdf.py` parses the PDF in a separate process with a timeout.
4. Each chunk is embedded together with its section heading. The search models are downloaded from
   Hugging Face once, at a pinned revision, and run on the CPU.
5. Sections and chunks replace anything an earlier attempt stored, so the job is safe to repeat.

A chunk belongs to one section and has the regions of the page it came from, as fractions of the
page. The viewer draws them as highlights, and `/papers/<id>?chunk=<id>` links to a passage.
Chunks are at most about 1,600 characters, because the embedding model reads 512 tokens. They do not
overlap. Tables are kept apart from prose, joined to their caption, with cells separated by `|`.

Sections are found from numbering, font size and weight. The rules were written against LaTeX
papers, and `evals/ingestion/check_locations.py` measures them on any PDF.

## Questions about a paper

`app/chat/graph.py` is a LangGraph graph that runs inside the API request:

```text
[rewrite follow-up] -> search -> answer -> check quotes -> (answer once more) -> done
```

1. **Rewrite:** only for follow-ups. A small model turns "and for how long?" into a full question.
2. **Search** (`app/retrieval/search.py`): the 20 nearest chunks by embedding and the 20 best by
   BM25 are fused by rank. A cross-encoder reorders the top 20, and the best 6 are kept.
3. **Answer:** the LLM fills in a fixed form: statements, each with quotes from numbered passages,
   and what is missing. It has no tools.
4. **Check:** code, not a model, looks for each quote in the passage it names, ignoring case,
   spacing and character variants. Statements without a confirmed quote go back to the model once
   and are then dropped. The user is told how many.

A confirmed quote proves the words are in the paper. It does not prove that the statement follows
from them, so the quote is always shown next to the statement.

One question is normally one LLM call, because Groq's free plan allows 100 requests a day and 8,000
tokens a minute per model. `app/core/llm.py` waits up to 30 seconds for a limit to clear and reports
anything longer. Any server with an OpenAI-style API and JSON schema output can replace Groq. Only
finished answers are stored; a failed question stays in the text box.

## Workflows *(planned)*

Two LangGraph graphs. The second keeps checkpoints in Postgres:

- **Q&A:** built, see above. It runs inside one request and keeps no checkpoints
- **Reproduction:** extract, plan, validate, **plan approval**, generate, test in sandbox,
  **run approval**, run, compare, report

Generated tests are generated code too, so they run in the sandbox. Plan approval authorises
generating the code and testing it there; the full experiment needs the second approval.

An approval stores the hash of the exact plan or code it covers. Editing either invalidates it.

## Reproduction status *(planned)*

Set by rules from the recorded run: completion, matching protocol, and difference against the
tolerance fixed at plan approval. An LLM may explain the status but cannot set it.
