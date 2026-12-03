"""End-to-end CLI and webhook notifier tests using a local test server."""

from contextlib import redirect_stdout
import http.server
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from schema_watch.cli import main


class _MockAPIState:
    def __init__(self) -> None:
        self.payload: dict = {"data": {"user": {"id": 1, "age": 30}}}
        self.webhook_payloads: list[dict] = []


def _make_handler(state: _MockAPIState) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/users":
                body = json.dumps(state.payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            if self.path == "/hook":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                state.webhook_payloads.append(json.loads(raw.decode("utf-8")))
                self.send_response(204)
                self.end_headers()
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


class TestCLIAndNotifier(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _MockAPIState()
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "watch.db"
        self.prev_webhook = os.environ.pop("WEBHOOK_URL", None)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp_dir.cleanup()
        if self.prev_webhook is not None:
            os.environ["WEBHOOK_URL"] = self.prev_webhook
        else:
            os.environ.pop("WEBHOOK_URL", None)

    def _run_cli(self, *args: str) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["--db", str(self.db_path), *args])
        return code, buf.getvalue()

    def test_add_check_accept_and_list_workflow(self) -> None:
        endpoint_url = f"http://127.0.0.1:{self.port}/users"

        code, out = self._run_cli("add", "users", endpoint_url)
        self.assertEqual(code, 0)
        self.assertIn("Registered 'users'", out)

        code, out = self._run_cli("check", "--name", "users")
        self.assertEqual(code, 0)
        self.assertIn("[OK]", out)

        os.environ["WEBHOOK_URL"] = f"http://127.0.0.1:{self.port}/hook"
        self.state.payload = {"data": {"user": {"id": 1, "age": "30", "role": "admin"}}}

        code, out = self._run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("[BREAK]", out)
        self.assertIn("TYPE_CHANGED", out)
        self.assertIn("data.user.age", out)
        self.assertIn("ADDED_KEY", out)
        self.assertEqual(len(self.state.webhook_payloads), 1)
        alert = self.state.webhook_payloads[0]
        self.assertEqual(alert["endpoint"], "users")
        self.assertEqual(alert["breaking_changes"][0]["path"], "data.user.age")

        code, out = self._run_cli("check", "--name", "users", "--accept")
        self.assertEqual(code, 0)
        self.assertIn("Baseline updated", out)

        code, out = self._run_cli("check", "--name", "users")
        self.assertEqual(code, 0)
        self.assertIn("[OK]", out)

        code, out = self._run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("users", out)
        self.assertIn("ok", out)


if __name__ == "__main__":
    unittest.main()
