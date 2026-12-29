"""Run the handwritten sample experiment through the queue, worker and sandbox.

    uv run --project backend python scripts/run_sample.py

scripts/dev.py must already be running, with Docker as its database.
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.db.models import ExperimentRun, RunMetric, RunStatus  # noqa: E402
from app.db.session import get_sessionmaker  # noqa: E402
from app.experiments.service import create_run, request_cancel, run_dir  # noqa: E402
from app.schemas.experiment import ResourceLimits  # noqa: E402


def main() -> None:
    sessions = get_sessionmaker()
    with sessions() as db:
        run_id = create_run(
            db,
            "digits sample",
            ROOT / "sandbox" / "samples" / "digits",
            {"seed": 0, "test_size": 0.25, "max_iter": 1000},
            ResourceLimits(cpus=1, memory_mb=1024, timeout_seconds=120),
        ).id
        db.commit()
    print(f"run {run_id}")

    shown = None
    try:
        while True:
            with sessions() as db:
                run = db.get_one(ExperimentRun, run_id)
            if run.status != shown:
                print(f"status: {run.status}")
                shown = run.status
            if run.status not in (RunStatus.QUEUED, RunStatus.RUNNING):
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        with sessions() as db:
            request_cancel(db, run_id)
        raise SystemExit("cancelled") from None

    with sessions() as db:
        for metric in db.scalars(select(RunMetric).where(RunMetric.run_id == run_id)):
            print(f"  {metric.name} ({metric.split}): {metric.value:.4f} {metric.unit}")
    if run.error:
        print(f"error: {run.error}")
    print(f"files: {run_dir(run_id)}")
    if run.status is not RunStatus.COMPLETED:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
