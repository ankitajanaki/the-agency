"""The web app: a chat page in front of the router (plan, run, combine).

    uv run app.py    # then open http://localhost:8000

Needs the marketing database and its mappings (see README), and gcloud credentials for Gemini.
"""

import uuid
from pathlib import Path

import uvicorn
from agents import SQLiteSession
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agency.router import AGENT_LABELS, handle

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

    steps = [{"name": AGENT_LABELS[r.agent], "args": {"sub_question": r.sub_question, **({"key_facts": r.key_facts} if r.key_facts else {})}, "result": r.output}
             for r in turn.results]
    return ChatResponse(response=turn.reply, session_id=session_id, route=turn.plan.route,
                        reason=turn.plan.reason, tool_calls=steps)


@app.post("/clear")
async def clear(session_id: str | None = None):
    if session_id:
        await SQLiteSession(session_id, SESSIONS_DB).clear_session()
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
