"""Instrumentation. Phase A's deliverable is a measured rate, not an estimate."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG = Path("build/timings.jsonl")


@contextmanager
def stage(name: str, unit: str, log_path: Path | None = None):
    log_path = Path(log_path or DEFAULT_LOG)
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
        }
        with log_path.open("a") as fh:
            fh.write(json.dumps(row) + "\n")


def summarise(log_path: Path | None = None) -> dict:
    log_path = Path(log_path or DEFAULT_LOG)
    if not log_path.exists():
        return {}
    totals: dict[str, dict] = {}
    for line in log_path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        entry = totals.setdefault(
            row["stage"], {"count": 0, "seconds": 0.0, "failures": 0}
        )
        entry["count"] += 1
        entry["seconds"] = round(entry["seconds"] + row["seconds"], 3)
        entry["failures"] += 1 if row.get("failed") else 0
    for entry in totals.values():
        entry["mean_seconds"] = round(entry["seconds"] / entry["count"], 3)
    return totals
