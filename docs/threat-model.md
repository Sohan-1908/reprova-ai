# Threat model

**Scope:** a single user on their own machine. There is no login, so the servers and database
listen on localhost only. Do not expose them to a network.

| Threat | Control | State |
|---|---|---|
| Generated code harms the host | Container: non-root, no network, read-only root, no capabilities, no privilege gain, default seccomp, CPU/memory/process/time limits, no writable host folder | Tested |
| Generated code reads secrets | No host environment, credentials or Docker socket in the container; proxy settings blanked | Tested |
| Generated code fills the disk | In-memory, size-limited `/output` and `/tmp`; log capped at 5 MB | Tested |
| Malicious output files | Tar parsed as untrusted: plain files, safe names, count and size caps | Tested |
| Runaway container after a crash | Timer inside the container; lost runs are failed and cleaned up | Tested |
| A web request reaches Docker | Only the worker uses Docker; its socket is never mounted into a container | In place |
| Code changes before it runs | Snapshot re-hashed just before the run | Tested; approval binding in Milestones 4-5 |
| Paper contains prompt injection | Paper text delimited as data; fixed output schemas; paper text cannot select tools or approve anything | Milestones 3-4 |
| Malicious or huge PDF | Type, size and page limits; server-chosen file names; parsing in the worker with a timeout | Milestone 2 |
| arXiv link used to reach other hosts | Accept arXiv IDs and build the URL ourselves | Milestone 2 |
| Paper text sent to an LLM provider | Shown in the UI; local provider as an option | Milestone 3 |

**Remaining risks**

- Metrics are written by the experiment itself, so hostile code can report false numbers. Code review
  before approval is the control for that.
- Containers share a kernel with their Docker VM and are not a perfect boundary. Review the
  isolation before letting anyone else submit code.
