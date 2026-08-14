import json
import time
from pathlib import Path

from casebook.timing import stage, summarise


def test_stage_records_a_timing_line(tmp_path):
    log = tmp_path / "timings.jsonl"
    with stage("assemble", "part00", log_path=log):
        time.sleep(0.01)
    rows = [json.loads(l) for l in log.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["stage"] == "assemble"
    assert rows[0]["unit"] == "part00"
    assert rows[0]["seconds"] >= 0.01


def test_stage_records_even_when_the_body_raises(tmp_path):
    log = tmp_path / "timings.jsonl"
    try:
        with stage("render", "part00", log_path=log):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    rows = [json.loads(l) for l in log.read_text().splitlines()]
    assert rows[0]["failed"] is True


def test_summarise_aggregates_by_stage(tmp_path):
    log = tmp_path / "timings.jsonl"
    with stage("assemble", "a", log_path=log):
        pass
    with stage("assemble", "b", log_path=log):
        pass
    with stage("render", "a", log_path=log):
        pass
    summary = summarise(log)
    assert summary["assemble"]["count"] == 2
    assert summary["render"]["count"] == 1
