"""Command-line interface for registering and checking API schemas."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Sequence

from schema_watch.differ import (
    ADDED_KEY,
    REMOVED_KEY,
    SchemaChange,
    compare_payload,
    extract_schema,
)
from schema_watch.fetcher import FetchError, fetch_json
from schema_watch.notifier import WebhookError, send_breaking_alert
from schema_watch.storage import DEFAULT_DB_PATH, EndpointRecord, SchemaStorage


def _resolve_db_path(cli_db: str | None) -> Path:
    if cli_db:
        return Path(cli_db)
    env_db = os.environ.get("SCHEMA_WATCH_DB", "").strip()
    return Path(env_db) if env_db else DEFAULT_DB_PATH


def _format_change(change: SchemaChange) -> str:
    if change.kind == REMOVED_KEY:
        return f"  - {change.kind:<12} {change.path} (was {change.baseline_type})"
    if change.kind == ADDED_KEY:
        return f"  + {change.kind:<12} {change.path} ({change.current_type})"
    return (
        f"  ~ {change.kind:<12} {change.path} "
        f"({change.baseline_type} -> {change.current_type})"
    )


def _handle_add(
    storage: SchemaStorage,
    name: str,
    url: str,
    timeout: float,
) -> int:
    if storage.get_endpoint(name) is not None:
        print(f"Error: endpoint '{name}' is already registered.", file=sys.stderr)
        return 1

    try:
        payload = fetch_json(url, timeout=timeout)
    except FetchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    schema = extract_schema(payload)
    storage.register_endpoint(name, url, schema)
    print(f"Registered '{name}' ({url}) with initial baseline.")
    return 0


def _check_single_endpoint(
    storage: SchemaStorage,
    endpoint: EndpointRecord,
    timeout: float,
    accept: bool,
) -> tuple[bool, bool]:
    """Return (had_breaking, had_error) for one endpoint check."""
    try:
        payload = fetch_json(endpoint.url, timeout=timeout)
    except FetchError as exc:
        storage.record_snapshot(
            endpoint.name,
            None,
            "error",
            [{"kind": "FETCH_ERROR", "message": str(exc)}],
        )
        print(f"[ERROR] {endpoint.name} ({endpoint.url}): {exc}")
        return False, True

    result = compare_payload(endpoint.baseline_schema, payload)
    diff_summary = [change.to_dict() for change in result.changes]
    storage.record_snapshot(
        endpoint.name,
        extract_schema(payload),
        result.status,
        diff_summary,
    )

    if not result.changes:
        print(f"[OK]    {endpoint.name} ({endpoint.url}) - no schema changes")
        return False, False

    tag = "[BREAK]" if result.has_breaking else "[WARN] "
    print(f"{tag} {endpoint.name} ({endpoint.url}) - {len(result.changes)} change(s):")
    for change in result.changes:
        print(_format_change(change))

    if accept:
        storage.update_baseline(endpoint.name, extract_schema(payload))
        print(f"  Baseline updated for '{endpoint.name}'.")
        return False, False

    if result.has_breaking:
        try:
            sent = send_breaking_alert(endpoint.name, endpoint.url, result.changes)
            if sent:
                print(f"  Webhook alert sent for '{endpoint.name}'.")
        except WebhookError as exc:
            print(f"  Warning: webhook delivery failed: {exc}", file=sys.stderr)

    return result.has_breaking, False


def _handle_check(
    storage: SchemaStorage,
    name: str | None,
    timeout: float,
    accept: bool,
) -> int:
    if name:
        endpoint = storage.get_endpoint(name)
        if endpoint is None:
            print(f"Error: endpoint '{name}' is not registered.", file=sys.stderr)
            return 1
        endpoints = [endpoint]
    else:
        endpoints = storage.list_endpoints()
        if not endpoints:
            print("No endpoints registered.")
            return 0

    has_failure = False
    for endpoint in endpoints:
        breaking, errored = _check_single_endpoint(
            storage,
            endpoint,
            timeout=timeout,
            accept=accept,
        )
        if breaking or errored:
            has_failure = True

    return 1 if has_failure else 0


def _handle_list(storage: SchemaStorage) -> int:
    endpoints = storage.list_endpoints()
    if not endpoints:
        print("No endpoints registered.")
        return 0

    name_width = max(len("NAME"), *(len(ep.name) for ep in endpoints))
    status_width = max(
        len("STATUS"),
        *(len(ep.last_status or "unknown") for ep in endpoints),
    )
    checked_width = max(
        len("LAST CHECKED"),
        *(len(ep.last_checked_at or "-") for ep in endpoints),
    )

    header = (
        f"{'NAME':<{name_width}}  "
        f"{'STATUS':<{status_width}}  "
        f"{'LAST CHECKED':<{checked_width}}  URL"
    )
    print(header)
    print("-" * len(header))

    for ep in endpoints:
        status = ep.last_status or "unknown"
        checked = ep.last_checked_at or "-"
        print(
            f"{ep.name:<{name_width}}  "
            f"{status:<{status_width}}  "
            f"{checked:<{checked_width}}  {ep.url}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level argument parser for schema-watch."""
    parser = argparse.ArgumentParser(
        prog="schema-watch",
        description="Monitor REST API endpoints for JSON schema changes.",
    )
    parser.add_argument(
        "--db",
        help="Path to SQLite database (defaults to SCHEMA_WATCH_DB or schema_watch.db)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="HTTP request timeout in seconds (default: 10.0)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    add_parser = subparsers.add_parser(
        "add",
        help="Register an endpoint and record its initial baseline schema",
    )
    add_parser.add_argument("name", help="Unique short name for the endpoint")
    add_parser.add_argument("url", help="Target HTTP/HTTPS JSON endpoint URL")

    check_parser = subparsers.add_parser(
        "check",
        help="Check one or all endpoints against their stored baseline",
    )
    check_parser.add_argument(
        "--name",
        help="Check only the named endpoint instead of all endpoints",
    )
    check_parser.add_argument(
        "--accept",
        action="store_true",
        help="Update stored baseline to the newly observed schema",
    )

    subparsers.add_parser(
        "list",
        help="List monitored endpoints and their latest check status",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    storage = SchemaStorage(_resolve_db_path(args.db))

    if args.command == "add":
        return _handle_add(storage, args.name, args.url, timeout=args.timeout)
    if args.command == "check":
        return _handle_check(
            storage,
            args.name,
            timeout=args.timeout,
            accept=args.accept,
        )
    if args.command == "list":
        return _handle_list(storage)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
