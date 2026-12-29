# 0001: Initial stack

Date: 2026-12-29. Status: accepted.

| Decision | Reason |
|---|---|
| Postgres + pgvector, not Qdrant | One service for metadata, vectors, jobs and checkpoints |
| Separate worker with a Postgres job table | FastAPI background tasks are lost on restart |
| API and worker run on the host, only Postgres in Compose | Avoids giving a container control of Docker |
| Embedded Postgres (`pgserver`) as a development fallback | Work and tests don't depend on Docker. It runs an older pgvector, so CI tests the Compose image |
| Two LangGraph graphs | Q&A and reproduction have different lifetimes and approval needs |
| Groq behind an adapter for the runtime LLM | A 4 GB GPU only fits small local models. Free-tier limits still need checking |
| Tolerance fixed at plan approval | Prevents choosing it after seeing the result |
| Sandbox proven before RAG | It is the riskiest part |
| Vite 6, happy-dom and react-pdf 10 | Newer versions need a newer Node than 20.17 |
| No chunk overlap; 1,600 character limit | Fits the 512 token embedding model. Milestone 3 measures whether overlap helps |

**Demo experiment:** *Bag of Tricks for Efficient Text Classification* on AG News. Its settings and
target value must be read from the PDF, not from memory.
