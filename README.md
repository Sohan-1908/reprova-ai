# Reprova AI

Turns machine-learning papers into traceable, reviewable reproduction experiments: cited answers,
plans that separate reported facts from assumptions, approved sandboxed runs, and a comparison
with the paper's reported result.

**Status:** early development. Only the foundation exists so far; see
[implementation status](docs/IMPLEMENTATION_STATUS.md) for what works today.

## Run it

You need Python 3.11 or 3.12, [uv](https://docs.astral.sh/uv/) and Node 20.17+ (20.x).
Docker is optional for now: without it, an embedded Postgres is used.

```
npm ci --prefix frontend
uv run --project backend python scripts/dev.py
```

Then open http://127.0.0.1:5173. Add `--check` to the second command to start everything, smoke
test it and stop.

## Test it

```
cd backend
uv run pytest
uv run ruff check . ../scripts

cd ../frontend
npm test
npm run build
```

Backend tests use a throwaway embedded Postgres unless `TEST_DATABASE_URL` is set.

## Documentation

- [Architecture](docs/architecture.md)
- [Data model](docs/data-model.md)
- [Threat model](docs/threat-model.md)
- [Decisions](docs/decisions/0001-initial-stack.md)
- [Original blueprint](docs/PROJECT_BLUEPRINT.md)
