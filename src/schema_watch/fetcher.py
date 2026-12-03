"""HTTP payload retrieval and structural schema inference."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from schema_watch.differ import extract_schema as infer_schema

__all__ = ["FetchError", "fetch_json", "infer_schema"]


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
