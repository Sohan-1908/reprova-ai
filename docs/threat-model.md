# Threat model

**Scope:** a few people who share one computer, each with an account. The servers and the database listen on
localhost only and use no HTTPS. Do not expose them to a network.

| Threat | Control | State |
|---|---|---|
| Generated code harms the host | Container: non-root, no network, read-only root, no capabilities, no privilege gain, default seccomp, CPU/memory/process/time limits, no writable host folder; code and data mounted read-only | Tested |
| Generated code reads secrets | No host environment, credentials or Docker socket in the container; proxy settings blanked | Tested |
| Generated code fills the disk | In-memory, size-limited `/output` and `/tmp`; log capped at 5 MB | Tested |
| A saved state (checkpoint) harms the host | It is a pickle, which can hold code. The host only stores and hashes it. It is opened in the sandbox alone, mounted read-only, and never listed or offered for download | Tested |
| A run continues from a state that the user did not approve | The approval names one hash over the approved code and data and the checkpoint. The checkpoint is hashed again just before the run | Tested |
| Malicious output files | Tar parsed as untrusted: plain files, safe names, count and size caps | Tested |
| Runaway container after a crash | Timer inside the container; lost runs are failed and cleaned up | Tested |
| A web request reaches Docker | Only the worker uses Docker; its socket is never mounted into a container | In place |
| Code or data changes after the approval | One hash covers both; the snapshot and the data files are re-hashed just before the run | Tested |
| Code runs that the user did not approve | Approval names the hash on the screen; edited code and code for a changed plan are refused. Before that, code only runs in the sandbox on a small part of the data | Tested |
| Generated code returns the paper's number instead of measuring it | The number is not given to the LLM or the code; the page warns if it appears in the code, and the verdict is then "inconclusive" | Tested |
| Generated code changes how it is run or judged | The LLM can only write three files; names and unit of the metric come from the plan | Tested |
| The tolerance is raised after seeing a result | The strictest tolerance that was in force when an earlier run showed a result counts | Tested |
| An LLM talks up a result | It cannot set the verdict; reasons that name no recorded fact are removed; the rest is labelled as guesses | Tested |
| The critic tunes the experiment until it matches | It can only propose a change that rests on lines of the code and on a quote or a recorded fact; a new value for a setting must be in the quote, and only an assumed setting can change; the coding agent never gets the paper's number; the next report names the earlier run and its result | Tested |
| A profile or comparison says something the papers do not | A note needs a quote that code found in the paper and that holds its numbers. A point needs notes of two papers and may only use their numbers. The rest is dropped and counted | Tested |
| An agent acts without the user | No agent has a tool to approve a plan, a change or a run. The approval of a change names the hash of the proposal on the screen | Tested |
| An agent never stops or uses up the AI limit | A fixed number of steps and questions; its job is never repeated | Tested |
| The code prints false progress values | The page only takes numbers, limits their count, and says that this is not the measured result. No verdict uses them | Tested |
| Someone opens or changes the work of another person | Every route except the health check, creating the first account and signing in needs a session. One function leads each item to the owner of its workspace, and anything else is "not found" | Tested on every route |
| Someone guesses a password | At least 10 characters, `scrypt`, 10 wrong tries per name in 15 minutes. An unknown name takes as long as a wrong password | Tested |
| A session is stolen | The cookie is `HttpOnly` and `SameSite=Strict`, and the database has only a hash of it. It ends after 30 days, on signing out, and everywhere else when the password changes | Tested |
| Another website, or another program's page on this computer, sends a request with the user's cookie | Browsers say where a request comes from; anything that changes data is refused unless it comes from the app itself | Tested |
| Text in a report breaks out of the downloaded file | Markdown and HTML signs are escaped; the browser only saves the file | Tested |
| A downloaded dataset was replaced | Fixed commit, size and SHA-256; other content is discarded | Tested |
| Uploaded data with hostile names or size | Text files only, safe names, count and size limits | Tested |
| Output of generated code attacks the browser | Logs shown as plain text; files only served as downloads | Tested |
| A plan is approved that the user did not see | Approval names the content hash on the screen; the server recomputes it, and any edit withdraws the approval | Tested |
| A plan claims something the paper does not say | Quote and numbers checked by code; the API refuses edited values that are marked as reported | Tested |
| Paper contains prompt injection | Paper text delimited as data; tools are fixed forms that only read this paper, or the papers of this workspace, code and log, or start work that waits for the user; no shell, files or free network access; quotes checked by code; answers shown as plain text | Tested with a real AI for questions and planning, before the agents chose their own steps; not repeated since |
| Malicious or huge PDF | Type, size and page limits; server-chosen file names; parsing in a separate process with a timeout | Tested |
| arXiv link used to reach other hosts | Accept arXiv IDs and build the URL ourselves; redirects only to arXiv over HTTPS | Tested |
| A website reaches the local API by pointing its name at this machine | Only `localhost` and `127.0.0.1` host names are accepted | Tested |
| Paper text sent to an LLM provider | Shown next to the question box; the question, title, outline and the passages the agent reads are sent, plus earlier turns for a follow-up. A goal is sent with the titles of all papers in the workspace and a line for each finished run. A question to the library sends passages of several papers, a profile sends the passages the analyst reads, and a comparison sends the notes on its papers. Planning sends the goal, title and more passages, which can be all of a short paper; another server can be set in `.env`. Writing code sends the plan and two rows of each data file, and the end of the log when a check fails. The critic sends the settings, limitations, both numbers, the code and the end of the log it reads | In place |
| Words of a private paper reach arXiv | Nothing is sent before the user asks for related papers, on the page or in a goal. Then at most six words go out, plus the arXiv numbers of up to 40 cited papers. On the page the user sees and can change the words first. In a goal the supervisor may choose them | Tested |
| A search result from arXiv attacks the page or the ranking | Read as data with size limits, shown as plain text, ranked by a local model. No LLM reads it | In place |
| LLM key leaks | Kept in `.env`, sent only to Groq, never logged or returned by the API | Tested |
| Search models are replaced upstream | Downloaded at a pinned revision as ONNX files, which hold no Python code | In place |

**Remaining risks**

- Accounts protect against other people in the app, not against whoever can read the database or the files in
  `storage/`. The first account belongs to whoever opens the app first.
- Someone on this computer can block another person's name for 15 minutes with wrong passwords.
- A hostile paper can waste an agent's steps, or steer what it searches for next.
- Code checks that a quote exists and holds the numbers of a note, not that the note follows from it. A point
  in a comparison can misread its notes. Both are shown with their sources.
- In a question to the library, a hostile paper can also push itself into an answer about other papers.
- The supervisor's own note is not checked against the paper. Its rules forbid facts in it.
- A quote with the right number can be about something else, so the critic's proposal can still be wrong.
  The user sees the quote before approving it.
- A hostile paper can still steer an answer by stating false things, and its quotes will be real.
  Quotes are shown so the reader can judge them.
- The steps of a plan are written by a model that has read the paper, and guide code generation. The
  user reviews them before approval, and the code only runs in the sandbox.
- The generated code runs in the same process as `main.py`, so hostile code can report false numbers
  or skip its tests. Code review before approval is the control for that.
- The search for the paper's number finds it only when written plainly in the code. A rounded number
  such as 90 is not searched for, because it often has another meaning.
- "The code never reads this setting" is a search for the name of the setting. Code can read a setting
  and ignore it, or follow it without reading it.
- Whether a comparison is fair is judged from names, counts and the plan. `main.py` counts the test examples
  that the code loaded, so hostile code can fake them, and code that skips examples later is not noticed.
- A hostile paper in a workspace could make the supervisor choose misleading words for an arXiv search. The
  six words would be visible afterwards on the paper's page.
- A user can delete an unwelcome run, and its tolerance and result are then forgotten.
- Two containers can run at once, a check and a run, each with its own limits.
- The PDF parser is separated from the worker process but not sandboxed: a flaw in the PDF library
  could run code as the current user. Keep PyMuPDF up to date.
- Containers share a kernel with their Docker VM and are not a perfect boundary. Review the
  isolation before letting anyone else submit code.
