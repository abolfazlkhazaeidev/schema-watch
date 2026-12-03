"""Optional webhook alerting for breaking schema changes."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

import httpx

from schema_watch.differ import SchemaChange


class WebhookError(Exception):
    """Raised when sending a webhook notification fails."""


def _read_env_file(env_path: Path, key: str) -> str | None:
    if not env_path.is_file():
        return None

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() == key:
            cleaned = value.strip().strip("'\"")
            return cleaned or None
    return None


def load_webhook_url(env_path: Path | None = Path(".env")) -> str | None:
    """Resolve WEBHOOK_URL from the environment or a local .env file."""
    from_env = os.environ.get("WEBHOOK_URL", "").strip()
    if from_env:
        return from_env
    if env_path is None:
        return None
    return _read_env_file(env_path, "WEBHOOK_URL")


def send_breaking_alert(
    endpoint_name: str,
    url: str,
    changes: list[SchemaChange],
    webhook_url: str | None = None,
    timeout: float = 5.0,
) -> bool:
    """POST a JSON alert when breaking schema changes are detected."""
    target = webhook_url if webhook_url is not None else load_webhook_url()
    if not target:
        return False

    parsed = urlparse(target)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WebhookError(f"Invalid WEBHOOK_URL: {target}")

    breaking = [change.to_dict() for change in changes if change.is_breaking]
    if not breaking:
        return False

    payload = {
        "event": "schema_breaking_change",
        "endpoint": endpoint_name,
        "url": url,
        "breaking_changes": breaking,
        "warnings": [change.to_dict() for change in changes if not change.is_breaking],
    }

    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(target, json=payload)
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise WebhookError(f"Webhook request timed out after {timeout}s") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise WebhookError(f"Webhook returned HTTP {status}") from exc
    except httpx.RequestError as exc:
        raise WebhookError(f"Webhook request failed: {exc}") from exc

    return True
