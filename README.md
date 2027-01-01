# Reprova AI

Reprova takes a machine-learning paper and one of its reported results, and helps you try to reproduce
it. You give it a goal. A small team of AI agents reads the paper, plans the experiment, writes the code
and looks into the result. The code runs in a sandbox after your approval, and fixed rules compare the
result with the paper.

**[Open the online demo](https://sohan-1908.github.io/reprova-ai/)**: a recorded run on two papers, read-only and
without an account.

![A reproducibility report: 92.447 percent measured against 92.5 percent in the paper, reproduced](docs/images/report.png)

The start page, in the dark theme:

![The start page, with the latest result next to the paper's](docs/images/home.png)

**What makes it more than a chat about a PDF**

- **Quotes are checked by code.** Every statement and every setting "from the paper" carries a quote that
  was found in the PDF. Anything else is marked as an assumption or as not found.
- **Agents choose their own steps, and you can watch them.** The research agent decides what to search
  and read, in one paper or in your whole library. The critic reads the code and the paper after a run, and proposes at most one change.
- **Papers side by side, with a source in every cell.** The analyst writes a profile of each paper, and a
  note without a quote that holds its numbers is refused.
- **The verdict asks whether the comparison is fair.** A run on part of the test data is inconclusive, and a
  plan that departs from the paper cannot count as fully reproduced.
- **Agents cannot approve anything.** You approve the plan, any change the critic proposes, and the exact
  code and data of each run.
- **Generated code runs in a locked container:** no network, no host files, fixed limits.
- **Fixed rules set the verdict, not an AI.** The tolerance is chosen before the result, and raising it
  later has no effect.

## Results so far

| What was measured | Result |
|---|---|
| fastText on AG News, code written by an AI | 92.11% accuracy; 92.45% with newer code that Claude corrected. Both *reproduced*. The paper reports 92.5% |
| Planning: settings in the paper are right | 11 of 14; the 3 wrong ones are from one paper |
| Planning: settings that are not in the paper are left empty | 15 of 15 |
| The supervisor gives a goal to the right agent | 24 of 27; 23 in an earlier run |
| Search: a labelled passage is among the 6 the AI reads | 28 of 30 questions |
| Answers have every expected fact, *before* the research agent | 27 of 30 (tuning papers 15/15, held-out papers 12/15) |
| Statements fully supported by their own quotes, judged by another AI, *before* the research agent | 34 of 40; the other 6 partly |
| Says so when the paper has no answer, *before* the research agent | 10 of 10 questions |
| Extracted passages open at the right place | 820 of 820, on 11 papers |

The first fastText run went through the whole app with a live AI, from the arXiv link to the report, which
calls it *reproduced*: the difference is within the tolerance of 0.5 set before the run. Claude,
the AI assistant that helps to build this project, corrected the plan and approved it in the user's place. Earlier code gave 92.41% but only *partially reproduced*,
because it never reads two settings of its plan. A second pass with new code gave 91.87%, *not reproduced*. A change
that the critic proposed did not help. After Claude edited the code to follow the plan, it gave 92.36%, *partially
reproduced*, because it still ignored one setting. The coding agent now has to follow every setting. New code from it gave
92.45%, *reproduced*, after Claude corrected how it lowers the learning rate. The online demo and the pictures above show
this last run, and list the earlier ones. All use the same test data, and no independent person has reviewed them. The three answer scores belong to the earlier version,
which searched once and answered in one request. **Whether the research agent does better has not been
measured yet.** Profiles, comparisons and library questions have not been measured either. They were tried with a live AI on two
papers. The library answer was right, but 4 of the first 10 points in comparisons were wrong. A second check now drops those
four, and the three points in the demo are right. It was not tested on other papers, so **check each point against its quotes**. The test sets are small and were written by an AI without human review, and only this
one experiment has been reproduced. The Evaluation page of the
app and [evals/results.json](evals/results.json) give the method and limits of each number.

## How it works

```text
your goal -> supervisor -> research agent -> answer with checked quotes
                        -> analyst -> profile of a paper -> comparison of several papers
                        -> planning agent -> [you approve the plan]
                             -> coding agent -> code, checked in the sandbox -> [you approve the run]
                                  -> run -> verdict by fixed rules -> report
                        -> critic -> possible reasons, one change -> [you approve it] -> coding agent
```

FastAPI, a separate worker, Postgres with pgvector, LangGraph and a React frontend. Search combines
embeddings and BM25 with a reranker, all on the CPU. The language models are `gpt-oss-120b` and, for the
supervisor, `gpt-oss-20b` on Groq; any
server with an OpenAI-style API can replace it. [Architecture](docs/architecture.md) explains the design,
and the [threat model](docs/threat-model.md) covers what could go wrong.

### Where the RAG and the agents are

RAG is in [`retrieval/`](backend/app/retrieval): search in the paper, and the check of every quote. The
agents use it as one of their tools. They are in [`agents/`](backend/app/agents):

| Agent | What it decides itself | What it cannot do |
|---|---|---|
| [Supervisor](backend/app/agents/supervisor.py) | Which agent serves your goal, and on which paper or run | Approve anything, or answer from its own knowledge |
| [Research](backend/app/agents/research.py) | What to search for, in one paper or in all, which section or table to open, when it knows enough | Give a statement without a quote that code found in the paper |
| [Analyst](backend/app/agents/analyst.py) | What to read for a profile of the paper, and what is worth a note | Keep a note whose quote is not in the paper or lacks its numbers |
| [Comparison](backend/app/agents/comparer.py) | Which shared points and differences matter | Make a point that does not rest on notes of two papers |
| [Planning](backend/app/agents/planner.py) | Which numbers match your goal, the settings and the steps | Go on without your choice and your approval |
| [Coding](backend/app/agents/coder.py) | The code and tests, and how to repair them after an error in the sandbox | Run on the full data, or see the paper's number |
| [Critic](backend/app/agents/critic.py) | What to read in the code, log and paper, and which change to propose | Set the verdict, or try values just to get closer to the paper |

The supervisor, research agent, analyst and critic choose one tool at a time in a loop
([`loop.py`](backend/app/agents/loop.py), a LangGraph graph). Their tools only read, or hand work to
another agent. None has a shell, files or free access to the network: the supervisor can only have arXiv
searched for related papers, with at most six words. The planning agent is a LangGraph graph with fixed
steps that stops for your decisions, the coding agent is a write, check and repair loop, and the comparison is one
request on top of the profiles. Each step
appears in the app while the agent works.

## Limitations

- For small experiments only: supervised training on a CPU with NumPy, SciPy or scikit-learn.
- A stopped run can go on only if its code saved a checkpoint of at most 24 MB. Larger models start again,
  and so does the fastText example.
- One seed per run, so the variation between seeds is unknown.
- The AI can take a value from another experiment in the same paper. The plan shows other learning rates, batch
  sizes and epochs that the paper gives. Review each value before approving.
- Tests written by the same AI can share the mistakes of its code.
- For people who share one computer. Accounts keep their work apart, but the app is not made for a network.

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
for confidential papers. An agent sends about 4,000 to 7,000 tokens per step, and the free plan allows
8,000 a minute and 200,000 a day for each model. That is roughly 30 steps a day, or 8 to 10 questions, so
an agent often waits for a minute between two steps.

Then open http://127.0.0.1:5173 and create your account. The first one also gets everything that was made before
there were accounts. Later accounts are added on the account page. For a lost password, run this on the same computer:

```
uv run --project backend python scripts/reset_password.py <name>
```

Add `--check` to the second command to start everything, smoke
test it and stop.

To try the sandbox without an LLM, keep that running and, in a second terminal:

```
uv run --project backend python scripts/run_sample.py
```

The first run or code check also builds the sandbox image, which needs internet access.

While a run is going, its page shows the values that the code reports, CPU and memory use, and the log. The
code page links each step and setting of the plan to its place in the code, and the "Related" tab of a paper
searches arXiv for papers close to it.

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
uv run --project backend python evals/rag/answers.py       # the research agent, 4 to 5 days on Groq's free plan
uv run --project backend python evals/planning/extraction.py   # about 8 minutes
uv run --project backend python evals/rag/support.py evals/rag/answers-2026-12-29.json  # do quotes support the answers?
uv run --project backend python evals/agents/routing.py    # does the supervisor pick the right agent?
```

The questions, with the quotes that answer them, are in `evals/rag/questions.json`, and the expected
settings of five experiments in `evals/planning/labels.json`, and 27 goals with the agent they call for in
`evals/agents/goals.json`. The last command has no published score yet. Add `--save` to the first command to
publish its scores in `evals/results.json`. When the answers stop at a usage limit, `--more` continues
with the questions that are left, and `--split test` asks only those on held-out papers. To score the
saved answers again without an LLM:

```
uv run --project backend python evals/rag/answers.py --rescore evals/rag/answers-2026-12-29.json
```

## Documentation

- [Architecture](docs/architecture.md)
- [Data model](docs/data-model.md)
- [Threat model](docs/threat-model.md)
- Decisions: [initial stack](docs/decisions/0001-initial-stack.md),
  [agents that choose their own steps](docs/decisions/0002-agents-with-tools.md),
  [papers side by side](docs/decisions/0003-comparing-papers.md),
  [fair comparisons and continued runs](docs/decisions/0004-fair-comparison-and-checkpoints.md),
  [accounts](docs/decisions/0005-accounts.md)
- [Original blueprint](docs/PROJECT_BLUEPRINT.md)
