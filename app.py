"""The web app: a marketing-agency console in front of the router. It shows each specialist's
output (SQL, research themes and quotes, post drafts) and lets a person approve drafts. The client
and its sample briefs come from data/ui.json, its campaigns and upcoming events from data/events.json,
so the page works for any client.

    uv run app.py    # then open http://localhost:8000

Needs the marketing database and its mappings (see README), and gcloud credentials for Gemini.
"""

import json
import os
import uuid
from pathlib import Path

import uvicorn
from agents import RunHooks, Runner, SQLiteSession
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agency.content import approval
from agency.router import MAX_TURNS, router_agent


class RecordToolCalls(RunHooks):
    """Records each specialist the router calls, for the page to show.

    Make a new one per request: it holds this run's calls.
    """

    def __init__(self):
        self.tool_calls = []

    async def on_tool_end(self, context, agent, tool, result):
        # For a function tool, context is a ToolContext: it carries the call's arguments.
        args = json.loads(getattr(context, "tool_arguments", None) or "{}")
        self.tool_calls.append({"name": tool.name, "args": args, "result": str(result)})


# --- Session Store ---

SESSIONS_DB = "conversations.db"

# --- FastAPI App ---

app = FastAPI()


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    response: str
    session_id: str
    tool_calls: list[dict]


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "index.html")


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    # Get or create the session. A new SQLiteSession on the same file sees the same history.
    session_id = request.session_id or str(uuid.uuid4())
    session = SQLiteSession(session_id, SESSIONS_DB)
    hooks = RecordToolCalls()

    try:
        result = await Runner.run(router_agent, request.message, session=session, hooks=hooks, max_turns=MAX_TURNS)
        response, tool_calls = result.final_output, hooks.tool_calls
    except Exception as e:
        # Auth, billing, a model that is not running: show it in the chat, not as a 500.
        response, tool_calls = f"Model call failed: {type(e).__name__}: {str(e)[:300]}", []

    return ChatResponse(response=response, session_id=session_id, tool_calls=tool_calls)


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
