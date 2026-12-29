# Reprova AI

Turns machine-learning papers into traceable, reviewable reproduction experiments: cited answers,
plans that separate reported facts from assumptions, approved sandboxed runs, and a comparison
with the paper's reported result.

**Status:** early development. You can add papers, read them with located passages, ask questions
answered with checked quotes, plan how to reproduce a reported result, let an AI write the code for the
approved plan, and run it in a sandbox after a second approval; see
[implementation status](docs/IMPLEMENTATION_STATUS.md) for what works today.

## Run it

You need Python 3.11 or 3.12, [uv](https://docs.astral.sh/uv/) and Node 20.17+ (20.x).
Docker is needed to run experiments and for the main database. Without it the app still starts,
using a separate embedded Postgres.

```
npm ci --prefix frontend
uv run --project backend python scripts/dev.py
```

The first paper you add also downloads the search models (225 MB). To ask questions or
plan an experiment, copy `.env.example` to `.env` and add a free
[Groq](https://console.groq.com/keys) key. Passages from the paper are sent to Groq, so do not use it
for confidential papers. The free plan allows about 12 plans or 50 questions a day; writing code for a
plan uses about as much as one or two plans.

Then open http://127.0.0.1:5173. Add `--check` to the second command to start everything, smoke
test it and stop.

To try the sandbox without an LLM, keep that running and, in a second terminal:

```
uv run --project backend python scripts/run_sample.py
```

The first run or code check also builds the sandbox image, which needs internet access.

## Test it

```
cd backend
uv run pytest
uv run ruff check . ../scripts ../sandbox ../evals

cd ../frontend
npm test
npm run build
```

Backend tests use a throwaway embedded Postgres unless `TEST_DATABASE_URL` is set. Sandbox tests
are skipped if Docker is not running. One test uses the real search models and downloads them if
needed; leave it out with `-m "not real_models"`.

## Measure it

```
uv run --project backend python evals/rag/retrieval.py     # search only, no LLM
uv run --project backend python evals/rag/answers.py       # about 25 minutes on Groq's free plan
uv run --project backend python evals/planning/extraction.py   # about 8 minutes
```

The questions, with the quotes that answer them, are in `evals/rag/questions.json`, and the expected
settings of five experiments in `evals/planning/labels.json`. Scores are in the [implementation status](docs/IMPLEMENTATION_STATUS.md).

## Documentation

- [Architecture](docs/architecture.md)
- [Data model](docs/data-model.md)
- [Threat model](docs/threat-model.md)
- [Decisions](docs/decisions/0001-initial-stack.md)
- [Original blueprint](docs/PROJECT_BLUEPRINT.md)
