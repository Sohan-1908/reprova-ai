from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import (
    agents,
    chat,
    datasets,
    evaluations,
    health,
    overview,
    papers,
    plans,
    projects,
    workspaces,
)

app = FastAPI(title="Reprova AI")
# There is no login, so refuse other host names: a hostile website could point one at this machine.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.include_router(health.router, prefix="/api")
app.include_router(overview.router, prefix="/api")
app.include_router(workspaces.router, prefix="/api")
app.include_router(papers.router, prefix="/api")
app.include_router(agents.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(plans.router, prefix="/api")
app.include_router(datasets.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(evaluations.router, prefix="/api")
