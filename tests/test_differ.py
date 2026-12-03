"""Unit tests for recursive JSON schema extraction and diffing."""

import unittest

from schema_watch.differ import (
    ADDED_KEY,
    REMOVED_KEY,
    TYPE_CHANGED,
    compare_payload,
    extract_schema,
)


class TestDiffer(unittest.TestCase):
    def test_identical_nested_payload_produces_no_changes(self) -> None:
        payload = {
            "data": {
                "user": {"id": 42, "name": "Ada", "active": True},
                "roles": ["admin", "editor"],
            }
        }
        baseline = extract_schema(payload)
        result = compare_payload(baseline, payload)

        self.assertEqual(result.changes, [])
        self.assertFalse(result.has_breaking)
        self.assertEqual(result.status, "ok")

    def test_nested_dict_removed_added_and_type_changed(self) -> None:
        baseline = extract_schema(
            {
                "data": {
                    "user": {"id": 1, "age": 30, "email": "a@example.com"},
                }
            }
        )
        current = {
            "data": {
                "user": {"id": 1, "age": "30", "nickname": "ada"},
            }
        }

        result = compare_payload(baseline, current)
        by_path = {change.path: change for change in result.changes}

        self.assertTrue(result.has_breaking)
        self.assertEqual(result.status, "breaking")

        self.assertEqual(by_path["data.user.email"].kind, REMOVED_KEY)
        self.assertEqual(by_path["data.user.email"].baseline_type, "str")
        self.assertTrue(by_path["data.user.email"].is_breaking)

        self.assertEqual(by_path["data.user.age"].kind, TYPE_CHANGED)
        self.assertEqual(by_path["data.user.age"].baseline_type, "int")
        self.assertEqual(by_path["data.user.age"].current_type, "str")
        self.assertTrue(by_path["data.user.age"].is_breaking)

        self.assertEqual(by_path["data.user.nickname"].kind, ADDED_KEY)
        self.assertEqual(by_path["data.user.nickname"].current_type, "str")
        self.assertFalse(by_path["data.user.nickname"].is_breaking)

    def test_added_key_only_is_non_breaking_warning(self) -> None:
        baseline = extract_schema({"status": "ok"})
        result = compare_payload(baseline, {"status": "ok", "version": 2})

        self.assertFalse(result.has_breaking)
        self.assertTrue(result.has_warnings)
        self.assertEqual(result.status, "warning")
        self.assertEqual(len(result.changes), 1)
        self.assertEqual(result.changes[0].kind, ADDED_KEY)
        self.assertEqual(result.changes[0].path, "version")

    def test_null_value_transitions_are_breaking_type_changes(self) -> None:
        baseline = extract_schema({"user": {"age": 25, "profile": {"bio": "hi"}}})
        current = {"user": {"age": None, "profile": None}}

        result = compare_payload(baseline, current)
        by_path = {change.path: change for change in result.changes}

        self.assertEqual(by_path["user.age"].kind, TYPE_CHANGED)
        self.assertEqual(by_path["user.age"].baseline_type, "int")
        self.assertEqual(by_path["user.age"].current_type, "None")

        self.assertEqual(by_path["user.profile"].kind, TYPE_CHANGED)
        self.assertEqual(by_path["user.profile"].baseline_type, "dict")
        self.assertEqual(by_path["user.profile"].current_type, "None")

    def test_list_of_dicts_and_primitive_lists(self) -> None:
        baseline = extract_schema(
            {
                "users": [
                    {"id": 1, "name": "Alice"},
                    {"id": 2, "name": "Bob", "verified": True},
                ],
                "scores": [10, 20],
            }
        )
        current = {
            "users": [
                {"id": 3, "verified": "yes"},
            ],
            "scores": [10.5, 20.5],
        }

        result = compare_payload(baseline, current)
        by_path = {change.path: change for change in result.changes}

        self.assertEqual(by_path["users[].name"].kind, REMOVED_KEY)
        self.assertEqual(by_path["users[].verified"].kind, TYPE_CHANGED)
        self.assertEqual(by_path["users[].verified"].baseline_type, "bool")
        self.assertEqual(by_path["users[].verified"].current_type, "str")
        self.assertEqual(by_path["scores[]"].kind, TYPE_CHANGED)
        self.assertEqual(by_path["scores[]"].baseline_type, "int")
        self.assertEqual(by_path["scores[]"].current_type, "float")

    def test_empty_list_does_not_trigger_false_removals(self) -> None:
        baseline = extract_schema({"items": [{"id": 1, "title": "Item"}]})
        result = compare_payload(baseline, {"items": []})

        self.assertEqual(result.changes, [])
        self.assertEqual(result.status, "ok")

    def test_root_type_change(self) -> None:
        baseline = extract_schema({"items": [1, 2]})
        result = compare_payload(baseline, [{"items": [1, 2]}])

        self.assertEqual(len(result.changes), 1)
        self.assertEqual(result.changes[0].kind, TYPE_CHANGED)
        self.assertEqual(result.changes[0].path, "<root>")
        self.assertEqual(result.changes[0].baseline_type, "dict")
        self.assertEqual(result.changes[0].current_type, "list")


if __name__ == "__main__":
    unittest.main()
