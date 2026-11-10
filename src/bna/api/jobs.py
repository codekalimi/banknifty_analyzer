"""Background jobs for the UI's buttons: each runs a `bna` command, like the terminal would.

One job of a kind runs at a time (pressing a button twice does not start two downloads).
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

from bna.ui import service as sv

KINDS = ("login", "update", "plan", "live", "alerts", "replay")


@dataclass
class Job:
    id: str
    kind: str
    args: list[str]
    status: str = "running"  # running, done, failed, login_needed
    output: str = ""
    started: float = field(default_factory=time.time)
    finished: float | None = None

    def public(self) -> dict:
        return asdict(self)


class Jobs:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.on_finish: list = []

    def running(self, kind: str | None = None) -> list[Job]:
        return [j for j in self._jobs.values() if j.status == "running" and (kind is None or j.kind == kind)]

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def latest(self, kind: str) -> Job | None:
        js = [j for j in self._jobs.values() if j.kind == kind]
        return max(js, key=lambda j: j.started) if js else None

    def start(self, kind: str, args: list[str], steps: list[tuple[list[str], int]]) -> Job:
        with self._lock:
            busy = self.running(kind)
            if busy:
                return busy[0]
            job = Job(uuid.uuid4().hex[:10], kind, args)
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, steps), daemon=True).start()
        return job

    def _run(self, job: Job, steps: list[tuple[list[str], int]]) -> None:
        outs, code = [], 0
        for i, (cmd, timeout) in enumerate(steps):
            code, out = sv.run_bna(cmd, timeout=timeout)
            outs.append(f"$ bna {' '.join(cmd)}\n{out}")
            if code != 0 and i == 0:
                break  # later steps are extras (e.g. the OI file after the candles)
        job.output = "\n\n".join(outs)
        job.status = "done" if code == 0 else ("login_needed" if code == 3 else "failed")
        if job.kind == "update" and code != 0 and len(outs) > 1:
            job.status = "done"  # candles fine, only the NSE file failed: say so in the output
        job.finished = time.time()
        for fn in self.on_finish:
            fn(job)
