"""Allows `python -m studentwallet` to start the command-line interface."""

import sys

from studentwallet.cli import main

if __name__ == "__main__":
    sys.exit(main())
