"""Select the isolated database for offline tests and migration checks."""

import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def select_safe_test_database():
    if any(os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise RuntimeError("PostgreSQL connection override environment variables are not allowed")
    main = dotenv_values(ROOT / ".env").get("POSTGRES_URI")
    candidate = os.environ.get("EVAL_DATABASE_URL") or dotenv_values(ROOT / ".env.eval").get("EVAL_DATABASE_URL")
    current = os.environ.get("POSTGRES_URI")
    if not main or not candidate:
        raise RuntimeError("Both the main and isolated eval database URLs must be configured")

    def host(url):
        parsed = urlsplit(url)
        if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
            raise RuntimeError("Database URL must contain a single explicit PostgreSQL host")
        if any(k.lower() in {"host", "hostaddr", "service", "options"} for k in parse_qs(parsed.query, keep_blank_values=True)):
            raise RuntimeError("Database URL has unsupported connection overrides")
        if "," in parsed.netloc:
            raise RuntimeError("Multiple database hosts are not allowed")
        return parsed.hostname.casefold()

    eval_host = host(candidate)
    if eval_host == host(main) or (current and eval_host == host(current)):
        raise RuntimeError("The eval host matches a configured main database host")
    return candidate, eval_host


def configure_test_environment():
    candidate, eval_host = select_safe_test_database()
    os.environ["POSTGRES_URI"] = candidate
    os.environ.pop("EVAL_MODE", None)
    return eval_host


def assert_current_test_database():
    configured = os.environ.get("POSTGRES_URI")
    main = dotenv_values(ROOT / ".env").get("POSTGRES_URI")
    isolated = os.environ.get("EVAL_DATABASE_URL") or dotenv_values(ROOT / ".env.eval").get("EVAL_DATABASE_URL")
    if not configured or not main or not isolated or configured != isolated:
        raise RuntimeError("Tests must use the configured isolated eval database")
    # Reuse the full URL validation without treating the selected test URL as main.
    saved = os.environ.pop("POSTGRES_URI")
    try:
        _, eval_host = select_safe_test_database()
    finally:
        os.environ["POSTGRES_URI"] = saved
    return eval_host
