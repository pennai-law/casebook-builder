import json
import time
from pathlib import Path

import pytest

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


def test_stage_records_run_id(tmp_path):
    log = tmp_path / "timings.jsonl"
    with stage("assemble", "part00", log_path=log, run_id="run-1"):
        pass
    rows = [json.loads(l) for l in log.read_text().splitlines()]
    assert rows[0]["run_id"] == "run-1"


def test_summarise_can_scope_to_a_single_run_id(tmp_path):
    log = tmp_path / "timings.jsonl"
    with stage("assemble", "a", log_path=log, run_id="run-1"):
        pass
    with stage("assemble", "a", log_path=log, run_id="run-2"):
        pass
    with stage("render", "a", log_path=log, run_id="run-2"):
        pass

    this_run = summarise(log, run_id="run-2")
    assert this_run["assemble"]["count"] == 1
    assert this_run["render"]["count"] == 1

    lifetime = summarise(log)
    assert lifetime["assemble"]["count"] == 2
    assert lifetime["render"]["count"] == 1


def test_log_path_is_required_so_no_call_can_fall_back_to_the_cwd():
    """`DEFAULT_LOG` was cwd-relative. It was unreachable only because every
    caller passed a path -- now it cannot come back."""
    with pytest.raises(TypeError):
        with stage("assemble", "part00"):
            pass
    with pytest.raises(TypeError):
        summarise()
