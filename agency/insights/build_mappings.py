"""Build the schema mappings for the marketing database. Run once, offline, after the generator:

    uv run scripts/generate_marketing_data.py
    uv run agency/insights/build_mappings.py            # or add --no-llm to skip model descriptions

Writes data/marketing_mappings.json: the context the Insights Analyst retrieves instead of
guessing at the schema. For every table it records:

  - row count and a description
  - each column's type, nullability and a description, plus one of:
      enum_values  every valid value, for short categorical columns (match these exactly)
      range        min and max, for numbers and dates
      references   the table.column it joins to, for foreign keys
  - notes written by hand, for meaning the data can't show (what NULL clicks means, etc.)

and, for the whole database, the join paths and a glossary of metric definitions, so the
agent computes "cost per conversion" the same way the generator's stories do.

Column profiling and joins come from SQLite itself (PRAGMA table_info / foreign_key_list).
Descriptions come from one model call. Restricted columns (contacts.email) are described,
but no values from them are read, sent to the model, or written to the mappings.
"""

import json
import sqlite3
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"
DB_PATH = DATA / "marketing.db"
MAPPINGS_PATH = DATA / "marketing_mappings.json"
MODEL = "vertex_ai/gemini-3.5-flash-lite"
MAX_ENUM_VALUES = 25

# Personal data the agent may not read. The agent's database connection will also block it.
RESTRICTED_COLUMNS = {("contacts", "email")}

# Free text is never an enum, even when the generator's templates leave few distinct values.
FREE_TEXT_COLUMNS = {("social_posts", "text")}

# --- Hand-written knowledge: meaning the data alone can't show ---

NOTES = {
    ("campaigns", "is_paid"): "1 for paid advertising campaigns, 0 otherwise.",
    ("campaigns", "spend_usd"): "Actual amount spent. budget_usd is the plan; use spend_usd for cost metrics.",
    ("social_posts", "impressions"): "Views. 'Views' or 'reach' in a question means impressions.",
    ("social_posts", "clicks"): "NULL when the platform didn't report clicks (some X and LinkedIn posts). "
                                "Exclude those posts from click-through rate.",
    ("events", "event_date"): "Pre-opening pop-ups happened before the shop opened on 2026-07-10.",
    ("events", "host_name"): "Run leader for run club, DJ for the grand opening party and Friday Night Sessions (dj_night). "
                             "NULL for pop-ups.",
    ("rsvps", "source_platform"): "Where the RSVP came from. Use this, not contacts.source, "
                                  "for 'which platform drives RSVPs'.",
    ("rsvps", "attended"): "1 if the person showed up, 0 if they RSVP'd but didn't come.",
    ("contacts", "source"): "How the contact first heard about the shop.",
    ("contacts", "email"): "Restricted personal data. The analyst cannot read this column.",
    ("conversions", "campaign_id"): "The campaign credited with the conversion.",
    ("conversions", "type"): "first_order = first purchase; loyalty_signup = joined the loyalty program; "
                             "repeat_visit = attended an event at the shop after their first event.",
    ("conversions", "revenue_usd"): "0 for loyalty sign-ups.",
}

GLOSSARY = [
    {"term": "cost per conversion",
     "definition": "A campaign's spend divided by the number of conversions credited to it.",
     "sql": "SELECT c.name, c.spend_usd * 1.0 / COUNT(v.conversion_id) FROM campaigns c "
            "JOIN conversions v ON v.campaign_id = c.campaign_id GROUP BY c.campaign_id"},
    {"term": "ROAS (return on ad spend)",
     "definition": "Revenue credited to a campaign divided by its spend.",
     "sql": "SELECT c.name, SUM(v.revenue_usd) / c.spend_usd FROM campaigns c "
            "JOIN conversions v ON v.campaign_id = c.campaign_id GROUP BY c.campaign_id"},
    {"term": "budget utilization",
     "definition": "spend_usd divided by budget_usd.",
     "sql": "SELECT name, spend_usd / budget_usd FROM campaigns"},
    {"term": "click-through rate (CTR)",
     "definition": "Clicks divided by impressions, only over posts where clicks were reported.",
     "sql": "SELECT platform, SUM(clicks) * 1.0 / SUM(impressions) FROM social_posts "
            "WHERE clicks IS NOT NULL GROUP BY platform"},
    {"term": "engagement rate",
     "definition": "(likes + shares + comments) divided by impressions.",
     "sql": "SELECT platform, SUM(likes + shares + comments) * 1.0 / SUM(impressions) "
            "FROM social_posts GROUP BY platform"},
    {"term": "show-up rate",
     "definition": "Attended RSVPs divided by all RSVPs.",
     "sql": "SELECT e.type, AVG(r.attended) FROM rsvps r JOIN events e ON e.event_id = r.event_id "
            "GROUP BY e.type"},
    {"term": "fill rate",
     "definition": "RSVPs for an event divided by its capacity.",
     "sql": "SELECT e.name, e.event_date, COUNT(r.rsvp_id) * 1.0 / e.capacity FROM events e "
            "LEFT JOIN rsvps r ON r.event_id = e.event_id GROUP BY e.event_id"},
    {"term": "repeat visit",
     "definition": "A conversion of type 'repeat_visit': a contact attending an event at the shop "
                   "after the first event they attended.",
     "sql": "SELECT c.name, COUNT(*) FROM conversions v JOIN campaigns c ON c.campaign_id = v.campaign_id "
            "WHERE v.type = 'repeat_visit' GROUP BY c.name"},
]


# --- 1. Profile the database ---

def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def profile_column(conn, table, column, declared_type, not_null, is_pk, fk) -> dict:
    info = {"name": column, "type": declared_type, "nullable": not not_null and not is_pk}
    if is_pk:
        info["primary_key"] = True
    if fk:
        info["references"] = f"{fk['table']}.{fk['to']}"
    if (table, column) in RESTRICTED_COLUMNS:
        info["restricted"] = True
        return info  # read nothing from it

    t, c = quote(table), quote(column)
    total, non_null, distinct = conn.execute(f"SELECT COUNT(*), COUNT({c}), COUNT(DISTINCT {c}) FROM {t}").fetchone()
    if total > non_null:
        info["null_count"] = total - non_null
    if is_pk or fk:
        return info

    if column.endswith("_date") or column.endswith("_at"):
        info["format"] = "YYYY-MM-DD" if column.endswith("_date") else "YYYY-MM-DD HH:MM:SS"
        info["range"] = list(conn.execute(f"SELECT MIN({c}), MAX({c}) FROM {t}").fetchone())
    elif declared_type in ("INTEGER", "REAL"):
        values = {row[0] for row in conn.execute(f"SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL")}
        if values <= {0, 1}:
            info["enum_values"] = [0, 1]
        else:
            info["range"] = list(conn.execute(f"SELECT MIN({c}), MAX({c}) FROM {t}").fetchone())
    elif distinct <= MAX_ENUM_VALUES and (table, column) not in FREE_TEXT_COLUMNS:
        info["enum_values"] = [row[0] for row in conn.execute(
            f"SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL ORDER BY {c}")]
    else:
        # Samples help the model describe the column. They're dropped before writing the mappings.
        info["samples"] = [row[0] for row in conn.execute(
            f"SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL LIMIT 5")]
    return info


def profile(conn: sqlite3.Connection) -> list[dict]:
    tables = []
    names = [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
    for table in names:
        fks = {row[3]: {"table": row[2], "to": row[4]}
               for row in conn.execute(f"PRAGMA foreign_key_list({quote(table)})")}
        columns = [
            profile_column(conn, table, name, ctype, notnull, pk, fks.get(name))
            for _, name, ctype, notnull, _, pk in conn.execute(f"PRAGMA table_info({quote(table)})")
        ]
        row_count = conn.execute(f"SELECT COUNT(*) FROM {quote(table)}").fetchone()[0]
        tables.append({"name": table, "row_count": row_count, "columns": columns})
    return tables


# --- 2. Describe tables and columns with the model ---

def describe(tables: list[dict]) -> dict:
    import litellm  # only needed for this step

    context = [
        {"table": t["name"], "row_count": t["row_count"],
         "columns": [{**c, **({"note": NOTES[(t["name"], c["name"])]} if (t["name"], c["name"]) in NOTES else {})}
                     for c in t["columns"]]}
        for t in tables
    ]
    prompt = (
        "This is the marketing database of a new coffee shop in New York, MarketMind Coffee, which "
        "opened on 2026-07-10. Below are its tables with each column's type and either its valid "
        "values, its range, samples, or the column it references, plus notes from the team.\n\n"
        "Write a concise one-sentence description of what each table holds and what each column "
        "represents, for an analyst writing SQL. Use the notes. Don't just list the values.\n\n"
        'Return JSON: {"tables": {"<table>": {"description": "...", "columns": {"<column>": "..."}}}}\n\n'
        + json.dumps(context, default=str)
    )
    response = litellm.completion(
        model=MODEL,
        vertex_location="global",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    return json.loads(response.choices[0].message.content).get("tables", {})


# --- 3. Assemble and write ---

def main() -> None:
    if not DB_PATH.exists():
        raise SystemExit(f"No {DB_PATH.name}. Run `uv run scripts/generate_marketing_data.py` first.")
    use_llm = "--no-llm" not in sys.argv

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        tables = profile(conn)
    finally:
        conn.close()

    descriptions = describe(tables) if use_llm else {}

    for table in tables:
        described = descriptions.get(table["name"], {})
        table["description"] = described.get("description", "")
        column_descriptions = described.get("columns", {})
        for column in table["columns"]:
            column.pop("samples", None)
            column["description"] = column_descriptions.get(column["name"], "")
            if (table["name"], column["name"]) in NOTES:
                column["notes"] = NOTES[(table["name"], column["name"])]
        # Put description right after the name, for readability.
        table_order = ["name", "description", "row_count", "columns"]
        table.update({k: table.pop(k) for k in table_order})

    joins = [
        f"{t['name']}.{c['name']} = {c['references']}"
        for t in tables for c in t["columns"] if "references" in c
    ]
    mappings = {
        "database": DB_PATH.name,
        "dialect": "sqlite",
        "tables": tables,
        "joins": joins,
        "glossary": GLOSSARY,
        "restricted_columns": [f"{t}.{c}" for t, c in sorted(RESTRICTED_COLUMNS)],
    }
    MAPPINGS_PATH.write_text(json.dumps(mappings, indent=2, default=str))

    missing = [f"{t['name']}.{c['name']}" for t in tables for c in t["columns"] if not c["description"]]
    print(f"Wrote {MAPPINGS_PATH.relative_to(DATA.parent)}: {len(tables)} tables, "
          f"{sum(len(t['columns']) for t in tables)} columns, {len(joins)} joins, {len(GLOSSARY)} glossary terms")
    if use_llm and missing:
        print(f"Warning: the model gave no description for {len(missing)} columns: {', '.join(missing)}")


if __name__ == "__main__":
    main()
