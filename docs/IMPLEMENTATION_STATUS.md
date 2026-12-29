# Implementation status

| Milestone | State | Done when |
|---|---|---|
| 0 Foundation | Done; CI not yet run | One command starts everything; tests pass |
| 1 Sandbox proof | Done | Metrics saved; network, timeout and memory limits proven by tests |
| 2 Ingestion | Next | Every chunk opens at its correct page |
| 3 RAG | Not started | Scores recorded for dense, hybrid and reranked search |
| 4 Planning | Not started | Every reported value has evidence; a restart keeps the workflow |
| 5 Generate and run | Not started | An approved plan runs end to end |
| 6 Report and polish | Not started | Full demo works without mocked steps |

## Works today

- `scripts/dev.py` starts the database, API, worker and frontend
- Create and list workspaces in the UI
- Durable job queue with retries and crash recovery
- Experiment plan schema with provenance rules, approval blockers and content hash
- Sandboxed experiment runs with recorded metrics, files, log and environment
  (`scripts/run_sample.py` runs a handwritten example)

## Known gaps

- The CI workflow has not been run: there is no GitHub remote yet
- Runs can only be started and cancelled from code or `run_sample.py`; the API and UI come in
  Milestone 5
- The sandbox image has NumPy, SciPy and scikit-learn only. Datasets are not mounted yet; the
  sample uses one bundled with scikit-learn
- Paper tables exist, but nothing writes to them until Milestone 2
- Old runs are never deleted from `storage/runs`
