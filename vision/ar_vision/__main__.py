"""Allow running the vision pipeline via `python -m ar_vision`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
