# Architecture

```text
React UI --/api--> FastAPI ----> PostgreSQL + pgvector <---- Worker ----> sandbox container
                                 data, vectors, jobs,        ingestion,
                                 agent steps                 agents, runs
```

- **API** validates requests, records approvals and enqueues jobs. It never runs generated code.
- **Worker** is a separate host process and the only component that talks to Docker.
- **PostgreSQL** is the only stateful service. PDFs and run artifacts go in `storage/`.

## Accounts

Every route needs a signed-in person, except the health check, creating the first account and signing in
([decision](decisions/0005-accounts.md)). `app/api/access.py` holds the rules in one place: `signed_in` reads the
cookie, and `find` returns an item only if its workspace belongs to that person. A test walks through all
routes, with nobody signed in and with a second person.

The worker does not know about people. It gets jobs that the API has already allowed.

## Job queue

`app/jobs/queue.py` keeps jobs in Postgres, so they survive restarts. A worker holds a job under a
lease that it renews while working. If the worker dies, the lease expires and the job is retried
until `max_attempts` is used up. The attempt number stops a stale worker from finishing a job that
has moved on. Delivery is at least once, so handlers must be safe to repeat. Experiment runs use
`max_attempts=1`, so they are never repeated.

## Experiment runs

`app/experiments/service.py` owns the lifecycle and `sandbox.py` owns the container.

1. `queue_run` writes the code and `config.json` to `storage/runs/<id>/code`, hashes that copy and
   queues a job.
2. The worker re-hashes the code and the data, and refuses to run if anything changed.
3. `main.py` runs in a fresh container, sees the data read-only in `/data`, and writes `metrics.json`, plus any other files, to
   `/output`. Its printed output goes to `log.txt`.
4. The container streams `/output` back as a tar. The host keeps only plain files with safe names,
   then validates the metrics.

`/output` is a 64 MB in-memory disk, not a host folder, so code can neither fill the host disk nor
leave links there. When a run is cancelled or reaches its time limit, `runner.py` gets a signal, ends the
script and has 15 seconds to hand over `/output` before the container is killed.

**While it runs:** the worker asks Docker for CPU and memory every few seconds and appends them to
`usage.jsonl`. The code can call `progress.report(epoch=1, loss=0.5)`, which prints a line to the log. The
page draws one chart per value from these lines, so there is no second channel to protect.

**Continuing:** `progress.save(state)` keeps a checkpoint of at most 24 MB. A run that was stopped or ran out of
time can be continued with one approval, as a new run with the same code, data and limits. It gets
the checkpoint read-only in `/checkpoint`, and `progress.resume()` returns the state. The host never opens it. The
report says that the run was continued. [Decision 0004](decisions/0004-fair-comparison-and-checkpoints.md)
gives the reasons.

Statuses are `queued`, `running`, `completed`, `failed`, `timed_out`, `out_of_memory` and
`cancelled`. `completed` means the code exited cleanly with valid metrics. It does **not** mean a
result was reproduced.

A run can take an hour and an agent often waits for a usage limit. So the worker has three threads: one
for runs, one for the supervisor, research agent, analyst, comparison and critic, and one for all other jobs. A page follows
a run by asking for the log from the last byte it has.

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

## Related papers

`app/retrieval/related.py` runs as a job, because arXiv often needs 10 seconds or more. It searches for papers that
contain all the words, and drops the last word while there are fewer than eight results. It also looks up
papers that this one cites by their arXiv number. The local embedding model sorts everything by how close
title and abstract are, and 12 are kept. The first words offered are those of the title that the abstract
repeats.

## Agents

`app/agents/` holds seven agents. Four of them choose their own steps and share one loop (`loop.py`), a
LangGraph graph:

```text
think: the model picks one tool and fills in its form -> act: code runs the tool -> think again, or end
```

| Agent | Tools | Most steps |
|---|---|---|
| Supervisor | ask one paper, ask the library, have a paper analysed, compare papers, find related papers, start a plan, send a run to the critic, finish | 5, with at most 3 questions, one of them to the library |
| Research | search the paper, read a section, read a table, answer. For the library: search all papers or some, answer | 7; library 8 |
| Analyst | the three reading tools, take notes | 8 |
| Critic | read a file of the code, read the log, the three reading tools, conclude | 7 |

- **The prompt is built anew for each step:** the task, the outline of the paper, the passages found so far
  and what each earlier step gave. Passages take at most about 3,500 tokens, because every step sends them
  again.
- **A tool can refuse.** The agent reads why and can try again. The last steps only offer the tool that
  hands in the result, so an agent always ends.
- **Steps are stored as they happen** in `agent_runs`. The page asks for them while the agent works.
- **An agent's work is one job that is never repeated** (`max_attempts=1`). After a crash it is marked as
  failed and the user starts it again.

- **Tokens are counted** for each piece of work (`metered` in `app/core/llm.py`). The Evaluation page shows
  how often each agent finished on this computer, with its steps, refusals, time and tokens. That says
  nothing about whether the results were right.

The planning and coding agents and the comparison have a fixed order of steps, described below. Their steps are shown in the
same way.

## Goals and the supervisor

The user writes a goal in a workspace. The supervisor sees the titles of the papers and one line for each
finished run, and picks the agent. It uses the small model, because choosing is easy and that model has
its own daily limit.

Starting a profile, a comparison, a search for related papers, a plan or a review ends the supervisor's work: the other agent goes on in its own job, and then
it is the user's turn. Answers appear under the goal with their quotes. The supervisor's own note may not
state facts about a paper; its rules say so, but code does not check it.

## Questions about a paper

The research agent (`research.py`) starts with a search or opens a section or table, and goes on until the
passages answer the question.

1. **Search** (`app/retrieval/search.py`): the 20 nearest chunks by embedding and the 20 best by BM25 are
   fused by rank. A cross-encoder reorders the top 20, and the best are kept.
2. **Answer:** statements, each with quotes from numbered passages, and what is missing. The agent may
   only say that there is no answer after looking in two different ways.
3. **Check** (`app/retrieval/quotes.py`): code, not a model, looks for each quote in the passage it names,
   ignoring case, spacing and character variants. Statements without a confirmed quote go back to the
   agent once and are then dropped. The user is told how many.

A confirmed quote proves the words are in the paper. It does not prove that the statement follows
from them, so the quote is always shown next to the statement.

A question takes 2 to 7 LLM calls. Before the research agent it was one search and normally one call, so an
answer is now slower and uses several times more tokens. `app/core/llm.py` waits for a limit to clear, up
to a set time, and reports anything longer. Any server with an OpenAI-style API and JSON schema output can
replace Groq. Only finished answers are stored.

## Questions about the whole library

The same agent and the same checks, with other tools: it searches the 20 newest papers of the workspace or
only some of them. At most two passages come from one paper while others still have some, so that a long
paper does not push out the others.
Every quote says which paper it is from. Sections and tables can only be opened in a question about one
paper. "Search inside the papers" on the library page uses the same search without an LLM.

## Profiles and comparisons

```text
paper -> analyst -> notes, each with quotes -> profile
profiles of 2 to 4 papers -> table side by side -> what they share, where they differ
```

**Profile** (`analyst.py`): notes on nine aspects, such as problem, method, data, training, results and
limitations. The analyst starts with the abstract and introduction, then chooses what to read. It takes
notes on the way, so that passages can leave the prompt again. Code refuses a note whose quote is not in the
paper or does not hold every number of the note. If a usage limit stops the analyst, the notes so far are
kept, unless there is already a full profile.

**Comparison** (`comparer.py`): a paper without a profile is read first. The table is the notes side by
side and needs no LLM. One request then looks for what the papers share and where they differ. Each point
must name notes from at least two papers and may only use numbers found in them. Code also refuses a point
that says "only" or "sole" if its notes and quotes do not. A second request then gets each point with only the
quotes of its notes, and a point that they do not fully support is left out. So a mistake in a note is less likely
to be carried on. The page says how many points were left out. An empty cell says "Not found", because the paper may still say it. A comparison
is a snapshot: a new profile does not change it.

[Decision 0003](decisions/0003-comparing-papers.md) gives the reasons.

## Planning a reproduction

`app/agents/planner.py` is a LangGraph graph with fixed steps. It runs in the worker and saves every
finished step to Postgres:

```text
find results -> [user chooses the target] -> extract facts -> draft plan -> [user approves]
```

1. **Find results:** the user describes a result in their own words. The LLM lists matching numbers
   from the paper, each with a quote.
2. **Choose:** the user picks one number as the target. Everything after this is about that number.
3. **Extract facts:** the LLM reads about 10,000 characters of the paper. They come from searches
   about the target and from passages that name many kinds of settings, because search alone misses
   tables of hyperparameters. The amount is counted in estimated tokens, because Groq's free plan
   refuses requests over 8,000. `REPROVA_LLM_REQUEST_TOKENS` raises it for another provider.
4. **Draft:** a second prompt proposes steps, risks, limits, and a value for each setting that was
   not found. Extraction must not use outside knowledge and planning has to, so they are separate.
5. **Approve:** the user edits the plan, then approves or rejects it.

**What counts as reported** (`app/planning/extract.py`) is decided by code. The quote must be in the
paper and must contain every number in the value. A value that fails is asked for once more and then
becomes *unknown*, with no value. A proposed value is stored next to the plan as a suggestion and
only enters it, as an assumption, when the user accepts it. For a table, code also reads the column
header above the number, and shows it only when the table's shape leaves no doubt.

**Other values in the paper** (`mentions.py`): a real quote does not prove that a value belongs to the chosen
result. LoRA has about ten tables of hyperparameters, and the AI read the wrong one. So code searches the whole
paper for learning rates, batch sizes and epochs, and the plan page shows where the paper gives another value than
the plan. It is a hint that does not block the approval: code cannot know which value is right. It knows the
usual ways of writing these three settings, in sentences and in table rows that start with the name.

**Edits** can change any choice, but the API refuses a value marked as reported that differs from
what was extracted, and refuses changes to the target number.

**Approval** covers one content hash. The browser sends the hash of the plan on the screen, so a plan
changed in another tab cannot be approved by accident. The approval keeps a copy of the plan. Any
later edit puts the plan back in review, and `is_approved` checks the hash again before acting.

**Restarts:** at a decision the graph stops and its job ends, so nothing has to keep running while
the user thinks. The decision is written to the tables and queues a job that continues from the last
checkpoint. Steps read decisions from the tables, not from the job, so a repeated job changes
nothing. After a crash or a usage limit, finished LLM calls are not made again.

One plan takes three or four LLM calls and about 15,000 tokens. On Groq's free plan that is about a
minute, mostly waiting, and 12 plans a day at most.

## From an approved plan to a run

```text
write code -> write tests -> check in the sandbox -> [user reviews and approves a run] -> run
                               ^        | failed
                               +-- fix -+
```

`app/experiments/projects.py` moves a project through these steps and stores each one before the next
starts, so a crash or a usage limit does not repeat finished LLM calls. It is a plain loop, not a
LangGraph graph: its whole state is one table row that the user can also edit.

**Data** (`datasets.py`): runs have no network, so the user first uploads text files or downloads an
entry of a short catalog, now only AG News. Catalog files come from a fixed commit and must match a
known hash. Nothing is downloaded before the user clicks.

**Who writes what** (`app/agents/coder.py`):

| Files | Written by |
|---|---|
| `data.py`, `model.py`, `tests.py` | The LLM, in two calls of at most 8,000 tokens each |
| `config.json`, `README.md`, `requirements.txt` | Code, from the approved plan. The README gives the page or the reason behind every setting |
| `main.py`, `check.py`, `progress.py` | Fixed templates in `sandbox/template`. `main.py` names the metric and writes it, and counts the examples |

The LLM gets the plan, its assumptions, the first two rows of each data file and the time allowed per
row. Neither it nor the code is given the number the paper reports, and the page warns if that number
appears in the code.

**Check:** `check.py` runs the tests and then the whole experiment on at most 1,000 evenly spaced rows
of each file. If it fails, or its time suggests that the full run would pass the time limit, the LLM
gets the end of the log and returns small text replacements, up to 3 times. It is told which repairs did not help
and which replacements did not fit the file. A stray bracket after the end of a file is removed by code. Settings the code never
reads go back to the AI as well, which must let them decide what the code does. One repair is kept for the case that this
breaks something. If a setting is still not read, the page shows it, and the user can ask for another try. Passing shows that
the code runs, not that it implements the method.

**From the plan to the code** (`checklist.py`): while writing, the LLM copies the first words of each step of the
plan and names the function for it. (Asked for the number of the step, it numbered its own functions.) Code looks it up in the files as they are now, and finds the settings by their names. The page links to
these lines, and says where none was found.

**Two approvals:** approving the plan allows writing and checking code. Each run on the full data needs
its own approval, which names one hash over all files and the data. Editing a file means a new check and
a new hash; the LLM never changes a file the user edited unless asked. Editing the plan makes its code
unusable. The run stores the approved hash, a copy of the code, the data hashes, the settings, the
limits and the environment.

A project takes 2 to 5 LLM calls and roughly 10,000 to 30,000 tokens.

## Verdict and report

When a run ends, the worker compares it with the paper and stores a report
(`app/experiments/report.py`). The verdict follows fixed rules, checked in this order:

| Verdict | When |
|---|---|
| Inconclusive | The run did not finish, did not record the metric of the plan, its code contains the number the paper reports, or it was not measured like the paper, such as on part of the test file |
| Not reproduced | The result is further from the paper than the tolerance, even if it is better |
| Partially reproduced | Within the tolerance, but the code never reads some settings of the plan, or the plan changed the dataset, split or protocol that was found in the paper |
| Reproduced under the stated conditions | Within the tolerance, and none of the above |

- **The plan as approved counts.** The rules read the copy kept with the approval and the code that
  ran, so later edits to either change nothing.
- **Is the comparison fair?** (`fairness.py`) The report compares metric, dataset, split, protocol, the data
  used and the number of test examples with the paper. Each is the same, not confirmed, changed or different.
  "Not confirmed" is common, because papers leave things out. It is shown but does not lower the verdict.
- **The tolerance cannot be raised afterwards.** If a plan is approved after an earlier run of the same
  paper had shown a result for the same number, the strictest tolerance from before counts, and the
  report says so.
- **Assumptions do not lower the verdict.** They are listed as its conditions, before the values that
  come from the paper with their quotes.
- **Other runs are listed.** The report names every other run for the same number, so that a lucky one
  does not stand alone. A run the user deleted is gone from there too.

The report can be downloaded as Markdown or printed to PDF from the browser.

## The critic and the next run

After a run with a measured result, the user can ask the critic (`critic.py`), directly or through a goal.
It gets the two numbers and a numbered list of recorded facts, and decides which files, log and parts of
the paper to read. It gives up to four possible reasons and at most one change.

- **Reasons** must name a recorded fact, or code removes them. They are shown as guesses, each with its
  facts and a way to check it.
- **A change must correct a mismatch, not chase the number.** Code refuses it otherwise:

| Kind | Accepted only if |
|---|---|
| Code | The lines to change are really in the code, and it names a quote from the paper or a fact that the code does not follow |
| Setting | The plan marked the value as assumed, and a quote from the paper contains the new number |

- A setting of the plan may not be changed by writing its value into the code.
- The paper's number is removed from the instruction that the coding agent gets.
- Nothing from the critic can reach the verdict.

```text
run -> critic -> [user approves the change] -> new code, checked in the sandbox -> [user approves the run]
```

The user's approval names the hash of the proposal on the screen. For a setting, the plan is changed and
approved with exactly that value, and the code stays the same. For the code, the coding agent makes the
change in the files that ran. In both cases the new code starts as a new project and shows what changed.
The later report says that the code was changed after an earlier run, and what that run had measured.

## Start page

`GET /overview` collects what waits for the user: a number to choose, a plan to approve, checked code that
never ran, and a change proposed by the critic. It is worked out from the tables on each request, so nothing
has to be marked as done. It also lists the papers added last.

## Evaluation results

`evals/results.json` holds the published scores with their method and limits. The search and answer
scripts write their own scores into it (`--save`); the others are copied by hand and marked so. The API
serves the file, and the Evaluation page shows it.
