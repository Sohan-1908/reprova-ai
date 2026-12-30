"""Start the database, API, worker and frontend together.

    uv run --project backend python scripts/dev.py           run until Ctrl+C
    uv run --project backend python scripts/dev.py --check   start, smoke test, stop

Database: REPROVA_DATABASE_URL if set, else Docker Compose, else embedded Postgres.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VITE = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
sys.path.insert(0, str(BACKEND))

API_URL = "http://127.0.0.1:8000/api/health"
WEB_URL = "http://127.0.0.1:5173"


def docker_running() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def start_embedded(data_dir: Path):
    import pgserver

    data_dir.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(data_dir, cleanup_mode="stop")
    os.environ["REPROVA_DATABASE_URL"] = server.get_uri()
    return server


def start_database(check: bool):
    """Returns the embedded server to stop later, or None."""
    from app.core.config import Settings

    if check:
        print("database: temporary embedded Postgres")
        return start_embedded(Path(tempfile.mkdtemp(prefix="reprova-check-")))
    if "database_url" in Settings().model_fields_set:
        print("database: REPROVA_DATABASE_URL")
        return None
    if docker_running():
        print("database: Docker Compose")
        subprocess.run(["docker", "compose", "up", "-d", "--wait", "db"], cwd=ROOT, check=True)
        return None
    print(
        "database: embedded Postgres in storage/pgdata, because Docker is not running.\n"
        "  It is separate from the Docker database, so workspaces made with Docker are not shown.\n"
        "  Experiments cannot run. Start Docker Desktop and run this again to have both."
    )
    return start_embedded(ROOT / "storage" / "pgdata")


def reachable(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def wait_until(what: str, condition, processes: dict[str, subprocess.Popen], seconds: int = 30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for name, process in processes.items():
            if process.poll() is not None:
                raise SystemExit(f"{name} exited with code {process.returncode}")
        if condition():
            return
        time.sleep(0.3)
    raise SystemExit(f"timed out waiting for {what}")


def smoke_test_job(processes) -> None:
    from app.db.models import Job, JobStatus
    from app.db.session import get_sessionmaker
    from app.jobs.queue import enqueue

    with get_sessionmaker()() as db:
        job_id = enqueue(db, "ping").id
        db.commit()

    def finished() -> bool:
        with get_sessionmaker()() as db:
            return db.get(Job, job_id).status is JobStatus.SUCCEEDED

    wait_until("the worker to run a job", finished, processes)


def stop(processes: dict[str, subprocess.Popen]) -> None:
    """Stop only the processes started here, and their children."""
    running = []
    for process in processes.values():
        try:
            parent = psutil.Process(process.pid)
            running += [*parent.children(recursive=True), parent]
        except psutil.NoSuchProcess:
            pass
    for process in running:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(running, timeout=5)
    for process in alive:
        process.kill()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="smoke test, then exit")
    check = parser.parse_args().check

    if not VITE.exists():
        raise SystemExit("Frontend packages are missing. Run: npm ci --prefix frontend")
    for url in (API_URL, WEB_URL):
        if reachable(url):
            raise SystemExit(f"Something is already running at {url}")

    server = start_database(check)
    processes: dict[str, subprocess.Popen] = {}
    try:
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True
        )
        commands = {
            "api": ([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8000"], BACKEND),
            "worker": ([sys.executable, "-m", "app.jobs.worker"], BACKEND),
            "frontend": (["node", str(VITE)], FRONTEND),
        }
        for name, (command, cwd) in commands.items():
            processes[name] = subprocess.Popen(command, cwd=cwd)

        wait_until("the API", lambda: reachable(API_URL), processes)
        wait_until("the frontend", lambda: reachable(WEB_URL), processes)
        wait_until("the API proxy", lambda: reachable(f"{WEB_URL}/api/health"), processes)
        smoke_test_job(processes)
        if check:
            print("OK: database, API, worker, frontend and proxy all work")
            return
        print(f"\nReprova is running at {WEB_URL}  (API docs: http://127.0.0.1:8000/docs)\n")
        wait_until("shutdown", lambda: False, processes, seconds=10**9)
    except KeyboardInterrupt:
        print("stopping")
    finally:
        stop(processes)
        if server is not None:
            from app.db.session import get_engine

            get_engine().dispose()
            server.cleanup()
            if check:
                shutil.rmtree(server.pgdata, ignore_errors=True)


if __name__ == "__main__":
    main()
