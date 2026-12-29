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
| `jobs` | Background work: status, attempts, lease and error |
| `experiment_runs` | Status, code hash, config, limits, environment, exit code and times |
| `run_metrics` | Name, value, unit and split. One value per name and split |
| `run_artifacts` | Name, size and hash of each file in `storage/runs/<id>/artifacts` |

The experiment plan is defined as a validated schema in `backend/app/schemas/experiment.py`. It
will be stored as versioned JSON once planning is built.

## Planned

| Milestone | Tables |
|---|---|
| 4 Planning | `paper_facts`, `reported_results`, `experiment_plans`, `approvals` |
| 5 Generation | `generated_projects`, and a link from each run to its approved project |

`users` waits until login is added after the MVP. Until then the app is for one local user.
