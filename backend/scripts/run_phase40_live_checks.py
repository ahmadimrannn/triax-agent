"""Run only read-only smoke checks against configured provider sandboxes."""
import os
from pathlib import Path
import sys

from dotenv import dotenv_values


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    values = dotenv_values(".env")
    names = ("LIVE_SHOPIFY_DEV_SHOP", "LIVE_SHOPIFY_DEV_TOKEN", "LIVE_STRIPE_TEST_RESTRICTED_KEY",
             "LIVE_HUBSPOT_TEST_TOKEN", "LIVE_SCENARIO_EMAIL")
    if any(not values.get(name) for name in names):
        raise SystemExit("A provider sandbox setting is missing.")
    if not values["LIVE_STRIPE_TEST_RESTRICTED_KEY"].startswith("rk_test_"):
        raise SystemExit("A restricted Stripe test key is required.")
    for name in names:
        os.environ[name] = values[name]
    import pytest
    return pytest.main(["-q", "-p", "no:cacheprovider", "-o", "addopts=", "-m", "live", "tests/test_phase38_39_live.py"])


if __name__ == "__main__":
    raise SystemExit(main())
