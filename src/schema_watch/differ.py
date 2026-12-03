"""Recursive JSON schema extraction and structural diffing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


REMOVED_KEY = "REMOVED_KEY"
TYPE_CHANGED = "TYPE_CHANGED"
ADDED_KEY = "ADDED_KEY"


@dataclass(frozen=True)
class SchemaChange:
    """Single structural difference between a baseline and current schema."""

    kind: str
    path: str
    baseline_type: str | None = None
    current_type: str | None = None

    @property
    def is_breaking(self) -> bool:
        return self.kind in {REMOVED_KEY, TYPE_CHANGED}

    def to_dict(self) -> dict[str, str]:
        data = {"kind": self.kind, "path": self.path}
        if self.baseline_type is not None:
            data["baseline_type"] = self.baseline_type
        if self.current_type is not None:
            data["current_type"] = self.current_type
        return data


@dataclass(frozen=True)
class DiffResult:
    """Aggregated diff output for an endpoint check."""

    changes: list[SchemaChange]

    @property
    def has_breaking(self) -> bool:
        return any(change.is_breaking for change in self.changes)

    @property
    def has_warnings(self) -> bool:
        return any(not change.is_breaking for change in self.changes)

    @property
    def status(self) -> str:
        if self.has_breaking:
            return "breaking"
        if self.changes:
            return "warning"
        return "ok"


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


def extract_schema(payload: Any) -> Any:
    """Recursively infer a structural schema signature from a JSON payload."""
    if payload is None:
        return "None"

    if isinstance(payload, dict):
        return {str(key): extract_schema(value) for key, value in payload.items()}

    if isinstance(payload, list):
        if not payload:
            return []
        element_schema = extract_schema(payload[0])
        for item in payload[1:]:
            element_schema = _merge_schemas(element_schema, extract_schema(item))
        return [element_schema]

    # bool subclasses int in Python, so type(payload).__name__ preserves "bool"
    return type(payload).__name__


def _join_path(parent: str, segment: str) -> str:
    if not parent:
        return segment
    if segment == "[]":
        return f"{parent}[]"
    return f"{parent}.{segment}"


def _diff_nodes(
    baseline: Any,
    current: Any,
    path: str,
    changes: list[SchemaChange],
) -> None:
    if isinstance(baseline, dict) and isinstance(current, dict):
        for key in sorted(baseline.keys() - current.keys()):
            changes.append(
                SchemaChange(
                    kind=REMOVED_KEY,
                    path=_join_path(path, key),
                    baseline_type=_schema_type_label(baseline[key]),
                )
            )
        for key in sorted(baseline.keys() & current.keys()):
            _diff_nodes(
                baseline[key],
                current[key],
                _join_path(path, key),
                changes,
            )
        for key in sorted(current.keys() - baseline.keys()):
            changes.append(
                SchemaChange(
                    kind=ADDED_KEY,
                    path=_join_path(path, key),
                    current_type=_schema_type_label(current[key]),
                )
            )
        return

    if isinstance(baseline, list) and isinstance(current, list):
        # Empty arrays carry no element samples to contradict the baseline structure.
        if not baseline or not current:
            return
        _diff_nodes(baseline[0], current[0], _join_path(path, "[]"), changes)
        return

    baseline_label = _schema_type_label(baseline)
    current_label = _schema_type_label(current)
    if baseline_label != current_label:
        changes.append(
            SchemaChange(
                kind=TYPE_CHANGED,
                path=path or "<root>",
                baseline_type=baseline_label,
                current_type=current_label,
            )
        )


def diff_schemas(baseline_schema: Any, current_schema: Any) -> DiffResult:
    """Compare two extracted schema signatures and classify all differences."""
    changes: list[SchemaChange] = []
    _diff_nodes(baseline_schema, current_schema, "", changes)
    return DiffResult(changes=changes)


def compare_payload(baseline_schema: Any, payload: Any) -> DiffResult:
    """Extract schema from a live JSON payload and diff it against a baseline."""
    current_schema = extract_schema(payload)
    return diff_schemas(baseline_schema, current_schema)
