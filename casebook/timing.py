"""Instrumentation. Phase A's deliverable is a measured rate, not an estimate."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

# There is deliberately no default log path. One used to exist -- a
# cwd-relative "build/timings.jsonl" -- and it was unreachable only because
# every caller happened to pass a path. A build's timings belong beside its
# own output (build.py derives the path from the manifest), and a default
# that silently writes beside whatever directory the operator's shell was
# standing in is a regression waiting for the first caller that forgets.
# Requiring the argument makes that regression impossible rather than
# merely absent.


@contextmanager
def stage(name: str, unit: str, log_path: Path, run_id: str | None = None,
          renderer: str | None = None):
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.perf_counter()
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        row = {
            "stage": name,
            "unit": unit,
            "seconds": round(time.perf_counter() - t0, 3),
            "started": started,
            "failed": failed,
            "run_id": run_id,
            "renderer": renderer,
        }
        with log_path.open("a") as fh:
            fh.write(json.dumps(row) + "\n")


def summarise(log_path: Path, run_id: str | None = None) -> dict:
    """Aggregate the timing log by stage.

    With no `run_id`, this is a lifetime view across every row ever
    written to `log_path` -- deliberately kept, since accumulating a rate
    across many units/invocations is the whole point of the log. Pass
    `run_id` to scope the aggregation to a single `casebook build`
    invocation instead (every row `stage()` writes during one call to
    `build_unit` shares one `run_id`) -- callers that want "what did this
    run cost" rather than "what has every run ever cost" must filter
    explicitly; nothing here silently narrows the log_path-only lifetime
    view, which stays exactly as it always has.
    """
    log_path = Path(log_path)
    if not log_path.exists():
        return {}
    totals: dict[str, dict] = {}
    for line in log_path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if run_id is not None and row.get("run_id") != run_id:
            continue
        entry = totals.setdefault(
            row["stage"], {"count": 0, "seconds": 0.0, "failures": 0}
        )
        entry["count"] += 1
        entry["seconds"] = round(entry["seconds"] + row["seconds"], 3)
        entry["failures"] += 1 if row.get("failed") else 0
    for entry in totals.values():
        entry["mean_seconds"] = round(entry["seconds"] / entry["count"], 3)
    return totals
