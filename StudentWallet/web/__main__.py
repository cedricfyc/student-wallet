"""Allow launching the Flask test GUI via ``python -m StudentWallet.web``."""

from StudentWallet.web.app import main

if __name__ == "__main__":
    raise SystemExit(main())