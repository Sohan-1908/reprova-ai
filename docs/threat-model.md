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
| Code changes before it runs | Snapshot re-hashed just before the run | Tested; approval of code in Milestone 5 |
| A plan is approved that the user did not see | Approval names the content hash on the screen; the server recomputes it, and any edit withdraws the approval | Tested |
| A plan claims something the paper does not say | Quote and numbers checked by code; the API refuses edited values that are marked as reported | Tested |
| Paper contains prompt injection | Paper text delimited as data; fixed output form; the model has no tools; quotes checked by code; answers shown as plain text | Tested for questions and planning |
| Malicious or huge PDF | Type, size and page limits; server-chosen file names; parsing in a separate process with a timeout | Tested |
| arXiv link used to reach other hosts | Accept arXiv IDs and build the URL ourselves; redirects only to arXiv over HTTPS | Tested |
| A website reaches the local API by pointing its name at this machine | Only `localhost` and `127.0.0.1` host names are accepted | Tested |
| Paper text sent to an LLM provider | Shown next to the question box; only the question, title and 6 passages are sent, plus earlier turns for a follow-up. Planning sends the goal, title and more passages, which can be all of a short paper; another server can be set in `.env` | In place |
| LLM key leaks | Kept in `.env`, sent only to Groq, never logged or returned by the API | Tested |
| Search models are replaced upstream | Downloaded at a pinned revision as ONNX files, which hold no Python code | In place |

**Remaining risks**

- A hostile paper can still steer an answer by stating false things, and its quotes will be real.
  Quotes are shown so the reader can judge them.
- The steps of a plan are written by a model that has read the paper, and will guide code
  generation. The user reviews them before approval, and the code only runs in the sandbox.
- Metrics are written by the experiment itself, so hostile code can report false numbers. Code review
  before approval is the control for that.
- The PDF parser is separated from the worker process but not sandboxed: a flaw in the PDF library
  could run code as the current user. Keep PyMuPDF up to date.
- Containers share a kernel with their Docker VM and are not a perfect boundary. Review the
  isolation before letting anyone else submit code.
