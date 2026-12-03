# schema-watch

A Python CLI tool that monitors REST API endpoints for silent JSON schema changes—missing keys, added keys, and value type changes—using local SQLite baselines.

## Features

- Infers structural schema signatures from nested JSON objects, arrays, and null values.
- Stores endpoint baselines and historical check snapshots in a local SQLite database (`schema_watch.db`).
- Categorizes schema drift with dot-notation paths into `REMOVED_KEY` (breaking), `TYPE_CHANGED` (breaking), and `ADDED_KEY` (non-breaking warning).
- Supports intentional schema migrations with `--accept` and exits non-zero on breaking changes for CI/cron checks.
- Sends optional JSON webhook alerts when `WEBHOOK_URL` is configured.

## Installation & Setup

```bash
git clone https://github.com/abolfazlkhazaeidev/schema-watch.git
cd schema-watch

python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

pip install -r requirements.txt
pip install -e .
```

If you prefer not to install the package in editable mode, run the CLI with `PYTHONPATH=src python -m schema_watch`.

Optional webhook configuration:

```bash
cp .env.example .env
# Edit .env and set WEBHOOK_URL to your target webhook endpoint
```

## Usage

Register an endpoint and capture its initial baseline:

```bash
schema-watch add users https://api.example.com/v1/users
```

```text
Registered 'users' (https://api.example.com/v1/users) with initial baseline.
```

Check all registered endpoints (or pass `--name <name>` for a single endpoint):

```bash
schema-watch check
```

```text
[BREAK] users (https://api.example.com/v1/users) - 3 change(s):
  - REMOVED_KEY  data.user.email (was str)
  ~ TYPE_CHANGED data.user.age (int -> str)
  + ADDED_KEY    data.user.nickname (str)
```

Accept an intentional schema update as the new baseline:

```bash
schema-watch check --name users --accept
```

```text
[WARN]  users (https://api.example.com/v1/users) - 1 change(s):
  + ADDED_KEY    data.user.nickname (str)
  Baseline updated for 'users'.
```

List registered endpoints and their latest check status:

```bash
schema-watch list
```

```text
NAME   STATUS  LAST CHECKED               URL
------------------------------------------------------------------------
users  ok      2026-12-03T14:00:00+00:00  https://api.example.com/v1/users
```

Run the unit test suite:

```bash
python -m unittest discover -s tests -v
```

## Limitations

- Targets unauthenticated public or internal `GET` endpoints returning JSON; custom auth headers and request bodies are not supported yet.
- Empty JSON arrays (`[]`) carry no element samples, so element-level removals are skipped when an endpoint temporarily returns an empty list.
- Schema comparison relies on observed runtime payloads rather than formal OpenAPI or JSON Schema definitions.
