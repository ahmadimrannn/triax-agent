import asyncio
import os
import sys

from scripts.safe_test_database import assert_current_test_database, configure_test_environment

# Never let the default test suite inherit the main database URL.
if os.getenv("EVAL_MODE") != "1":
    try:
        assert_current_test_database()
    except RuntimeError:
        configure_test_environment()

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


# Pytest renders local variables and connection arguments in failures. Those can
# contain credentials unknown to the test process, so withhold failure bodies
# and captured output rather than trying to guess every secret's spelling.
def redact_test_report(report):
    if report.failed:
        report.longrepr = "Failure details withheld to prevent credential disclosure."
    report.sections[:] = []
    return report


import pytest


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    redact_test_report(outcome.get_result())


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_make_collect_report(collector):
    outcome = yield
    redact_test_report(outcome.get_result())
