"""Module entrypoint for `python -m isekai_bot`."""

from __future__ import annotations

import sys

from isekai_bot.app import run_app


def main() -> int:
    return run_app()


if __name__ == "__main__":
    sys.exit(main())
