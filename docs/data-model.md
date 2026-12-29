# Data model

## Implemented

| Table | Holds |
|---|---|
| `workspaces` | A named research project |
| `papers` | Source, file path, content hash, parse status and metadata. A file is unique per workspace |
| `paper_sections` | Section tree with 1-based page ranges |
| `paper_chunks` | Text, section, pages, content type and a 384-dimension embedding |
| `jobs` | Background work: status, attempts, lease and error |

The experiment plan is defined as a validated schema in `backend/app/schemas/experiment.py`. It
will be stored as versioned JSON once planning is built.

## Planned

| Milestone | Tables |
|---|---|
| 1 Sandbox | `experiment_runs`, `run_metrics`, `run_artifacts` |
| 3 RAG | `conversations`, `messages`, `evidence_spans` |
| 4 Planning | `paper_facts`, `reported_results`, `experiment_plans`, `approvals` |
| 5 Generation | `generated_projects` |

`users` waits until login is added after the MVP. Until then the app is for one local user.
