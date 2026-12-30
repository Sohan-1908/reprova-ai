# Reprova AI

Reprova takes a machine-learning paper and one of its reported results, and helps you try to reproduce
it. It finds the settings in the paper, shows what the paper leaves open, has an AI write the code, runs
it in a sandbox after your approval, and compares the result with the paper.

![A reproducibility report: 92.105 percent measured against 92.5 percent in the paper](docs/images/report.png)

The start page, in the dark theme:

![The start page, with the latest result next to the paper's](docs/images/home.png)

**What makes it more than a chat about a PDF**

- **Quotes are checked by code.** Every statement and every setting "from the paper" carries a quote that
  was found in the PDF. Anything else is marked as an assumption or as not found.
- **You approve twice:** the plan, and then the exact code and data of each run. Any change needs a new
  approval.
- **Generated code runs in a locked container:** no network, no host files, fixed limits.
- **Fixed rules set the verdict, not an AI.** The tolerance is chosen before the result, and raising it
  later has no effect.

## Results so far

| What was measured | Result |
|---|---|
| fastText on AG News, code written by an AI | 92.11% accuracy; the paper reports 92.5% |
| Search: a labelled passage is among the 6 the AI reads | 28 of 30 questions |
| Answers have every expected fact | 27 of 30 (tuning papers 15/15, held-out papers 12/15) |
| Says so when the paper has no answer | 10 of 10 questions |
| Extracted passages open at the right place | 820 of 820, on 11 papers |

The fastText run went through the whole app with a live AI, from the arXiv link to the report, which calls
it *reproduced*: the difference is within the tolerance of 0.5 set before the run. A person corrected the
AI's plan before approving it. Earlier code gave 92.41% but only *partially reproduced*, because it never
reads two settings of its plan. The test sets are small and were written by an AI without human review, and only this one
experiment has been reproduced. The scores for planning are incomplete. The Evaluation page of the app
and [evals/results.json](evals/results.json) give the method and limits of each number.

## How it works

```text
PDF -> sections and passages -> questions with checked quotes
                             -> plan -> [you approve] -> code and tests, checked in the sandbox
                                     -> [you approve] -> run -> verdict and report
```

FastAPI, a separate worker, Postgres with pgvector, LangGraph and a React frontend. Search combines
embeddings and BM25 with a reranker, all on the CPU. The language model is `gpt-oss-120b` on Groq; any
server with an OpenAI-style API can replace it. [Architecture](docs/architecture.md) explains the design,
and the [threat model](docs/threat-model.md) covers what could go wrong.

### Where the RAG and the agents are

| Part | Code | What it does |
|---|---|---|
| RAG | [`retrieval/`](backend/app/retrieval), [`chat/graph.py`](backend/app/chat/graph.py) | Searches the paper, answers from the passages, checks every quote, and answers again if a quote is wrong |
| Planning agent | [`planning/workflow.py`](backend/app/planning/workflow.py) | Finds the result and its settings, drafts a plan, and stops twice for your decision. Its place is saved in Postgres |
| Coding agent | [`experiments/codegen.py`](backend/app/experiments/codegen.py), [`experiments/projects.py`](backend/app/experiments/projects.py) | Writes code and tests, runs them in the sandbox, reads the error and repairs the code, up to 3 times |

The first two are LangGraph graphs; the coding agent is a loop over background jobs. Code fixes the
order of the steps and what each may do. The language model fills in forms and never picks its own tools,
because it reads untrusted papers and its code is executed.

## Limitations

- For small experiments only: supervised training on a CPU with NumPy, SciPy or scikit-learn.
- One seed per run, so the variation between seeds is unknown.
- The AI can take a value from another experiment in the same paper. Review each value before approving.
- Tests written by the same AI can share the mistakes of its code.
- For one user on their own computer. There is no login.

[Implementation status](docs/IMPLEMENTATION_STATUS.md) has the full list.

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

[A demo in five minutes](docs/demo.md) shows the whole path.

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
settings of five experiments in `evals/planning/labels.json`. Add `--save` to the first command to
publish its scores in `evals/results.json`. To score the saved answers again without an LLM:

```
uv run --project backend python evals/rag/answers.py --rescore evals/rag/answers-2026-12-29.json
```

## Documentation

- [Architecture](docs/architecture.md)
- [Data model](docs/data-model.md)
- [Threat model](docs/threat-model.md)
- [Decisions](docs/decisions/0001-initial-stack.md)
- [Original blueprint](docs/PROJECT_BLUEPRINT.md)
