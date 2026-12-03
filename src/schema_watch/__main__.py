"""Allow running schema-watch via `python -m schema_watch`."""

from schema_watch.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
