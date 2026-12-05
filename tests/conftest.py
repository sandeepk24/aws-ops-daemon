"""Shared pytest fixtures and live-AWS gating."""

from __future__ import annotations

import pytest

from aws_ops_daemon.security.live_tests import LIVE_AWS_ENV, live_aws_tests_authorized


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "live_aws: tests that call real AWS APIs and may incur charges "
        f"(requires {LIVE_AWS_ENV}=1)",
    )


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("live_aws") is not None and not live_aws_tests_authorized():
        pytest.skip(
            f"live AWS tests require explicit authorization via {LIVE_AWS_ENV}=1"
        )
