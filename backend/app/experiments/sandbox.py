"""Runs untrusted code in a locked-down container. Only the worker may use this module.

The container gets no network, no host environment and no writable host folder. Code and data are
mounted read-only, and results come back as a size-capped tar stream (see sandbox/runner.py).
"""

import hashlib
import io
import json
import logging
import math
import re
import subprocess
import tarfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import IO, Any

from app.core.config import REPO_ROOT
from app.schemas.experiment import ResourceLimits

log = logging.getLogger("reprova.sandbox")

IMAGE_DIR = REPO_ROOT / "sandbox"
IMAGE_FILES = ("Dockerfile", "requirements.txt", "runner.py")
MB = 1024 * 1024
OUTPUT_MB = 64
MAX_OUTPUT_FILES = 100
MAX_LOG_BYTES = 5 * MB
BACKSTOP_GRACE_SECONDS = 30
STOP_GRACE_SECONDS = 15  # for a stopped container to hand over its files
USAGE_SECONDS = 3  # between two measurements, each of which takes one or two itself
SAFE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,98}[A-Za-z0-9_-]|[A-Za-z0-9_]")
WINDOWS_DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)


class SandboxError(Exception):
    """The sandbox itself failed, as opposed to the experiment."""


class Outcome(StrEnum):
    EXITED = "exited"
    TIMED_OUT = "timed_out"
    OUT_OF_MEMORY = "out_of_memory"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class SandboxResult:
    outcome: Outcome
    exit_code: int
    files: dict[str, bytes]


@dataclass(frozen=True)
class Usage:
    seconds: float  # since the start
    cpus: float
    memory_mb: float


UNITS = {
    "B": 1,
    **{f"{p}B": 1000**n for n, p in enumerate("KMGT", start=1)},
    **{f"{p}iB": 1024**n for n, p in enumerate("KMGT", start=1)},
}


def _docker(*args: str, timeout: float = 60) -> str:
    try:
        result = subprocess.run(
            ["docker", *args], capture_output=True, text=True, encoding="utf-8", timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SandboxError(f"Docker is not available: {exc}") from exc
    if result.returncode != 0:
        raise SandboxError(f"docker {args[0]} failed: {result.stderr.strip()[-2000:]}")
    return result.stdout.strip()


def ensure_image() -> str:
    """Build the image if its inputs changed, and return its tag."""
    digest = hashlib.sha256()
    for name in IMAGE_FILES:
        digest.update((IMAGE_DIR / name).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    tag = f"reprova-sandbox:{digest.hexdigest()[:16]}"
    if not _docker("image", "ls", "--quiet", tag):
        log.info("building sandbox image %s", tag)
        _docker("build", "--quiet", "--tag", tag, str(IMAGE_DIR), timeout=1200)
    return tag


def package_versions() -> dict[str, str]:
    text = (IMAGE_DIR / "requirements.txt").read_text()
    return dict(re.findall(r"^([A-Za-z0-9._-]+)==([^\s\\]+)", text, re.M))


def describe_environment(image: str) -> dict[str, Any]:
    info = json.loads(_docker("info", "--format", "{{json .}}"))
    return {
        "image": image,
        "image_id": _docker("image", "inspect", "--format", "{{.Id}}", image),
        "packages": package_versions(),
        "docker": info["ServerVersion"],
        "kernel": info["KernelVersion"],
        "architecture": info["Architecture"],
        "host_cpus": info["NCPU"],
        "host_memory_bytes": info["MemTotal"],
    }


def container_name(run_id: str) -> str:
    return f"reprova-run-{run_id}"


def remove_container(run_id: str) -> None:
    """Stop and delete a run's container. Succeeds if there is none."""
    _docker("rm", "--force", "--volumes", container_name(run_id))


def _mount(folder: Path, target: str) -> str:
    source = str(folder.resolve())
    if "," in source or '"' in source:
        raise SandboxError("The storage path cannot contain a comma or a quote")
    return f"--mount=type=bind,source={source},target={target},readonly"


def _create_args(
    run_id: str,
    image: str,
    code_dir: Path,
    limits: ResourceLimits,
    data_dir: Path | None,
    script: str,
    checkpoint_dir: Path | None = None,
) -> list[str]:
    memory = f"{limits.memory_mb}m"
    tmpfs = "rw,noexec,nosuid,nodev"
    args = [
        "create",
        f"--name={container_name(run_id)}",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user=10001:10001",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--ulimit=nofile=1024:1024",
        "--ulimit=core=0",
        f"--cpus={limits.cpus}",
        f"--memory={memory}",
        f"--memory-swap={memory}",  # equal to memory means no swap
        f"--tmpfs=/tmp:{tmpfs},size=256m",
        f"--tmpfs=/output:{tmpfs},size={OUTPUT_MB}m,uid=10001,gid=10001,mode=0700",
        _mount(code_dir, "/workspace"),
        "--log-driver=none",  # the host keeps its own capped log
        f"--env=OMP_NUM_THREADS={math.ceil(limits.cpus)}",
    ]
    if data_dir is not None:
        args.append(_mount(data_dir, "/data"))
    if checkpoint_dir is not None:
        args.append(_mount(checkpoint_dir, "/checkpoint"))
    # Docker copies proxy settings, which may hold credentials, from the user's client config.
    for name in ("http_proxy", "https_proxy", "ftp_proxy", "no_proxy", "all_proxy"):
        args += [f"--env={name}=", f"--env={name.upper()}="]
    return [*args, image, str(limits.timeout_seconds + BACKSTOP_GRACE_SECONDS), script]


def _drain(stream: IO[bytes], sink: IO[bytes], limit: int, overflow: bytes = b"") -> None:
    """Copy up to `limit` bytes, then keep reading so the writer never blocks."""
    written = 0
    while chunk := stream.read1(65536):
        if written < limit:
            kept = chunk[: limit - written]
            sink.write(kept)
            written += len(kept)
            if written == limit:
                sink.write(overflow)
            sink.flush()


def read_output(data: bytes) -> dict[str, bytes]:
    """Parse the untrusted tar, keeping only plain files with harmless names."""
    files: dict[str, bytes] = {}
    seen: set[str] = set()
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r|") as archive:
            for member in archive:
                if (
                    not member.isreg()
                    or member.issparse()
                    or not SAFE_NAME.fullmatch(member.name)
                    or WINDOWS_DEVICE.fullmatch(member.name)
                    or member.name.lower() in seen
                ):
                    log.warning("ignored output file %r", member.name[:200])
                    continue
                total += member.size
                if total > OUTPUT_MB * MB or len(files) >= MAX_OUTPUT_FILES:
                    raise SandboxError("The experiment produced too much output")
                content = archive.extractfile(member)
                files[member.name] = content.read() if content else b""
                seen.add(member.name.lower())
    except (tarfile.TarError, EOFError, ValueError) as exc:
        raise SandboxError(f"The experiment output is unreadable: {exc}") from exc
    return files


def run_sandboxed(
    run_id: str,
    image: str,
    code_dir: Path,
    limits: ResourceLimits,
    log_path: Path,
    is_cancelled: Callable[[], bool] = lambda: False,
    *,
    data_dir: Path | None = None,
    checkpoint_dir: Path | None = None,
    script: str = "main.py",
    on_usage: Callable[[Usage], None] | None = None,
) -> SandboxResult:
    """Run `script` from `code_dir`, which sees `data_dir` as /data.

    `on_usage` gets what the container uses every few seconds, from another thread.
    """
    name = container_name(run_id)
    try:
        _docker(*_create_args(run_id, image, code_dir, limits, data_dir, script, checkpoint_dir))
        return _run_created(name, limits, log_path, is_cancelled, on_usage)
    finally:
        try:
            remove_container(run_id)
        except SandboxError:
            log.exception("could not remove container %s", name)


def read_usage(line: str) -> tuple[float, float]:
    """CPUs in use and MB of memory, from `docker stats --format json`."""
    found = json.loads(line)
    amount = re.fullmatch(r"([\d.]+)\s*([KMGT]?i?B)", found["MemUsage"].split("/")[0].strip())
    if amount is None:
        raise ValueError("unknown amount of memory")
    return float(found["CPUPerc"].rstrip("%")) / 100, float(amount[1]) * UNITS[amount[2]] / MB


def _watch(name: str, on_usage: Callable[[Usage], None], ended: threading.Event) -> None:
    """Measure until the container ends. A problem here must not touch the run."""
    started = time.monotonic()
    while not ended.wait(USAGE_SECONDS if time.monotonic() - started > USAGE_SECONDS else 0.5):
        try:
            line = _docker("stats", "--no-stream", "--format", "{{json .}}", name, timeout=10)
            cpus, memory = read_usage(line)
            if memory > 0:  # it has just ended, or not started yet
                on_usage(Usage(round(time.monotonic() - started, 1), cpus, memory))
        except (SandboxError, ValueError, KeyError, OSError):
            log.debug("could not measure %s", name)


def _run_created(
    name: str,
    limits: ResourceLimits,
    log_path: Path,
    is_cancelled: Callable[[], bool],
    on_usage: Callable[[Usage], None] | None = None,
) -> SandboxResult:
    stopped: Outcome | None = None
    output = io.BytesIO()
    with (
        open(log_path, "wb") as log_file,
        subprocess.Popen(
            ["docker", "start", "--attach", name],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process,
    ):
        deadline = time.monotonic() + limits.timeout_seconds
        readers = [
            # Room for tar headers; anything past the cap makes the archive unreadable.
            threading.Thread(target=_drain, args=(process.stdout, output, (OUTPUT_MB + 8) * MB)),
            threading.Thread(
                target=_drain,
                args=(process.stderr, log_file, MAX_LOG_BYTES, b"\n[log truncated]\n"),
            ),
        ]
        ended = threading.Event()
        if on_usage is not None:
            readers.append(threading.Thread(target=_watch, args=(name, on_usage, ended)))
        for reader in readers:
            reader.start()
        try:
            while stopped is None:
                try:
                    process.wait(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() >= deadline:
                    stopped = Outcome.TIMED_OUT
                elif is_cancelled():
                    stopped = Outcome.CANCELLED
            if stopped is not None:
                _end_early(name, process)
        finally:
            ended.set()
            if process.poll() is None:
                try:
                    _docker("kill", name)
                except SandboxError:
                    log.warning("could not kill %s; it may have just exited", name)
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
            for reader in readers:
                reader.join()

    state = json.loads(_docker("inspect", "--format", "{{json .State}}", name))
    if state["Error"]:
        raise SandboxError(f"The container could not start: {state['Error']}")
    exit_code = state["ExitCode"]
    if stopped is not None:
        return SandboxResult(stopped, exit_code, _saved(output))
    if state["OOMKilled"] and exit_code != 0:
        return SandboxResult(Outcome.OUT_OF_MEMORY, exit_code, _saved(output))
    return SandboxResult(Outcome.EXITED, exit_code, read_output(output.getvalue()))


def _end_early(name: str, process: subprocess.Popen) -> None:
    """Ask the container to stop its script and hand over its files. It is killed if it does not."""
    try:
        _docker("kill", "--signal=TERM", name)
        process.wait(timeout=STOP_GRACE_SECONDS)
    except (SandboxError, subprocess.TimeoutExpired):
        log.info("%s did not stop by itself", name)


def _saved(output: io.BytesIO) -> dict[str, bytes]:
    """The files of a run that did not end by itself, if they arrived whole."""
    try:
        return read_output(output.getvalue()) if output.getvalue() else {}
    except SandboxError:
        return {}
