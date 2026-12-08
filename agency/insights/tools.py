"""The Insights Analyst's tools: schema lookup, entity matching, and SQL.

The agent works in this order: list_tables -> describe_table -> find_entity (when the
question names something) -> run_sql, retrying run_sql when a query returns an error.
"""

import json
import re
from difflib import SequenceMatcher

from agents import ToolGuardrailFunctionOutput, function_tool, tool_input_guardrail

from .db import load_mappings, run_query

MAPPINGS = load_mappings()
TABLES = {table["name"]: table for table in MAPPINGS["tables"]}


# --- Schema ---

@function_tool
def list_tables() -> str:
    """List the marketing database's tables (name, description, row count) and how they join.

    Call this first.
    """
    return json.dumps({
        "tables": [{"name": t["name"], "description": t["description"], "row_count": t["row_count"]}
                   for t in MAPPINGS["tables"]],
        "joins": MAPPINGS["joins"],
    })


@function_tool
def describe_table(table: str) -> str:
    """Get a table's columns: type, description, notes, and either valid values or a range.

    Call this for every table before querying it. Filter enum columns with their exact
    enum_values: comparisons are case-sensitive.

    Args:
        table: The table name, e.g. 'social_posts'.
    """
    if table not in TABLES:
        return json.dumps({"error": f"No table '{table}'. Tables: {', '.join(TABLES)}"})
    return json.dumps({"table": table, "columns": TABLES[table]["columns"]}, default=str)


# --- Entity matching ---

# Which column's values each kind of entity is matched against.
ENTITY_COLUMNS = {
    "campaign": [("campaigns", "name")],
    "event": [("events", "name"), ("events", "type")],
    "host": [("events", "host_name")],
    "neighborhood": [("contacts", "neighborhood")],
    "platform": [("social_posts", "platform"), ("rsvps", "source_platform"), ("contacts", "source")],
}

# Informal names people use that string similarity won't catch.
ALIASES = {
    "twitter": "x", "ig": "instagram", "insta": "instagram", "tik tok": "tiktok",
    "bed stuy": "Bedford-Stuyvesant", "bedstuy": "Bedford-Stuyvesant", "fidi": "Financial District",
    "ues": "Upper East Side", "uws": "Upper West Side", "les": "Lower East Side",
    "billyburg": "Williamsburg",
}

# Words that describe the kind of thing, not which one: "the teaser ads" means "teaser".
STOPWORDS = {"the", "a", "an", "our", "campaign", "campaigns", "event", "events", "ad", "ads"}


def _tokens(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if w and w not in STOPWORDS}


def _score(query: str, candidate: str) -> float:
    """The better of whole-string similarity (catches typos) and word overlap (catches partial names)."""
    similarity = SequenceMatcher(None, query.lower(), candidate.lower()).ratio()
    words = _tokens(query)
    overlap = len(words & _tokens(candidate)) / len(words) if words else 0.0
    return max(similarity, overlap)


def _candidates(kind: str) -> list[tuple[str, str]]:
    """(value, 'table.column') pairs for a kind of entity, from the mappings' enum values."""
    pairs = []
    for table, column in ENTITY_COLUMNS[kind]:
        info = next(c for c in TABLES[table]["columns"] if c["name"] == column)
        pairs += [(value, f"{table}.{column}") for value in info.get("enum_values", [])]
    return pairs


@function_tool
def find_entity(text: str, kind: str) -> str:
    """Match a name from the question to the exact value stored in the database.

    Use it whenever the question names a campaign, event, host, neighborhood or platform,
    e.g. 'the teaser ads', 'run club', 'Bed Stuy', 'Twitter'. Filter on the returned value.

    Args:
        text: The name as the user wrote it.
        kind: One of 'campaign', 'event', 'host', 'neighborhood', 'platform', or 'any'.
    """
    kind = kind.strip().lower()
    kind = kind[:-1] if kind.endswith("s") and kind[:-1] in ENTITY_COLUMNS else kind  # 'campaigns' -> 'campaign'
    kinds = list(ENTITY_COLUMNS) if kind == "any" else [kind]
    if any(k not in ENTITY_COLUMNS for k in kinds):
        return json.dumps({"error": f"Unknown kind '{kind}'. Use one of: {', '.join(ENTITY_COLUMNS)}, any"})

    target = ALIASES.get(text.strip().lower(), text)
    matches = []
    for k in kinds:
        for value, column in _candidates(k):
            score = _score(target, str(value))
            if score >= 0.5:
                matches.append({"value": value, "kind": k, "column": column, "score": round(score, 2)})
    matches.sort(key=lambda m: -m["score"])
    if not matches:
        return json.dumps({"matches": [], "note": f"Nothing matches '{text}'. It may not be in the data."})

    # Several different values matching equally well means the name is ambiguous. Say so
    # explicitly: the model reliably acts on a flag, less reliably on noticing a tie itself.
    best = matches[0]["score"]
    # Ties only count within one column: 'run club' matching both events.type 'run_club' and
    # events.name 'Saturday Run Club' is one thing stored twice, not two candidates.
    tied = list(dict.fromkeys(m["value"] for m in matches if m["score"] == best and m["column"] == matches[0]["column"]))
    if len(tied) > 1:
        return json.dumps({
            "matches": matches[:6],
            "ambiguous": True,
            "note": f"'{text}' matches {len(tied)} {matches[0]['kind']}s equally well: {', '.join(map(str, tied))}. "
                    "Answer for each of them, or pick one and say in the answer that you did.",
        })
    return json.dumps({"matches": matches[:6]})


# --- SQL ---

@tool_input_guardrail
def check_sql(data) -> ToolGuardrailFunctionOutput:
    """Reject queries that would fail or break a rule, with a message the model can fix them from.

    The database connection enforces the same rules. This just explains them sooner.
    """
    query = json.loads(data.context.tool_arguments or "{}").get("query", "")
    body = re.sub(r"^\s*(--[^\n]*\n\s*)*", "", query).lower()  # skip leading comments
    if not body.startswith(("select", "with")):
        return ToolGuardrailFunctionOutput.reject_content("Rejected: only SELECT queries (optionally starting with WITH) can run.")
    if re.search(r"\bemail\b", query, re.IGNORECASE):
        return ToolGuardrailFunctionOutput.reject_content(
            "Rejected: contacts.email is restricted personal data. Answer without it, e.g. count contacts instead.")
    if re.search(r"[!=<>]+\s*'(na|null|none|nan)'", query, re.IGNORECASE):
        return ToolGuardrailFunctionOutput.reject_content("Rejected: missing values are NULL, not a string. Use IS NULL / IS NOT NULL.")
    return ToolGuardrailFunctionOutput.allow()


@function_tool(tool_input_guardrails=[check_sql])
def run_sql(query: str) -> str:
    """Run one SQLite SELECT query on the marketing database and return the results (max 100 rows).

    If the result has an 'error', fix the query and try again.

    Args:
        query: A single SQLite SELECT statement.
    """
    return json.dumps(run_query(query), default=str)


TOOLS = [list_tables, describe_table, find_entity, run_sql]
