"""Data and uploads for the web console (app.py): what each agent's page shows before anyone asks
a question, and the files people add from the page.

Landing data
    overview()            headline numbers across the three agents
    insights_dashboard()  KPIs, campaigns, platforms, events and monthly conversions from marketing.db
    research_summary()    the corpus: counts, ratings, tagged themes, latest documents, index status
    research_docs()       browse the corpus
    content_library()     brand voice, recent studio runs, photos

Uploads (the page sends file contents as JSON, so no multipart dependency is needed)
    upload_table_csv()    CSV rows into marketing.db: appended to an existing table, or a new table
    upload_research()     reviews, surveys or interviews (CSV, JSONL or plain text) into
                          data/research/uploads.jsonl, then embedded into the search index
    upload_media()        a photo for the Content Studio, described by Gemini when it can be

Nothing here is specific to one client: the queries use the shared marketing schema (campaigns,
social_posts, events, rsvps, contacts, conversions) and the client comes from data/ui.json.
"""

import base64
import csv
import io
import json
import re
import sqlite3
import threading
import uuid
from array import array
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from .content import approval, images
from .content import config as content_config
from .content.schema import ContentResponse
from .insights.db import DB_PATH
from .research import config as research_config

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MEDIA_DIR = content_config.CONTENT_DIR / "media"          # git-ignored with the rest of data/content
MEDIA_INDEX = MEDIA_DIR / "media.json"
UPLOADS_PATH = research_config.UPLOADS_PATH

_lock = threading.Lock()  # uploads write files: one at a time


# --- helpers ---

def _db():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(sql: str, args=()) -> list[dict]:
    if not DB_PATH.exists():
        return []
    conn = _db()
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    except sqlite3.Error:
        return []  # a table this client's database doesn't have
    finally:
        conn.close()


def _one(sql: str, args=()) -> dict:
    rows = _rows(sql, args)
    return rows[0] if rows else {}


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text()) if path.exists() else default
    except (OSError, json.JSONDecodeError):
        return default


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40] or "upload"


# --- Insights Analyst ---

def tables() -> list[dict]:
    out = []
    for t in _rows("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        n = _one(f'SELECT COUNT(*) AS n FROM "{t["name"]}"').get("n", 0)
        cols = [c["name"] for c in _rows(f'PRAGMA table_info("{t["name"]}")')]
        out.append({"name": t["name"], "rows": n, "columns": [c for c in cols if c != "email"]})
    return out


def _known_to_analyst() -> set[str]:
    mappings = _read_json(DATA / "marketing_mappings.json", {})
    return {t["name"] for t in mappings.get("tables", [])}


def insights_dashboard() -> dict:
    kpis = {
        **_one("SELECT ROUND(SUM(spend_usd), 0) AS spend, ROUND(SUM(budget_usd), 0) AS budget, COUNT(*) AS campaigns FROM campaigns"),
        **_one("SELECT COUNT(*) AS conversions, ROUND(SUM(revenue_usd), 0) AS revenue FROM conversions"),
        **_one("SELECT COUNT(*) AS contacts FROM contacts"),
        **_one("SELECT COUNT(*) AS rsvps, ROUND(AVG(attended) * 100.0, 1) AS show_up_pct FROM rsvps"),
        **_one("SELECT SUM(impressions) AS impressions, COUNT(*) AS posts FROM social_posts"),
        **_one("SELECT MIN(d) AS data_from, MAX(d) AS data_to FROM ("
               "SELECT MIN(converted_at) AS d FROM conversions UNION ALL SELECT MAX(converted_at) FROM conversions "
               "UNION ALL SELECT MIN(posted_at) FROM social_posts)"),
    }
    campaigns = _rows("""
        SELECT c.campaign_id, c.name, c.channel, c.goal, c.start_date, c.end_date, c.budget_usd, c.spend_usd,
               COUNT(v.conversion_id) AS conversions, ROUND(COALESCE(SUM(v.revenue_usd), 0), 0) AS revenue,
               ROUND(c.spend_usd / NULLIF(COUNT(v.conversion_id), 0), 2) AS cost_per_conversion
        FROM campaigns c LEFT JOIN conversions v ON v.campaign_id = c.campaign_id
        GROUP BY c.campaign_id ORDER BY c.start_date""")
    platforms = _rows("""
        SELECT platform, COUNT(*) AS posts, SUM(impressions) AS impressions, SUM(clicks) AS clicks,
               ROUND((SUM(likes) + SUM(shares) + SUM(comments)) * 100.0 / NULLIF(SUM(impressions), 0), 2) AS engagement_pct,
               ROUND(SUM(clicks) * 100.0 / NULLIF(SUM(CASE WHEN clicks IS NOT NULL THEN impressions END), 0), 2) AS ctr_pct
        FROM social_posts GROUP BY platform ORDER BY impressions DESC""")
    events = _rows("""
        SELECT e.event_id, e.name, e.event_date, e.type, e.host_name, e.capacity,
               COUNT(r.rsvp_id) AS rsvps, COALESCE(SUM(r.attended), 0) AS attended
        FROM events e LEFT JOIN rsvps r ON r.event_id = e.event_id
        GROUP BY e.event_id ORDER BY e.event_date DESC LIMIT 12""")
    monthly = _rows("""
        SELECT strftime('%Y-%m', converted_at) AS month, COUNT(*) AS conversions, ROUND(SUM(revenue_usd), 0) AS revenue
        FROM conversions GROUP BY month ORDER BY month""")
    by_type = _rows("SELECT type, COUNT(*) AS n, ROUND(SUM(revenue_usd), 0) AS revenue FROM conversions GROUP BY type ORDER BY n DESC")
    known = _known_to_analyst()
    tbls = [{**t, "known_to_analyst": t["name"] in known} for t in tables()]
    return {"kpis": kpis, "campaigns": campaigns, "platforms": platforms, "events": events,
            "monthly": monthly, "conversion_types": by_type, "tables": tbls,
            "database": DB_PATH.exists()}


def _column_type(seen: set) -> str:
    """INTEGER if every value is an int, REAL if all are numbers, otherwise TEXT."""
    if seen and seen <= {int}:
        return "INTEGER"
    if seen and seen <= {int, float}:
        return "REAL"
    return "TEXT"


def _coerce(v: str):
    v = v.strip()
    if v == "":
        return None
    for cast in (int, float):
        try:
            return cast(v)
        except ValueError:
            pass
    return v


def upload_table_csv(filename: str, text: str, table: str | None = None) -> dict:
    """Add CSV rows to marketing.db. With `table`, the CSV's columns must all exist in that table
    and the rows are appended (the table's own constraints still apply: a bad row rolls back the
    whole upload). Without it, a new table named after the file is created."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames:
        raise ValueError("The CSV has no header row.")
    cols = [c.strip() for c in reader.fieldnames if c and c.strip()]
    rows = [{c.strip(): _coerce(v or "") for c, v in r.items() if c and c.strip()} for r in reader]
    if not rows:
        raise ValueError("The CSV has a header but no rows.")
    if not DB_PATH.exists():
        raise ValueError("No marketing database yet. Run scripts/generate_marketing_data.py first.")
    with _lock:
        conn = sqlite3.connect(DB_PATH)
        try:
            existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            created = False
            if table:
                if table not in existing:
                    raise ValueError(f"No table '{table}' in the database.")
                have = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
                extra = [c for c in cols if c not in have]
                if extra:
                    raise ValueError(f"These columns aren't in {table}: {', '.join(extra)}. "
                                     f"Its columns are: {', '.join(have)}.")
            else:
                table = "upload_" + _slug(Path(filename).stem)
                if table in existing:
                    raise ValueError(f"A table named {table} already exists. Pick it as the target to append, or rename the file.")
                types = {c: _column_type({type(r[c]) for r in rows if r.get(c) is not None}) for c in cols}
                conn.execute(f'CREATE TABLE "{table}" (' + ", ".join(f'"{c}" {types[c]}' for c in cols) + ")")
                created = True
            conn.executemany(f'INSERT INTO "{table}" (' + ", ".join(f'"{c}"' for c in cols) + ") VALUES (" +
                             ", ".join("?" for _ in cols) + ")", [[r.get(c) for c in cols] for r in rows])
            conn.commit()
        except sqlite3.Error as e:
            conn.rollback()
            raise ValueError(f"Nothing was added: {e}") from e
        finally:
            conn.close()
    note = ("New table. The Insights Analyst sees it after you rebuild its schema map: "
            "uv run agency/insights/build_mappings.py, then restart the app.") if created else \
           "Rows appended. The Insights Analyst can query them now."
    return {"table": table, "rows_added": len(rows), "created": created, "columns": cols,
            "preview": rows[:5], "note": note}


# --- Customer Researcher ---

def _documents() -> list[dict]:
    from .research.corpus import load_documents
    return load_documents()


def index_status() -> dict:
    """Is the search index in step with the corpus? (Uploads are embedded as they arrive; this
    catches the case where embedding failed, e.g. no gcloud credentials.)"""
    from .research.corpus import chunk_documents
    from .research.search import _corpus_hash

    meta = _read_json(research_config.INDEX_DIR / "meta.json", None)
    if meta is None:
        return {"ok": False, "message": "No search index yet. Run: uv run scripts/build_research_index.py"}
    if meta.get("corpus_hash") != _corpus_hash(chunk_documents(_documents())):
        return {"ok": False, "message": "Some documents aren't in the search index yet. Use 'Index now', "
                                        "or run: uv run scripts/build_research_index.py"}
    return {"ok": True, "message": f"Search index is up to date ({len(meta.get('chunk_ids', []))} passages)."}


def research_summary() -> dict:
    docs = _documents()
    by_type: dict[str, int] = {}
    for d in docs:
        by_type[d["doc_type"]] = by_type.get(d["doc_type"], 0) + 1
    ratings = [d["rating"] for d in docs if isinstance(d.get("rating"), (int, float))]
    dist = {str(s): sum(1 for r in ratings if round(r) == s) for s in range(1, 6)}
    labels = _read_json(DATA / "research" / "corpus_labels.json", {})
    themes = sorted(((t, len(ids)) for t, ids in labels.get("themes", {}).items()), key=lambda x: -x[1])
    latest = sorted(docs, key=lambda d: d.get("date") or "", reverse=True)[:8]
    uploaded = sum(1 for d in docs if d.get("uploaded"))
    return {
        "total": len(docs), "by_type": by_type, "uploaded": uploaded,
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None, "rating_dist": dist,
        "themes": [{"theme": t, "docs": n} for t, n in themes[:12]],
        "latest": [_doc_card(d) for d in latest], "index": index_status(),
        "date_from": min((d["date"] for d in docs if d.get("date")), default=None),
        "date_to": max((d["date"] for d in docs if d.get("date")), default=None),
    }


def _doc_card(d: dict) -> dict:
    return {k: d.get(k) for k in ("doc_id", "doc_type", "date", "title", "rating", "event_id", "campaign_id", "neighborhood")} | \
           {"snippet": (d.get("text") or "")[:260], "uploaded": bool(d.get("uploaded"))}


def research_docs(doc_type: str | None = None, q: str | None = None, theme: str | None = None, limit: int = 40) -> dict:
    docs = _documents()
    if doc_type:
        docs = [d for d in docs if d["doc_type"] == doc_type]
    if theme:
        ids = set(_read_json(DATA / "research" / "corpus_labels.json", {}).get("themes", {}).get(theme, []))
        docs = [d for d in docs if d["doc_id"] in ids]
    if q:
        words = q.lower().split()
        docs = [d for d in docs if all(w in (d.get("title", "") + " " + d.get("text", "")).lower() for w in words)]
    docs = sorted(docs, key=lambda d: d.get("date") or "", reverse=True)
    return {"count": len(docs), "docs": [_doc_card(d) for d in docs[:limit]]}


def research_doc(doc_id: str) -> dict | None:
    return next((d for d in _documents() if d["doc_id"] == doc_id), None)


def _parse_research(filename: str, text: str, doc_type: str) -> list[dict]:
    """CSV (a 'text' column, plus any of title, date, rating, doc_type, event_id, campaign_id,
    neighborhood), JSONL (the same fields), or plain text (one document per blank-line-separated
    block; a whole interview transcript as one document if doc_type is interview)."""
    name = filename.lower()
    if name.endswith(".csv"):
        rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
        key = next((k for k in (rows[0].keys() if rows else []) if k and k.strip().lower() in
                    ("text", "review", "comment", "body", "response", "feedback")), None)
        if not key:
            raise ValueError("The CSV needs a column with the text: text, review, comment, body, response or feedback.")
        out = [{**{k.strip().lower(): v for k, v in r.items() if k}, "text": r[key]} for r in rows if (r.get(key) or "").strip()]
    elif name.endswith((".jsonl", ".json")):
        out = [json.loads(line) for line in text.splitlines() if line.strip()] if name.endswith(".jsonl") else json.loads(text)
        out = out if isinstance(out, list) else [out]
    else:
        blocks = [text.strip()] if doc_type == "interview" else [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
        out = [{"text": b} for b in blocks]
    return out


def upload_research(filename: str, text: str, doc_type: str = "review", event_id: str | None = None,
                    campaign_id: str | None = None, embed: bool = True) -> dict:
    raw = _parse_research(filename, text, doc_type)
    if not raw:
        raise ValueError("No documents found in the file.")
    with _lock:
        existing = _documents()
        n = sum(1 for d in existing if d.get("uploaded"))
        today = datetime.now().date().isoformat()
        new = []
        for r in raw:
            n += 1
            dt = (r.get("doc_type") or doc_type or "review").strip().lower()
            if dt not in ("review", "survey", "interview"):
                dt = "review"
            rating = _coerce(str(r.get("rating") or ""))
            new.append({
                "doc_id": f"UPL-{n:04d}", "doc_type": dt, "date": (r.get("date") or today)[:10],
                "city": r.get("city"), "neighborhood": r.get("neighborhood") or None,
                "event_id": r.get("event_id") or event_id or None, "campaign_id": r.get("campaign_id") or campaign_id or None,
                "title": r.get("title") or f"Uploaded {dt}: {Path(filename).stem}",
                "rating": rating if isinstance(rating, (int, float)) else None,
                "text": str(r["text"]).strip(), "uploaded": True, "source_file": filename,
            })
        UPLOADS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with UPLOADS_PATH.open("a") as f:
            for d in new:
                f.write(json.dumps(d) + "\n")
    result = {"added": len(new), "doc_ids": [d["doc_id"] for d in new], "preview": [_doc_card(d) for d in new[:5]]}
    result["index"] = reindex() if embed else index_status()
    return result


def reindex() -> dict:
    """Embed only the passages the index doesn't have yet, append them, and reload the index the
    researcher uses. Falls back to reporting the index as stale if embedding fails."""
    from .research import researcher, vertex
    from .research.corpus import chunk_documents
    from .research.search import _corpus_hash

    with _lock:
        meta_path = research_config.INDEX_DIR / "meta.json"
        meta = _read_json(meta_path, None)
        chunks = chunk_documents(_documents())
        if meta is None:
            return {"ok": False, "message": "No search index yet. Run: uv run scripts/build_research_index.py"}
        have = meta["chunk_ids"]
        if [c.chunk_id for c in chunks[:len(have)]] != have:
            return {"ok": False, "message": "The corpus changed in the middle, not just at the end. "
                                            "Run: uv run scripts/build_research_index.py"}
        todo = chunks[len(have):]
        if todo:
            try:
                vectors = vertex.embed([c.index_text for c in todo], "RETRIEVAL_DOCUMENT")
            except Exception as e:  # no gcloud credentials, quota, ...
                return {"ok": False, "message": f"Saved, but not searchable yet: embedding failed ({type(e).__name__}: "
                                                f"{str(e)[:160]}). Fix that, then use 'Index now'."}
            flat = array("f")
            for v in vectors:
                flat.extend(v)
            with (research_config.INDEX_DIR / "vectors.f32").open("ab") as f:
                f.write(flat.tobytes())
        meta.update({"corpus_hash": _corpus_hash(chunks), "chunk_ids": [c.chunk_id for c in chunks]})
        meta_path.write_text(json.dumps(meta))
        researcher.get_index.cache_clear()
    return {"ok": True, "message": f"Indexed {len(todo)} new passage(s). The researcher can use them now."}


# --- Content Studio ---

def _media() -> list[dict]:
    return _read_json(MEDIA_INDEX, [])


def media_item(media_id: str | None) -> dict | None:
    return next((m for m in _media() if m["id"] == media_id), None) if media_id else None


class _PhotoNotes(BaseModel):
    description: str
    alt_text: str


def _describe_photo(data: bytes, mime: str) -> _PhotoNotes | None:
    try:
        from google.genai import types

        from .research import vertex
        resp = vertex.client(content_config.LLM_LOCATION).models.generate_content(
            model=content_config.LLM_MODEL,
            contents=[types.Part.from_bytes(data=data, mime_type=mime),
                      "Describe this photo for a social media team in one or two sentences: what and who is in it, "
                      "the setting and the mood. Then write alt text of at most 120 characters."],
            config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=_PhotoNotes,
                                               temperature=0.0))
        return resp.parsed or _PhotoNotes.model_validate_json(resp.text)
    except Exception:
        return None  # no credentials or the model can't see images: the person writes it


def upload_media(filename: str, data_b64: str, description: str = "", tags: str = "") -> dict:
    data = base64.b64decode(data_b64.split(",", 1)[-1])
    ext = Path(filename).suffix.lower()
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(ext)
    if not mime:
        raise ValueError("Photos must be JPG, PNG, WebP or GIF.")
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Photos must be 8 MB or smaller.")
    media_id = uuid.uuid4().hex[:10]
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    (MEDIA_DIR / f"{media_id}{ext}").write_bytes(data)
    alt = ""
    if not description.strip():
        notes = _describe_photo(data, mime)
        if notes:
            description, alt = notes.description, notes.alt_text
    item = {"id": media_id, "file": f"{media_id}{ext}", "name": filename, "description": description.strip(),
            "alt_text": alt, "tags": [t.strip() for t in tags.split(",") if t.strip()],
            "uploaded_at": datetime.now().isoformat(timespec="seconds"), "runs": []}
    with _lock:
        items = _media()
        items.insert(0, item)
        MEDIA_INDEX.write_text(json.dumps(items, indent=2))
    return item


def attach_media(media_id: str, run_id: str) -> None:
    with _lock:
        items = _media()
        for m in items:
            if m["id"] == media_id and run_id not in m["runs"]:
                m["runs"].append(run_id)
        MEDIA_INDEX.write_text(json.dumps(items, indent=2))


def media_for_run(run_id: str) -> dict | None:
    return next((m for m in _media() if run_id in m.get("runs", [])), None)


def make_draft_image(run_id: str, draft_id: int, text: str | None = None, note: str = "") -> dict:
    """Make the picture for one saved draft, on the run's inspiration photo if it has one."""
    if not re.fullmatch(r"[\w-]+", run_id):
        raise ValueError("Not a run id.")
    try:
        run = approval.load_run(run_id)
    except approval.ApprovalError as e:
        raise ValueError(str(e))
    draft = next((d for d in run.drafts if d.draft_id == draft_id), None)
    if draft is None:
        raise ValueError(f"Run {run_id} has no draft {draft_id}.")
    m = media_for_run(run_id)
    photo = {"path": MEDIA_DIR / m["file"], "description": m.get("description", "")} if m else None
    data, alt = images.make(run, draft, text=text, photo=photo, note=note)
    name, alt = images.save(run_id, draft_id, data, alt)
    return {"image": name, "alt_text": alt}


HIDDEN_RUNS = content_config.RUNS_DIR.parent / "hidden_runs.json"


def hidden_runs() -> set[str]:
    return set(_read_json(HIDDEN_RUNS, []))


def hide_run(run_id: str) -> None:
    """Take a run off the console. The run file stays on disk; delete the id from hidden_runs.json to bring it back."""
    approval.load_run(run_id)  # raises ApprovalError for an unknown run
    HIDDEN_RUNS.write_text(json.dumps(sorted(hidden_runs() | {run_id}), indent=2))


def runs(limit: int = 12) -> list[dict]:
    out, hidden = [], hidden_runs()
    paths = [p for p in sorted(content_config.RUNS_DIR.glob("*.json"), reverse=True) if p.stem not in hidden]
    for path in paths[:limit]:
        try:
            r = ContentResponse.model_validate_json(path.read_text())
        except Exception:
            continue
        m = media_for_run(r.run_id)
        out.append({"run_id": r.run_id, "platform": r.brief.platform, "event_id": r.brief.event_id,
                    "request": r.brief.request or r.brief.goal, "confidence": r.confidence,
                    "drafts": len(r.drafts), "passed": sum(d.status == "passed" for d in r.drafts),
                    "created": datetime.strptime(r.run_id[:15], "%Y%m%d-%H%M%S").isoformat(timespec="minutes"),
                    "media": m["file"] if m else None})
    return out


def run_for_page(run_id: str) -> dict:
    """A saved run as the page shows it: each draft keeps only its final version (scores, warnings)."""
    data = approval.load_run(run_id).model_dump(mode="json")
    for d in data.get("drafts", []):
        final = next((v for v in reversed(d.get("history", [])) if v["text"] == d["text"]), None)
        d["history"] = [final] if final else []
    m = media_for_run(run_id)
    data["media"] = m
    scheduled_ids = {p.post_id for p in approval.scheduled()}
    for d in data.get("drafts", []):
        d["scheduled"] = f"{run_id}-{d['draft_id']}" in scheduled_ids
    return data


def _md_section(text: str, limit: int = 1400) -> str:
    return text.strip()[:limit]


def content_library() -> dict:
    brand_dir = content_config.BRAND_DIR
    voice = (brand_dir / "brand_voice.md").read_text() if (brand_dir / "brand_voice.md").exists() else ""
    platform = (brand_dir / "platform_rules.md").read_text() if (brand_dir / "platform_rules.md").exists() else ""
    compliance = (brand_dir / "compliance_rules.md").read_text() if (brand_dir / "compliance_rules.md").exists() else ""
    examples = []
    ex_path = brand_dir / "example_posts.jsonl"
    if ex_path.exists():
        examples = [json.loads(line) for line in ex_path.read_text().splitlines() if line.strip()][:6]
    return {"brand_voice": _md_section(voice, 6000), "platform_rules": _md_section(platform, 3000),
            "compliance_rules": _md_section(compliance, 3000), "examples": examples,
            "runs": runs(), "media": _media(), "scheduled": [p.model_dump() for p in reversed(approval.scheduled())]}


# --- Overview ---

def overview() -> dict:
    k = insights_dashboard()["kpis"] if DB_PATH.exists() else {}
    docs = _documents() if research_config.CORPUS_PATH.exists() else []
    rs = runs(50)
    sched = approval.scheduled()
    pending = sum(r["drafts"] for r in rs) - len({(p.run_id, p.draft_id) for p in sched if p.run_id in {r["run_id"] for r in rs}})
    return {
        "insights": {"spend": k.get("spend"), "revenue": k.get("revenue"), "conversions": k.get("conversions"),
                     "show_up_pct": k.get("show_up_pct"), "contacts": k.get("contacts"), "data_to": k.get("data_to")},
        "research": {"documents": len(docs), "uploaded": sum(1 for d in docs if d.get("uploaded")),
                     "reviews": sum(1 for d in docs if d["doc_type"] == "review")},
        "content": {"runs": len(rs), "drafts_waiting": max(pending, 0), "scheduled": len(sched), "photos": len(_media())},
        "recent_runs": rs[:4],
        "scheduled": [p.model_dump() for p in reversed(sched)][:4],
    }
