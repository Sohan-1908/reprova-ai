# Data model

## Implemented

| Table | Holds |
|---|---|
| `users` | Name and password hash |
| `user_sessions` | Hash of the token in a browser's cookie, its user and when it ends |
| `workspaces` | A named research project and its owner |
| `papers` | Source, content hash, parse status, metadata and the user's tags. A file is unique per workspace |
| `paper_sections` | Section tree with 1-based page ranges |
| `paper_chunks` | Text, section, pages, page regions, content type and a 384-dimension embedding |
| `paper_profiles` | The analyst's notes on a paper: aspect, text and checked quotes, with its steps and model. At most one per paper |
| `related_searches` | The latest search on arXiv for a paper: the words, status, error and the papers found. At most one per paper |
| `comparisons` | Two to four papers side by side: a copy of their notes, the points drawn from them, how many points were left out, and what the user wanted to know |
| `conversations` | A series of questions about one paper, or a question to a whole workspace. A check allows only one of the two |
| `exchanges` | Question, first search, checked statements with quotes, what was missing, passages used, the agent's steps and model |
| `agent_runs` | Work of the supervisor, research agent, analyst, comparison or critic: goal, status, steps as they happen, tokens used, result and error |
| `experiment_plans` | Goal, status, the plan as drafted and as edited (JSON), its content hash, suggestions and the agent's steps |
| `reported_results` | Numbers in the paper that match a plan's goal; one is chosen as the target |
| `evidence` | Quote, page and section behind each value of a plan |
| `approvals` | Each decision on a plan, with the hash and a copy of what was decided on |
| `datasets` | Uploaded or downloaded data, with an owner if it was uploaded: file names, sizes, rows and hashes. Files are in `storage/datasets/<id>` |
| `generated_projects` | Code for one plan and dataset: all files, the plan hash it was written for, the AI's own choices, the function it named for each step, the files the user edited, the last check, the agent's steps, and the critic's change and earlier run it started from, if any |
| `jobs` | Background work: status, attempts, lease and error |
| `experiment_runs` | Project, approved hash, code hash, data hashes, config, limits, environment, status, exit code and times, and the earlier run it continued, if any. Use of CPU and memory is in `storage/runs/<id>/usage.jsonl` |
| `run_reports` | Verdict and full report of an ended run (JSON), and the critic's reasons and proposed change, if asked |
| `run_metrics` | Name, value, unit and split. One value per name and split |
| `run_artifacts` | Name, size and hash of each file in `storage/runs/<id>/artifacts` |

A plan is JSON that always fits the schema in `backend/app/schemas/experiment.py`. Extracted facts are
part of it, so there is no separate table for them. Evidence keeps its quote and page if the paper is
processed again, but loses the link to the passage.

The `langgraph` schema holds workflow checkpoints. LangGraph creates and updates those tables itself,
so Alembic does not manage them. They are deleted with their plan.

A report is a snapshot: it repeats the settings, quotes and hashes it is based on, so it stays the same
when the plan or code changes later.

A run is itself the record of its approval: it exists only because the user approved the code and data
with the hash it stores. Deleting a plan or project deletes its runs and their files. A dataset cannot
be deleted while code refers to it.

Deleting a paper also deletes its profile, every comparison that it is part of, and every answer to a
question about the whole library that quotes it.

Only workspaces and uploaded data have an owner. Papers, plans, code, runs and agent work belong to the owner
of their workspace. An owner is empty only until the first account is made, which then gets everything that is
there, and for downloaded data, which everyone may use. The handwritten sample run has no workspace.
