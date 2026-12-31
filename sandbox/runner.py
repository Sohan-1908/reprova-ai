"""PID 1 inside the sandbox: run a script from /workspace, then send /output to the host.

The container has no writable host folder. Experiment output goes to stderr (the log), and
stdout carries one tar stream of the files in /output. The host treats both as untrusted.

SIGTERM from the host ends the script early. Its files are still sent, so that a stopped run can
be continued from its last checkpoint.
"""

import os
import signal
import subprocess
import sys
import tarfile

BACKSTOP_SECONDS = int(sys.argv[1])  # The host enforces the real limit; this covers its death.
SCRIPT = sys.argv[2]  # main.py for a run, check.py to test the code first


class Stopped(Exception):
    pass


def stop(*_) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Stopped


def main() -> int:
    code = 0
    try:
        signal.signal(signal.SIGTERM, stop)
        process = subprocess.Popen(
            [sys.executable, f"/workspace/{SCRIPT}"],
            stdin=subprocess.DEVNULL,
            stdout=sys.stderr.fileno(),
            cwd="/workspace",
        )
        code = process.wait(timeout=BACKSTOP_SECONDS)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    except subprocess.TimeoutExpired:
        code = 124
    except Stopped:
        code = code or 143
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        os.kill(-1, signal.SIGKILL)  # Nothing may keep changing /output while it is read.
    except ProcessLookupError:
        pass

    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for entry in os.scandir("/output"):
            if entry.is_file(follow_symlinks=False):
                archive.add(entry.path, arcname=entry.name, recursive=False)
    sys.stdout.buffer.flush()
    return code if code >= 0 else 128 - code


sys.exit(main())
