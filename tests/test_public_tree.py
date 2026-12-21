"""The public tree carries no private paths, personal tool names, or
references to a particular commercial casebook as a layout model."""

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
THIS_FILE = "tests/test_public_tree.py"


def _git_grep(*args: str) -> list[str]:
    proc = subprocess.run(
        ["git", "grep", "-n", "-I", *args, "--", ".", f":!{THIS_FILE}"],
        cwd=REPO_ROOT, capture_output=True, text=True,
    )
    if proc.returncode not in (0, 1):  # 1 = no match
        pytest.skip(f"git grep unavailable: {proc.stderr.strip()}")
    return [line for line in proc.stdout.splitlines() if line]


def test_no_private_strings():
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    # Absolute home paths and cloud-sync mounts never belong in the tree.
    hits = _git_grep("-E", r"/Users/[A-Za-z]|/home/[A-Za-z]|CloudStorage/|Box-Box")
    assert hits == [], "private strings in tracked files:\n" + "\n".join(hits)


def test_rights_guidance_does_not_call_every_patent_public_domain():
    import json
    schema = json.loads((REPO_ROOT / "casebook/schemas/unit.schema.json").read_text())
    desc = schema["$defs"]["rights"]["description"]
    assert "in their entirety" not in desc
    assert "mask-work" in desc and "copyright" in desc
    assert "records the actual rights basis" in desc


def test_notice_discloses_third_party_terms():
    notice = (REPO_ROOT / "NOTICE").read_text()
    for needle in ("PyMuPDF", "AGPL-3.0", "commercial", "SIL Open Font License",
                   "Caselaw Access Project", "CC0", "CourtListener", "Free Law Project"):
        assert needle in notice, needle
    readme = (REPO_ROOT / "README.md").read_text()
    assert "AGPL-3.0" in readme and "NOTICE" in readme


def test_contributor_install_matches_ci_and_venv_is_ignored():
    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text()
    assert "pip install 'setuptools>=77' wheel" in contributing
    ci = (REPO_ROOT / ".github/workflows/tests.yml").read_text()
    assert "pip install 'setuptools>=77' wheel" in ci
    assert ".venv/" in (REPO_ROOT / ".gitignore").read_text().splitlines()


def test_history_names_no_individual_students():
    history = REPO_ROOT / "docs" / "history"
    assert not (history / "2026-05-original-spec.md").exists()
    text = (history / "README.md").read_text()
    assert "original student team" in text
    assert "superseded" in text
    assert "'27" not in text
