"""Entry point: `uv run python -m agents --input samples/acme_capabilities.md`."""

import argparse
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Produce a bid/no-bid brief.")
    parser.add_argument("--input", required=True, type=Path, help="Capabilities statement (markdown)")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"error: input file not found: {args.input}", file=sys.stderr)
        return 2

    print("agents pipeline not implemented yet", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
