"""tools/review/codex_review.sh: absolute output paths and prior-round files,
exercised with a stub `codex` (no real Codex call)."""

import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "review" / "codex_review.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def test_round_two_prompt_names_every_prior_file_under_the_absolute_out_dir(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "codex"
    record = tmp_path / "args.txt"
    stub.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "{record}"\n')
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    book = tmp_path / "book"
    book.mkdir()
    caller = tmp_path / "elsewhere"
    caller.mkdir()
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    proc = subprocess.run(["bash", str(SCRIPT), str(book), "brief.md", "part07", "2", "loop"],
                          cwd=caller, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    out_dir = (caller / "loop").resolve()
    done = out_dir / "part07-r2-codex.done"
    log = out_dir / "part07-r2-codex.log"
    deadline = time.monotonic() + 30
    while not done.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not done.exists():
        runner_log = log.read_text() if log.exists() else "(no runner log)"
        pytest.fail(f"no .done marker after 30 s; runner log:\n{runner_log}")
    assert done.read_text().strip() == "exit=0"
    assert not (out_dir / "part07-r2-codex.done.tmp").exists()
    prompt = record.read_text()
    for name in ("part07-r1-codex-review.md", "part07-r1-claude-review.md",
                 "part07-r1-response.md"):
        assert f"{out_dir}/{name}" in prompt, name
    assert "last line must be exactly 'Verdict: APPROVE'" in prompt
    assert str(out_dir / "part07-r2-codex-review.md") in prompt  # the -o target
    assert not (book / "loop").exists()  # nothing split into the book root
