"""The Insights Analyst's access to the marketing database.

The security boundary is the connection, not the prompt. Every query gets its own connection
that is:
  - read-only (mode=ro): no writes, whatever the SQL says
  - restricted by an authorizer: only SELECTs, no PRAGMA or ATTACH, and no reads of
    personal data (contacts.email), even through SELECT *
  - time-limited: a runaway query (say, a join with no ON) is stopped after a few seconds
A connection per query also keeps this thread-safe: the Agents SDK runs tools in threads.
"""

import json
import sqlite3
import time
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"
DB_PATH = DATA / "marketing.db"
MAPPINGS_PATH = DATA / "marketing_mappings.json"
MAX_ROWS = 100
QUERY_TIMEOUT_S = 5

RESTRICTED_COLUMNS = {("contacts", "email")}

_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),  # WITH RECURSIVE; the constant is missing on older Pythons
}


def load_mappings() -> dict:
    if not DB_PATH.exists() or not MAPPINGS_PATH.exists():
        raise SystemExit(
            "Marketing database or mappings not found. Run:\n"
            "  uv run scripts/generate_marketing_data.py\n"
            "  uv run agency/insights/build_mappings.py"
        )
    return json.loads(MAPPINGS_PATH.read_text())


def _authorizer(action, arg1, arg2, _db_name, _trigger):
    if action == sqlite3.SQLITE_READ and (arg1, arg2) in RESTRICTED_COLUMNS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def _explain(error: sqlite3.Error) -> str:
    """Turn a SQLite error into something the model can act on."""
    message = str(error)
    if "interrupted" in message:
        return (f"Query ran longer than {QUERY_TIMEOUT_S}s and was stopped. "
                "Check every JOIN has an ON condition, and aggregate instead of listing rows.")
    if "prohibited" in message:  # SQLite's message when the authorizer denies reading a column
        return (f"Not allowed: {message}. contacts.email is restricted personal data. "
                "Name the columns you need instead of SELECT *.")
    if "not authorized" in message:  # ...and when it denies the statement itself
        return "Not allowed: only SELECT queries can run (no writes, PRAGMA or ATTACH)."
    return message


def run_query(sql: str) -> dict:
    """Run one SELECT and return {columns, rows, row_count, truncated}, or {error}."""
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + QUERY_TIMEOUT_S
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
        cursor = conn.execute(sql)
        rows = cursor.fetchmany(MAX_ROWS + 1)
        columns = [column[0] for column in cursor.description or []]
    except sqlite3.Error as error:
        # The model can't see an exception. Return something it can reason about and retry from.
        return {"error": _explain(error)}
    finally:
        conn.close()
    return {"columns": columns, "rows": rows[:MAX_ROWS], "row_count": min(len(rows), MAX_ROWS),
            "truncated": len(rows) > MAX_ROWS}
