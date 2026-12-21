"""Shared test configuration.

Tests that shell out to Typst carry `@pytest.mark.requires_typst`. On a
machine without a usable `typst` on PATH they are skipped with one shared
reason instead of failing, so the rest of the suite still runs on a fresh
checkout. Fixtures that compile with Typst call `require_typst()`.
"""
from __future__ import annotations

import shutil

import pytest

TYPST_MISSING = "typst not installed"


def typst_skip_reason() -> str | None:
    """Why Typst-dependent tests cannot run here, or None if they can."""
    if shutil.which("typst") is None:
        return TYPST_MISSING
    from casebook.typst.toolchain import TypstMissing, find_typst
    try:
        find_typst()
    except TypstMissing as exc:
        return str(exc)
    return None


def require_typst() -> None:
    """Skip the calling test or fixture when Typst is unavailable."""
    reason = typst_skip_reason()
    if reason:
        pytest.skip(reason)


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "requires_typst: the test compiles with the Typst CLI; "
                   "skipped when typst is not installed")


def pytest_collection_modifyitems(config, items):
    reason = typst_skip_reason()
    if not reason:
        return
    skip = pytest.mark.skip(reason=reason)
    for item in items:
        if item.get_closest_marker("requires_typst"):
            item.add_marker(skip)
