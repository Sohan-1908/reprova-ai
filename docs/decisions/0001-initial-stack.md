# 0001: Initial stack

Date: 2026-12-29. Status: accepted, except for two rows marked below, which
[0002](0002-agents-with-tools.md) replaced.

| Decision | Reason |
|---|---|
| Postgres + pgvector, not Qdrant | One service for metadata, vectors, jobs and checkpoints |
| Separate worker with a Postgres job table | FastAPI background tasks are lost on restart |
| API and worker run on the host, only Postgres in Compose | Avoids giving a container control of Docker |
| Embedded Postgres (`pgserver`) as a development fallback | Work and tests don't depend on Docker. It runs an older pgvector, so CI tests the Compose image |
| Two LangGraph graphs (replaced) | Q&A and reproduction have different lifetimes and approval needs |
| Groq behind an adapter for the runtime LLM | A 4 GB GPU only fits small local models. Checked 2026-12-29: 100 requests a day and 8,000 tokens a minute per model |
| Tolerance fixed at plan approval | Prevents choosing it after seeing the result |
| Sandbox proven before RAG | It is the riskiest part |
| Vite 6, happy-dom and react-pdf 10 | Newer versions need a newer Node than 20.17 |
| No chunk overlap; 1,600 character limit | Fits the 512 token embedding model. Overlap did not improve search scores |
| ONNX Runtime for the search models, not PyTorch | A much smaller install for the same models on a CPU |
| BM25 in Python, not Postgres full-text search | A paper has a few hundred chunks, and Postgres ranking is not BM25 |
| Citations checked by exact quote, not by a second LLM | Free, repeatable and cannot be talked round |
| Q&A in the API, not the worker (replaced) | A long experiment in the worker must not block questions |
| The user chooses the target before settings are extracted | A paper describes several experiments, and settings only make sense for one |
| Unknown settings stay empty, with a suggestion beside them | A default that fills itself in is easily mistaken for a fact |
| LangGraph's checkpoints hold the place in the workflow, the app's tables hold decisions | The API can show and change plans without running the graph, and repeated jobs are harmless |
| Code generation is a stored state machine, not a third graph | Its state is one row that the user can edit, and every step can already be repeated |
| The LLM writes three files; settings, runner and metric output come from code | Values cannot be miscopied, and the metric always has the plan's name and unit |
| Data is fetched before the run and mounted, instead of giving the sandbox a network | The sandbox stays closed, and the data can be hashed |
| Runs get their own thread in the worker | A run can take an hour, and other jobs should not wait for it |
| The verdict comes from rules, and unread settings cap it at "partially reproduced" | A matching number does not show that the plan was followed |
| Published scores live in one committed file | The method and the limits stand next to every number |
| Conversations about one paper | Comparing papers comes after the MVP |

**Demo experiment:** *Bag of Tricks for Efficient Text Classification* on AG News. Its settings and
target value must be read from the PDF, not from memory.
