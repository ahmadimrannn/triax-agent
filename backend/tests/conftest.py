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
