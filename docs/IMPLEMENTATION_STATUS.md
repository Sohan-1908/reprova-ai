# Implementation status

| Milestone | State | Done when |
|---|---|---|
| 0 Foundation | Built; Docker path and CI not yet run | One command starts everything; tests pass |
| 1 Sandbox proof | Next; needs Docker | Metrics saved; network, timeout and memory limits proven by tests |
| 2 Ingestion | Not started | Every chunk opens at its correct page |
| 3 RAG | Not started | Scores recorded for dense, hybrid and reranked search |
| 4 Planning | Not started | Every reported value has evidence; a restart keeps the workflow |
| 5 Generate and run | Not started | An approved plan runs end to end |
| 6 Report and polish | Not started | Full demo works without mocked steps |

## Works today

- `scripts/dev.py` starts the database, API, worker and frontend
- Create and list workspaces in the UI
- Durable job queue with retries and crash recovery (only a `ping` job exists)
- Experiment plan schema with provenance rules, approval blockers and content hash

## Known gaps

- `docker-compose.yml` has not been run: Docker was not installed on the development machine
- The CI workflow has not been run: there is no GitHub remote yet
- Paper tables exist, but nothing writes to them until Milestone 2
