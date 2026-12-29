# Data model

## Implemented

| Table | Holds |
|---|---|
| `workspaces` | A named research project |
| `papers` | Source, content hash, parse status and metadata. A file is unique per workspace |
| `paper_sections` | Section tree with 1-based page ranges |
| `paper_chunks` | Text, section, pages, page regions, content type and a 384-dimension embedding |
| `conversations` | A series of questions about one paper |
| `exchanges` | Question, how it was understood, checked statements with quotes, what was missing, passages used and model |
| `experiment_plans` | Goal, status, the plan as drafted and as edited (JSON), its content hash and suggestions |
| `reported_results` | Numbers in the paper that match a plan's goal; one is chosen as the target |
| `evidence` | Quote, page and section behind each value of a plan |
| `approvals` | Each decision on a plan, with the hash and a copy of what was decided on |
| `jobs` | Background work: status, attempts, lease and error |
| `experiment_runs` | Status, code hash, config, limits, environment, exit code and times |
| `run_metrics` | Name, value, unit and split. One value per name and split |
| `run_artifacts` | Name, size and hash of each file in `storage/runs/<id>/artifacts` |

A plan is JSON that always fits the schema in `backend/app/schemas/experiment.py`. Extracted facts are
part of it, so there is no separate table for them. Evidence keeps its quote and page if the paper is
processed again, but loses the link to the passage.

The `langgraph` schema holds workflow checkpoints. LangGraph creates and updates those tables itself,
so Alembic does not manage them. They are deleted with their plan.

## Planned

| Milestone | Tables |
|---|---|
| 5 Generation | `generated_projects`, and a link from each run to its approved project |

`users` waits until login is added after the MVP. Until then the app is for one local user.
