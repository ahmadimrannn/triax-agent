import os
import sys

# Ensure backend root is importable.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Load env files before importing the API.
from evals.eval_core.env import assert_eval_db_isolation, load_eval_env


def main() -> None:
    # Load shared then eval env.
    load_eval_env()
    # Refuse unsafe eval database hosts.
    assert_eval_db_isolation()
    # Import uvicorn only for server launch.
    import uvicorn
    # Print start target without secrets.
    print("Starting eval server with .env.eval loaded.")
    # Start the API app.
    uvicorn.run("api.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))


if __name__ == "__main__":
    # Run launcher.
    main()
