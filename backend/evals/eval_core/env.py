import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv


# Backend root folder.
BACKEND_ROOT = Path(__file__).resolve().parents[2]
# Main env file.
ENV_PATH = BACKEND_ROOT / ".env"
# Eval-only env file.
ENV_EVAL_PATH = BACKEND_ROOT / ".env.eval"


# Load main env then eval env with override.
def load_eval_env() -> None:
    # Load shared env first.
    if ENV_PATH.exists():
        # Do not override existing process values.
        load_dotenv(ENV_PATH, override=False)
    # Load eval env second with override.
    if ENV_EVAL_PATH.exists():
        # Override shared values with eval values.
        load_dotenv(ENV_EVAL_PATH, override=True)


# Check eval mode flag.
def is_eval_mode() -> bool:
    # True only for exact value 1.
    return os.getenv("EVAL_MODE") == "1"


# Parse hostname from a Postgres URL.
def url_host(url: str | None) -> str | None:
    # Return none for empty urls.
    if not url:
        # No url.
        return None
    # Parse host safely.
    try:
        # Return hostname.
        return urlparse(url).hostname
    # Handle malformed urls.
    except Exception:
        # Return none.
        return None


# Refuse eval mode on the main database host.
def assert_eval_db_isolation() -> str:
    # Only check in eval mode.
    if not is_eval_mode():
        # Nothing to check.
        return ""
    # Read eval url.
    eval_url = os.getenv("EVAL_DATABASE_URL")
    # Require eval url.
    if not eval_url:
        # Raise a clear error.
        raise RuntimeError("EVAL_MODE=1 requires EVAL_DATABASE_URL.")
    # Read main url when present.
    main_url = os.getenv("POSTGRES_URI")
    # Compare hosts, not full strings.
    if main_url and url_host(eval_url) == url_host(main_url):
        # Refuse unsafe eval setup.
        raise RuntimeError("EVAL_DATABASE_URL points to the same host as POSTGRES_URI.")
    # Return eval host for printing.
    return url_host(eval_url) or "unknown-host"


# Print the eval DB host and ask for confirmation.
def confirm_eval_database(*, yes: bool = False, input_fn=input) -> bool:
    # Print host without credentials.
    host = assert_eval_db_isolation()
    # Show the chosen host.
    print(f"Eval database host: {host}")
    # Skip prompt with --yes.
    if yes:
        # Confirmed.
        return True
    # Ask for confirmation.
    answer = input_fn("Continue with this eval database? [y/N] ")
    # Accept only y or yes.
    if answer.strip().lower() not in {"y", "yes"}:
        # Refuse politely.
        print("Aborted.")
        # Return false.
        return False
    # Confirmed.
    return True
