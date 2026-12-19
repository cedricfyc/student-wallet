"""Allow launching the Flask test GUI via ``python -m StudentWallet.web_app``."""

from StudentWallet.web_app.app import main

if __name__ == "__main__":
    raise SystemExit(main())