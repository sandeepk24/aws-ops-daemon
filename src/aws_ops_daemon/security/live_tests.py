"""Gate live AWS integration tests that could incur charges."""

from __future__ import annotations

import os

LIVE_AWS_ENV = "AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS"


def live_aws_tests_authorized() -> bool:
    return os.environ.get(LIVE_AWS_ENV, "").strip() == "1"


def require_live_aws_authorization() -> None:
    """Raise unless the operator explicitly opted into chargeable live AWS calls."""
    if not live_aws_tests_authorized():
        raise PermissionError(
            f"Live AWS integration tests are disabled. Set {LIVE_AWS_ENV}=1 only with "
            "explicit authorization; default mode uses Botocore Stubber and synthetic data."
        )
