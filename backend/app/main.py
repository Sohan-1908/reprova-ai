from fastapi import Depends, FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import (
    account,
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
from app.api.access import refuse_other_sites, signed_in

app = FastAPI(title="Reprova AI", dependencies=[Depends(refuse_other_sites)])
# A hostile website could point its own name at this machine, so refuse other host names.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.include_router(health.router, prefix="/api")
app.include_router(account.router, prefix="/api")
for part in (
    overview,
    workspaces,
    papers,
    agents,
    chat,
    plans,
    datasets,
    projects,
    evaluations,
):
    app.include_router(part.router, prefix="/api", dependencies=[Depends(signed_in)])
