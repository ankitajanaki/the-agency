"""The web app: a chat page in front of the router.

    uv run app.py    # then open http://localhost:8000

Needs the marketing database and its mappings (see README), and gcloud credentials for Gemini.
"""

import json
import uuid
from pathlib import Path

import uvicorn
from agents import RunHooks, Runner, SQLiteSession
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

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


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
