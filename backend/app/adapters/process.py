"""Run a child process, stream its output line by line, kill it (and its children) on cancel."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from collections import deque
from typing import Callable, Sequence

from ..domain import OperationCancelled

_WIN = sys.platform == "win32"


def run_streaming(cmd: Sequence[str], *, on_line: Callable[[str], bool], cancelled: Callable[[], bool],
                  env: dict[str, str] | None = None, kill_tree: bool = False,
                  poll_s: float = 0.1, tail_lines: int = 40) -> tuple[int, list[str]]:
    """Run ``cmd`` with stdout+stderr merged. ``on_line(line)`` returns True if it consumed the line
    (progress); the other lines are kept as the returned tail (for error messages).

    Raises ``OperationCancelled`` after killing the process once ``cancelled()`` turns true, and
    ``FileNotFoundError`` if the program does not exist.
    """
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT,
                    "env": env}
    if _WIN:
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    elif kill_tree:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(list(cmd), **kwargs)
    tail: deque[str] = deque(maxlen=tail_lines)

    def reader() -> None:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            for line in raw.decode("utf-8", errors="replace").replace("\r", "\n").split("\n"):
                line = line.strip()
                if not line:
                    continue
                try:
                    consumed = on_line(line)
                except Exception:
                    consumed = False
                if not consumed:
                    tail.append(line)

    t = threading.Thread(target=reader, name="proc-reader", daemon=True)
    t.start()
    try:
        while True:
            try:
                proc.wait(timeout=poll_s)
                break
            except subprocess.TimeoutExpired:
                if cancelled():
                    raise OperationCancelled() from None
    except BaseException:
        kill(proc, kill_tree)
        t.join(2)
        raise
    t.join(5)
    return proc.returncode, list(tail)


def kill(proc: subprocess.Popen, tree: bool) -> None:
    if proc.poll() is not None:
        return
    try:
        if tree and _WIN:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif tree:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
