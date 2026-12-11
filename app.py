"""The web app: a marketing-agency console. One tab per agent, each with a landing page that
already shows its data, plus the multi-agent Assistant:

  Overview             headline numbers, upcoming events, drafts waiting for approval
  Insights Analyst     KPIs, campaigns, platforms and events from marketing.db; ask a question;
                       upload CSV rows into the database
  Customer Researcher  the research corpus (counts, ratings, themes, documents); ask a question;
                       upload reviews, surveys or interviews (embedded into the search index)
  Content Studio       brand voice, saved runs and their drafts, photos, the content calendar;
                       draft posts (optionally with a photo) and approve them
  Assistant            the router (plan, run, combine) across all three, with each step shown

The client and its sample briefs come from data/ui.json, its campaigns and upcoming events from
data/events.json, so the page works for any client. Landing data and uploads: agency/console.py.

    uv run app.py    # then open http://localhost:8000

Needs the marketing database and its mappings (see README), and gcloud credentials for Gemini.
"""

import json
import os
import uuid
from pathlib import Path

import uvicorn
from agents import SQLiteSession
import asyncio
import re

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agency import console
from agency.content import approval
from agency.content.details import NeedsDetails
from agency.content.studio import create_posts
from agency.research import research
from agency.router import AGENT_LABELS, _run_insights, handle

# --- Session Store ---

SESSIONS_DB = "conversations.db"

# --- FastAPI App ---

app = FastAPI()


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


def _step_result(r) -> str:
    """What the page gets for one step. The router drops each draft's revision history (the
    combiner doesn't need it); the page keeps the final version, for its rubric scores and rule
    warnings."""
    if r.agent != "content" or r.data is None:
        return r.output
    data = r.data.model_dump(mode="json")
    for d in data.get("drafts", []):
        final = next((v for v in reversed(d.get("history", [])) if v["text"] == d["text"]), None)
        d["history"] = [final] if final else []
    return json.dumps(data)


class ChatResponse(BaseModel):
    response: str
    session_id: str
    route: str | None = None
    reason: str | None = None
    tool_calls: list[dict]  # one per step the router ran, for the page to show


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "index.html")


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    # Get or create the session. A new SQLiteSession on the same file sees the same history.
    session_id = request.session_id or str(uuid.uuid4())
    session = SQLiteSession(session_id, SESSIONS_DB)

    try:
        turn = await handle(request.message, session)
    except Exception as e:
        # Auth, billing, a model that is not running: show it in the chat, not as a 500.
        return ChatResponse(response=f"Model call failed: {type(e).__name__}: {str(e)[:300]}",
                            session_id=session_id, tool_calls=[])

    # One entry per step: agent is the key the page uses to pick a card (insights, research, content).
    steps = [{"agent": r.agent, "name": AGENT_LABELS[r.agent], "ok": r.ok,
              "args": {"sub_question": r.sub_question, **({"key_facts": r.key_facts} if r.key_facts else {})},
              "result": _step_result(r)}
             for r in turn.results]
    return ChatResponse(response=turn.reply, session_id=session_id, route=turn.plan.route,
                        reason=turn.plan.reason, tool_calls=steps)


@app.post("/clear")
async def clear(session_id: str | None = None):
    if session_id:
        await SQLiteSession(session_id, SESSIONS_DB).clear_session()
    return {"status": "ok"}


# --- Draft approval (human in the loop) ---
# The Content Studio saves every run; a person approves drafts here (same as agency.content.approval).


class ApproveRequest(BaseModel):
    run_id: str
    draft_id: int
    approved_by: str
    text: str | None = None       # an edited version of the draft, rule-checked again
    force: bool = False           # approve a needs_review draft as is


@app.post("/approve")
def approve(request: ApproveRequest):
    try:
        post = approval.approve(request.run_id, request.draft_id, request.approved_by,
                                text=request.text, allow_needs_review=request.force)
    except approval.ApprovalError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return post.model_dump()


@app.get("/scheduled")
def scheduled():
    return [p.model_dump() for p in reversed(approval.scheduled())]


# --- Page config: the client, its campaigns and upcoming events, sample briefs ---

DATA_DIR = Path(__file__).parent / "data"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


@app.get("/config")
def ui_config():
    ui = _read_json(DATA_DIR / "ui.json")
    events = _read_json(DATA_DIR / "events.json")
    return {
        "client": ui.get("client", "Client"),
        "tagline": ui.get("tagline", ""),
        "brand": ui.get("brand", {}),
        "as_of": os.getenv("CONTENT_AS_OF", ui.get("as_of", "")),
        "sample_briefs": ui.get("sample_briefs", []),
        "campaigns": events.get("campaigns", []),
        "upcoming": [e for e in events.get("events", []) if e.get("scheduled")],
        "events": [{k: e.get(k) for k in ("event_id", "name", "event_date", "host_name", "campaign_id", "scheduled")}
                   for e in events.get("events", [])],
    }


# --- Agent pages: landing data, direct questions, uploads (agency/console.py) ---


def _bad_request(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _model_error(agent: str, e: Exception):
    return HTTPException(status_code=502, detail=f"The {agent} failed: {type(e).__name__}: {str(e)[:300]}")


@app.get("/api/overview")
def overview():
    return console.overview()


@app.get("/api/insights")
def insights_page():
    return console.insights_dashboard()


class Question(BaseModel):
    question: str
    doc_type: list[str] | None = None   # research only
    date_from: str | None = None
    date_to: str | None = None


@app.post("/api/insights/ask")
async def insights_ask(q: Question):
    try:
        data, output = await _run_insights(q.question)
    except Exception as e:
        raise _model_error("Insights Analyst", e)
    return json.loads(output) if data is not None else {"answer": output, "sql": []}


class TextUpload(BaseModel):
    filename: str
    content: str                       # the file's text (CSV, JSONL, TXT)
    table: str | None = None           # insights: append to this table instead of creating one
    doc_type: str = "review"           # research
    event_id: str | None = None
    campaign_id: str | None = None


@app.post("/api/insights/upload")
def insights_upload(u: TextUpload):
    return _bad_request(console.upload_table_csv, u.filename, u.content, u.table or None)


@app.get("/api/research")
def research_page():
    return console.research_summary()


@app.get("/api/research/docs")
def research_docs(doc_type: str | None = None, q: str | None = None, theme: str | None = None):
    return console.research_docs(doc_type, q, theme)


@app.get("/api/research/doc/{doc_id}")
def research_doc(doc_id: str):
    d = console.research_doc(doc_id)
    if not d:
        raise HTTPException(status_code=404, detail=f"No document {doc_id}")
    return d


@app.post("/api/research/ask")
async def research_ask(q: Question):
    filters = {k: v for k, v in {"doc_type": q.doc_type or None, "date_from": q.date_from or None,
                                 "date_to": q.date_to or None}.items() if v}
    try:
        r = await asyncio.to_thread(research, q.question, filters or None)
    except Exception as e:
        raise _model_error("Customer Researcher", e)
    return r.model_dump(mode="json")


@app.post("/api/research/upload")
async def research_upload(u: TextUpload):
    # Embedding new documents calls Vertex: keep it off the event loop.
    return await asyncio.to_thread(_bad_request, console.upload_research, u.filename, u.content,
                                   u.doc_type, u.event_id or None, u.campaign_id or None)


@app.post("/api/research/reindex")
async def research_reindex():
    return await asyncio.to_thread(console.reindex)


@app.get("/api/content")
def content_page():
    return console.content_library()


@app.get("/api/content/run/{run_id}")
def content_run(run_id: str):
    try:
        return console.run_for_page(run_id)
    except approval.ApprovalError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/content/run/{run_id}/hide")
def content_hide(run_id: str):
    try:
        console.hide_run(run_id)
    except approval.ApprovalError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"ok": True}


class DraftRequest(BaseModel):
    request: str
    platform: str | None = None
    event_id: str | None = None
    n_drafts: int | None = None
    media_id: str | None = None
    allow_missing: bool = False   # draft an event post even without its date, time or place


@app.post("/api/content/draft")
async def content_draft(d: DraftRequest):
    media = console.media_item(d.media_id)
    try:
        r = await asyncio.to_thread(create_posts, d.request, platform=d.platform or None, event_id=d.event_id or None,
                                    n_drafts=d.n_drafts or None, photo=(media or {}).get("description", ""), allow_missing=d.allow_missing)
    except NeedsDetails as e:
        return {"needs_details": {"question": e.question, "missing": e.missing}}
    except Exception as e:
        raise _model_error("Content Studio", e)
    if media:
        console.attach_media(media["id"], r.run_id)
    return console.run_for_page(r.run_id)


class ImageRequest(BaseModel):
    run_id: str
    draft_id: int
    text: str | None = None   # the caption as edited on the page, if it was
    note: str = ""            # what to change about the last picture


@app.post("/api/content/image")
async def content_image(q: ImageRequest):
    try:
        return await asyncio.to_thread(console.make_draft_image, q.run_id, q.draft_id, q.text, q.note.strip())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise _model_error("image model", e)


@app.get("/content-image/{name}")
def content_image_file(name: str):
    path = console.content_config.IMAGES_DIR / name
    if not re.fullmatch(r"[\w-]+\.jpg", name) or not path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(path)


class MediaUpload(BaseModel):
    filename: str
    data: str                 # base64, with or without a data: URL prefix
    description: str = ""     # left empty, Gemini describes the photo when it can
    tags: str = ""


@app.post("/api/content/media")
async def content_media(m: MediaUpload):
    return await asyncio.to_thread(_bad_request, console.upload_media, m.filename, m.data, m.description, m.tags)


@app.get("/media/{name}")
def media_file(name: str):
    path = console.MEDIA_DIR / name
    if not re.fullmatch(r"[0-9a-f]{10}\.(jpe?g|png|webp|gif)", name) or not path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(path)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
