"""Schedule paired, nonblocking model turns between frame-synchronous inputs."""

import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar

# Only model calls from a running round use cancellation. CLI checks and tests
# retain subprocess.run semantics.
round_stop = ContextVar("round_stop", default=None)


def run_client(cmd, *, timeout, **kwargs):
    stop = round_stop.get()
    if stop is None:
        return subprocess.run(cmd, timeout=timeout, **kwargs)
    if stop.is_set():
        raise RuntimeError("Round ended before the client started.")
    data = kwargs.pop("input", None)
    if data is not None:
        kwargs["stdin"] = subprocess.PIPE
    if kwargs.pop("capture_output", False):
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    kwargs.pop("check", None)
    deadline = time.monotonic() + timeout
    with subprocess.Popen(cmd, start_new_session=True, **kwargs) as proc:
        try:
            while not stop.is_set():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(cmd[0], timeout)
                try:
                    out, err = proc.communicate(input=data, timeout=min(0.1, left))
                    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
                except subprocess.TimeoutExpired:
                    data = None  # communicate() will finish sending any pending stdin.
            raise RuntimeError("Round ended while the client was thinking.")
        finally:
            # Only the group created for this invocation. Provider-side work
            # already submitted may still count against the account.
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()


class Realtime:
    """One outstanding request per side. Release updates on the same game frame."""

    def __init__(self, interval, stop):
        self.interval = self.due = interval
        self.stop = stop
        self.jobs = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fight")
        self.last = -1
        self.seen = set()
        self.action = None

    def _boundary(self, frame):
        if self.last >= 0 and self.seen != {1, 2}:
            raise RuntimeError("The engine delivered mismatched player frames.")
        self.last = frame
        self.seen.clear()
        if self.jobs:
            for job in self.jobs.values():
                if job.done() and job.exception() is not None:
                    job.result()
            if len(self.jobs) == 2 and all(job.done() for job in self.jobs.values()):
                return "apply"
        elif frame >= self.due:
            self.due = frame + self.interval
            return "ask"
        return None

    def step(self, frame, side, begin):
        # --input-sync waits for both sides on each frame. Freeze the decision
        # on the first callback so a reply arriving between callbacks cannot
        # change just one player's strategy.
        with self.lock:
            if frame != self.last:
                self.action = self._boundary(frame)
            if side in self.seen:
                return None
            self.seen.add(side)
            if self.action == "ask":
                self.jobs[side] = self.pool.submit(begin())
            elif self.action == "apply":
                return self.jobs.pop(side).result()
        return None

    def close(self):
        self.stop.set()
        self.pool.shutdown(wait=True, cancel_futures=True)
