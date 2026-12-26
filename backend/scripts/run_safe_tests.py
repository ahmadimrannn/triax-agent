"""Run pytest against the isolated database with EVAL_MODE unset."""

import os
import subprocess
import sys
from pathlib import Path

from safe_test_database import configure_test_environment


if __name__ == "__main__":
    host = configure_test_environment()
    print(f"Offline test database host: {host}; EVAL_MODE unset", flush=True)
    result = subprocess.run([sys.executable, "-m", "pytest", *sys.argv[1:]],
                            cwd=Path(__file__).resolve().parents[1], env=os.environ.copy())
    raise SystemExit(result.returncode)
