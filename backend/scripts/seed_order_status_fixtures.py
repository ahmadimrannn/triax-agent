"""Create a local fixture file for order status evaluation."""
import argparse
from pathlib import Path
import shutil


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "evals" / "golden" / "data_aware.jsonl"
    if args.output.exists():
        raise SystemExit("Output already exists")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, args.output)
    print("Fixture file written")


if __name__ == "__main__":
    main()
