"""HTTP payload retrieval and structural schema inference."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx


class FetchError(Exception):
    """Raised when fetching or decoding an endpoint payload fails."""


def fetch_json(url: str, timeout: float = 10.0) -> Any:
    """Fetch and decode a JSON payload from a REST endpoint."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise FetchError(f"Invalid HTTP URL: {url}")

    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.json()
    except httpx.TimeoutException as exc:
        raise FetchError(f"Request timed out after {timeout}s: {url}") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise FetchError(f"HTTP {status} returned by {url}") from exc
    except httpx.RequestError as exc:
        raise FetchError(f"Network error requesting {url}: {exc}") from exc
    except ValueError as exc:
        raise FetchError(f"Response from {url} is not valid JSON") from exc


def _schema_type_label(schema: Any) -> str:
    if isinstance(schema, dict):
        return "dict"
    if isinstance(schema, list):
        return "list"
    return str(schema)


def _merge_schemas(left: Any, right: Any) -> Any:
    if left == right:
        return left

    if isinstance(left, dict) and isinstance(right, dict):
        merged: dict[str, Any] = {}
        for key in dict.fromkeys([*left.keys(), *right.keys()]):
            if key in left and key in right:
                merged[key] = _merge_schemas(left[key], right[key])
            elif key in left:
                merged[key] = left[key]
            else:
                merged[key] = right[key]
        return merged

    if isinstance(left, list) and isinstance(right, list):
        if not left:
            return right
        if not right:
            return left
        return [_merge_schemas(left[0], right[0])]

    left_types = set(_schema_type_label(left).split(" | "))
    right_types = set(_schema_type_label(right).split(" | "))
    return " | ".join(sorted(left_types | right_types))


def infer_schema(payload: Any) -> Any:
    """Build a structural signature mapping keys and list items to type names."""
    if payload is None:
        return "None"

    if isinstance(payload, dict):
        return {str(key): infer_schema(value) for key, value in payload.items()}

    if isinstance(payload, list):
        if not payload:
            return []
        element_schema = infer_schema(payload[0])
        for item in payload[1:]:
            element_schema = _merge_schemas(element_schema, infer_schema(item))
        return [element_schema]

    # bool subclasses int in Python, so type(payload).__name__ preserves "bool"
    return type(payload).__name__
