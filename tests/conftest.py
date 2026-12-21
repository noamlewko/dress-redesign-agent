"""
pytest configuration: markers and CLI options for the dress redesign agent test suite.

local_only marker
-----------------
Tests marked with @pytest.mark.local_only require garment reference images or
generated pipeline results that are excluded from version control.

They are SKIPPED by default on fresh checkouts. To run them, pass --local-artifacts:

    pytest tests/ --local-artifacts

This separates mandatory offline regression tests (always run) from optional
evaluation checks that verify the local experiment environment is set up.
"""
import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--local-artifacts",
        action="store_true",
        default=False,
        help="Run tests that require local garment images or generated pipeline results",
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "local_only: requires local garment images or generated results "
        "(skipped by default; run with --local-artifacts)",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--local-artifacts"):
        return
    skip_marker = pytest.mark.skip(
        reason="requires local garment images or generated results — use --local-artifacts to run"
    )
    for item in items:
        if "local_only" in item.keywords:
            item.add_marker(skip_marker)
