from fastapi import FastAPI

from app.api import health, workspaces

app = FastAPI(title="Reprova AI")
app.include_router(health.router, prefix="/api")
app.include_router(workspaces.router, prefix="/api")
