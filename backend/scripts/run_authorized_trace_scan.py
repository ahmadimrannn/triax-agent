"""Load configured Langfuse settings and run the bounded, counts-only scan."""
import os
from pathlib import Path
import sys

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scan_traces_for_pii import main


if __name__ == "__main__":
    try:
        values = dotenv_values(".env")
        for name in ("LANGFUSE_HOST", "LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
            if values.get(name):
                os.environ[name] = values[name]
        main()
    except Exception:
        raise SystemExit("Trace scan failed") from None
