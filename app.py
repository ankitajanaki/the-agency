"""The web app: a marketing-agency console in front of the router (plan, run, combine). It shows
the route the planner chose, each specialist's output (SQL, research themes and quotes, post
drafts, facts handed between steps) and lets a person approve drafts. The client and its sample
briefs come from data/ui.json, its campaigns and upcoming events from data/events.json, so the page
works for any client.

    uv run app.py    # then open http://localhost:8000

Needs the marketing database and its mappings (see README), and gcloud credentials for Gemini.
"""

import json
import os
import uuid
from pathlib import Path

import uvicorn
from agents import SQLiteSession
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agency.content import approval
from agency.router import AGENT_LABELS, handle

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
        "as_of": os.getenv("CONTENT_AS_OF", ui.get("as_of", "")),
        "sample_briefs": ui.get("sample_briefs", []),
        "campaigns": events.get("campaigns", []),
        "upcoming": [e for e in events.get("events", []) if e.get("scheduled")],
    }


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
