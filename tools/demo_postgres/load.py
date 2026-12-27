"""Load demo records into a database explicitly selected by its owner."""

import argparse
from pathlib import Path

import psycopg


def main():
    """Apply the sample data after the owner confirms the target."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--confirm-demo-target", action="store_true")
    args = parser.parse_args()
    if not args.confirm_demo_target:
        parser.error("Pass --confirm-demo-target only for a dedicated demo database")
    seed = (Path(__file__).parent / "seed.sql").read_text(encoding="utf-8")
    with psycopg.connect(args.database_url) as connection:
        connection.execute(seed, prepare=False)
    print("Demo data loaded")


if __name__ == "__main__":
    main()
