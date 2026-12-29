# Threat model

**Scope:** a single user on their own machine. There is no login, so the servers and database
listen on localhost only. Do not expose them to a network.

| Threat | Control | State |
|---|---|---|
| Generated code harms the host | Container: non-root, no network, read-only root, dropped capabilities, CPU/memory/process/time limits, only the run folder writable | Milestone 1 |
| Generated code reads secrets | Pass no host environment, credentials or personal folders to the container | Milestone 1 |
| A web request reaches Docker | Only the worker uses Docker; its socket is never mounted into a container | Design in place |
| Code changes after approval | Approval tied to a content hash, checked again just before the run | Hash done; check in Milestones 4-5 |
| Paper contains prompt injection | Paper text delimited as data; fixed output schemas; paper text cannot select tools or approve anything | Milestones 3-4 |
| Malicious or huge PDF | Type, size and page limits; server-chosen file names; parsing in the worker with a timeout | Milestone 2 |
| arXiv link used to reach other hosts | Accept arXiv IDs and build the URL ourselves | Milestone 2 |
| Paper text sent to an LLM provider | Shown in the UI; local provider as an option | Milestone 3 |

**Remaining risk:** containers share a kernel with their Docker VM and are not a perfect boundary.
Review the isolation before letting anyone else submit code.
