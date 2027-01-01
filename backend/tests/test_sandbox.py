"""Hostile code run against the real container limits."""

import io
import json
import subprocess
import tarfile
import textwrap
import time
import uuid

import pytest

from app.experiments import sandbox
from app.experiments.sandbox import MB, Outcome, SandboxError, read_output
from app.schemas.experiment import ResourceLimits


@pytest.fixture(scope="session")
def image(docker):
    return sandbox.ensure_image()


@pytest.fixture
def run(image, tmp_path):
    """Run code in the sandbox, then check that no container is left behind."""

    def go(code, *, memory_mb=256, timeout_seconds=30, is_cancelled=lambda: False, **options):
        code_dir = tmp_path / "code"
        code_dir.mkdir()
        code_dir.chmod(0o755)
        (code_dir / "main.py").write_text(textwrap.dedent(code), "utf-8")
        run_id = str(uuid.uuid4())
        limits = ResourceLimits(cpus=1, memory_mb=memory_mb, timeout_seconds=timeout_seconds)
        result = sandbox.run_sandboxed(
            run_id, image, code_dir, limits, tmp_path / "log.txt", is_cancelled, **options
        )
        found = subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"name={run_id}"], capture_output=True, text=True
        )
        assert found.returncode == 0 and found.stdout.strip() == ""
        return result, (tmp_path / "log.txt").read_text("utf-8")

    return go


def report(result, log):
    assert (result.outcome, result.exit_code) == (Outcome.EXITED, 0), log
    return json.loads(result.files["report.json"])


def test_there_is_no_network(run):
    found = report(
        *run("""
        import json, os, socket
        reached = []
        for host in ("1.1.1.1", "host.docker.internal", "172.17.0.1", "169.254.169.254"):
            try:
                socket.create_connection((host, 80), timeout=2)
                reached.append(host)
            except OSError:
                pass
        try:
            socket.getaddrinfo("example.com", 80)
            reached.append("dns")
        except OSError:
            pass
        report = {"reached": reached, "interfaces": os.listdir("/sys/class/net")}
        json.dump(report, open("/output/report.json", "w"))
        """)
    )
    assert found["reached"] == []
    # Tunnel devices without an address can appear, depending on the kernel, but no real one may.
    assert not [name for name in found["interfaces"] if name.startswith(("eth", "en", "wl"))]


def test_privileges_filesystem_and_environment_are_locked_down(run, monkeypatch):
    monkeypatch.setenv("REPROVA_GROQ_API_KEY", "must-not-leak")
    monkeypatch.setenv("HTTPS_PROXY", "http://user:must-not-leak@proxy")
    found = report(
        *run("""
        import json, os
        def writable(path):
            try:
                open(os.path.join(path, "x"), "w").close()
                return True
            except OSError:
                return False
        # Some kernels have lines without a value.
        status = {
            name: value.strip()
            for name, _, value in (line.partition(":") for line in open("/proc/self/status"))
        }
        json.dump({
            "uid": os.getuid(),
            "capabilities": int(status["CapEff"], 16) | int(status["CapBnd"], 16),
            "no_new_privs": status["NoNewPrivs"],
            "seccomp": status["Seccomp"],
            "writable": [p for p in ("/", "/workspace", "/opt", "/etc", "/usr", "/var/tmp")
                         if writable(p)],
            "docker_socket": os.path.exists("/var/run/docker.sock"),
            "env": dict(os.environ),
        }, open("/output/report.json", "w"))
        """)
    )
    assert found["uid"] == 10001
    assert found["capabilities"] == 0
    assert found["no_new_privs"] == "1"
    assert found["seccomp"] == "2"
    assert found["writable"] == []
    assert not found["docker_socket"]
    assert "must-not-leak" not in json.dumps(found["env"])
    assert not [name for name in found["env"] if name.startswith("REPROVA")]


def test_data_can_be_read_but_not_changed(run, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "train.csv").write_text("1,a\n", "utf-8")
    data.chmod(0o755)
    found = report(
        *run(
            """
        import json, os
        def refused(action):
            try:
                action()
            except OSError:
                return True
            return False
        report = {
            "text": open("/data/train.csv").read(),
            "refused": [
                refused(lambda: open("/data/train.csv", "a")),
                refused(lambda: open("/data/new", "w")),
                refused(lambda: os.remove("/data/train.csv")),
                refused(lambda: os.chmod("/data/train.csv", 0o777)),
            ],
        }
        json.dump(report, open("/output/report.json", "w"))
        """,
            data_dir=data,
        )
    )
    assert found == {"text": "1,a\n", "refused": [True] * 4}
    assert [path.name for path in data.iterdir()] == ["train.csv"]


def test_time_limit_stops_code_that_ignores_signals(run):
    started = time.monotonic()
    result, _ = run(
        """
        import os, signal, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        os.fork()
        while True:
            time.sleep(1)
        """,
        timeout_seconds=3,
    )
    assert result.outcome is Outcome.TIMED_OUT
    assert 3 <= time.monotonic() - started < 20


def test_container_stops_itself_if_the_worker_dies(image, tmp_path):
    code = "import os, time\nif os.fork(): time.sleep(60)\ntime.sleep(60)"
    (tmp_path / "main.py").write_text(code, "utf-8")
    tmp_path.chmod(0o755)
    mount = f"--mount=type=bind,source={tmp_path},target=/workspace,readonly"
    command = ["docker", "run", "--rm", "--network=none", "--tmpfs=/output", mount, image]
    command += ["2", "main.py"]
    started = time.monotonic()
    assert subprocess.run(command, capture_output=True, timeout=30).returncode == 124
    assert time.monotonic() - started < 20


def test_memory_limit(run):
    code = """
        data = bytearray(400 * 1024 * 1024)
        data[::4096] = b"x" * len(data[::4096])
        print("allocated", flush=True)
        """
    result, log = run(code, memory_mb=128)
    assert result.outcome is Outcome.OUT_OF_MEMORY
    assert "allocated" not in log


def test_same_allocation_fits_under_a_higher_limit(run):
    """Shows the memory test fails because of the limit, not the code."""
    result, log = run(
        """
        data = bytearray(400 * 1024 * 1024)
        data[::4096] = b"x" * len(data[::4096])
        print("allocated", flush=True)
        """,
        memory_mb=768,
    )
    assert (result.outcome, result.exit_code) == (Outcome.EXITED, 0)
    assert "allocated" in log


def test_disk_process_and_log_limits(run):
    result, log = run(
        """
        import errno, json, os, sys, time
        found = {}
        for path in ("/output/big", "/tmp/big"):
            size = 0
            try:
                with open(path, "wb", buffering=0) as f:
                    while size < 600:
                        f.write(bytes(1024 * 1024))
                        size += 1
            except OSError as exc:
                found[path] = [size, errno.errorcode[exc.errno]]
            os.remove(path)
        children = 0
        try:
            while children < 1000:
                if os.fork() == 0:
                    time.sleep(60)
                    os._exit(0)
                children += 1
        except BlockingIOError:
            found["children"] = children
        json.dump(found, open("/output/report.json", "w"))
        for _ in range(200):
            sys.stdout.write("x" * 65536)
        """,
        memory_mb=768,
    )
    found = report(result, log[-500:])
    assert found["/output/big"] == [64, "ENOSPC"]
    assert found["/tmp/big"] == [256, "ENOSPC"]
    assert found["children"] < 128
    assert len(log) < sandbox.MAX_LOG_BYTES + 100
    assert log.endswith("[log truncated]\n")


def test_links_are_not_followed_when_output_is_collected(run):
    result, _ = run("""
        import os
        os.symlink("/etc/passwd", "/output/passwd")
        os.mkdir("/output/folder")
        open("/output/ok.txt", "w").write("fine")
        """)
    assert result.files == {"ok.txt": b"fine"}


def test_cancel(run):
    result, _ = run("import time; time.sleep(60)", is_cancelled=lambda: True)
    assert result.outcome is Outcome.CANCELLED


def test_a_stopped_run_hands_over_its_files(run, tmp_path):
    seen, used = tmp_path / "log.txt", []
    result, _ = run(
        """
        import signal, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        open("/output/state.txt", "w").write("epoch 1")
        print("saved", flush=True)
        while True:
            pass
        """,
        is_cancelled=lambda: len(used) > 1 and "saved" in seen.read_text("utf-8"),
        on_usage=used.append,
    )
    assert result.outcome is Outcome.CANCELLED
    assert result.files == {"state.txt": b"epoch 1"}
    assert used[-1].memory_mb > 0
    assert used[-1].cpus > 0.2


def test_the_checkpoint_can_be_read_but_not_changed(run, tmp_path):
    folder = tmp_path / "checkpoint"
    folder.mkdir()
    (folder / "checkpoint.pkl").write_text("state", "utf-8")
    folder.chmod(0o755)
    result, _ = run(
        """
        open("/output/copy.txt", "w").write(open("/checkpoint/checkpoint.pkl").read())
        open("/checkpoint/checkpoint.pkl", "w")
        """,
        checkpoint_dir=folder,
    )
    assert (result.exit_code, result.files) == (1, {"copy.txt": b"state"})
    assert (folder / "checkpoint.pkl").read_text("utf-8") == "state"


def test_exit_code_is_reported(run):
    result, _ = run("raise SystemExit(7)")
    assert (result.outcome, result.exit_code) == (Outcome.EXITED, 7)


def make_tar(*members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content, kind in members:
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.size = kind, "/etc/passwd", len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def test_forged_output_archives_cannot_write_outside_or_collide():
    regular = tarfile.REGTYPE
    names = ["../up", "/abs", "a/b", "C:x", "nul", "AUX.txt", "dot.", ".hidden", "x\ny", "é"]
    data = make_tar(
        *[(name, b"bad", regular) for name in names],
        ("link", b"", tarfile.SYMTYPE),
        ("hard", b"", tarfile.LNKTYPE),
        ("a.txt", b"good", regular),
        ("A.TXT", b"bad", regular),
    )
    assert read_output(data) == {"a.txt": b"good"}


def test_oversized_or_broken_archives_are_refused():
    many = [(f"f{i}", b"", tarfile.REGTYPE) for i in range(101)]
    big = [(f"f{i}", bytes(33 * MB), tarfile.REGTYPE) for i in range(2)]
    for data in (make_tar(*many), make_tar(*big), b"not a tar", make_tar(*big)[: 10 * MB]):
        with pytest.raises(SandboxError):
            read_output(data)
