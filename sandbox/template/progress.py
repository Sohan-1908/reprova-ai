"""Progress and checkpoints of a run. This file comes from Reprova; the AI did not write it.

state = progress.resume()             None at the start, or what a stopped run saved last
progress.report(epoch=1, loss=0.52)   one point of each curve on the page of the run
progress.save({"epoch": 1, ...})      what is needed to go on from here
"""

import os
import pickle
from pathlib import Path

CHECKPOINT = "checkpoint.pkl"
OUTPUT = Path("/output")
EARLIER = Path("/checkpoint")
MAX_BYTES = 24 * 1024 * 1024  # /output has 64 MB, and holds two checkpoints while one is replaced

_too_large = False


def report(**values: float) -> None:
    """The first value counts the steps, such as epoch=3. The others are plotted against it."""
    print(
        "[progress]", *(f"{name}={float(value):.6g}" for name, value in values.items()), flush=True
    )


class _Limited:
    """A file that refuses to grow past the limit."""

    def __init__(self, file):
        self.file, self.size = file, 0

    def write(self, data) -> int:
        self.size += memoryview(data).nbytes
        if self.size > MAX_BYTES:
            raise OverflowError
        return self.file.write(data)


def save(state) -> None:
    """Keep the state for a later run. A state that is too large is skipped, and the log says so."""
    global _too_large
    if _too_large or not OUTPUT.is_dir():
        return
    part = OUTPUT / "checkpoint.part"
    try:
        with open(part, "wb") as file:
            pickle.dump(state, _Limited(file), protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(part, OUTPUT / CHECKPOINT)
    except (OverflowError, OSError):
        _too_large = True
        part.unlink(missing_ok=True)
        (OUTPUT / CHECKPOINT).unlink(missing_ok=True)
        print(
            "The checkpoint is too large, so this run cannot be continued if it stops.", flush=True
        )


def resume():
    """What the stopped run saved, or None. Only this sandbox ever opens the file."""
    path = EARLIER / CHECKPOINT
    if not path.is_file():
        return None
    with open(path, "rb") as file:
        state = pickle.load(file)
    print("continuing from the checkpoint of the earlier run", flush=True)
    return state


def finished() -> None:
    """A finished run needs no checkpoint."""
    (OUTPUT / CHECKPOINT).unlink(missing_ok=True)
