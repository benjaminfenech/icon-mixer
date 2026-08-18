"""Entry point for the ``icon-mixer`` command."""

from __future__ import annotations

import sys


def main() -> int:
    from .ui.main_window import main as run

    return run()


if __name__ == "__main__":
    sys.exit(main())
