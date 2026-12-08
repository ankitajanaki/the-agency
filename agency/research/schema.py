"""The agent interface shared with the router: input (sub-question, optional filters) and
output (answer, sources, confidence). The router calls every agent the same way."""

from pydantic import BaseModel, Field


class Filters(BaseModel):
    """Optional metadata filters. Every field is optional; set ones are ANDed together."""

    event_id: list[str] | None = Field(None, description="Event ids from data/events.json, e.g. ['EVT-004']")
    campaign_id: list[str] | None = Field(None, description="Campaign ids, e.g. ['CMP-02'] for Grand Opening Weekend")
    doc_type: list[str] | None = Field(None, description="Any of 'interview', 'survey', 'review'")
    date_from: str | None = Field(None, description="ISO date, inclusive, e.g. '2026-10-01'")
    date_to: str | None = Field(None, description="ISO date, inclusive")
    min_rating: int | None = None
    max_rating: int | None = None


class AgentRequest(BaseModel):
    sub_question: str
    filters: Filters | None = None


class Source(BaseModel):
    doc_id: str
    chunk_id: str
    doc_type: str
    date: str
    event_id: str | None = None
    title: str
    snippet: str
    score: float


class Quote(BaseModel):
    quote: str
    doc_id: str


class Theme(BaseModel):
    theme: str
    summary: str
    mentions: int = Field(0, description="How many of the retrieved documents support this theme")
    quotes: list[Quote] = []


class AgentResponse(BaseModel):
    agent: str = "research"
    answer: str
    sources: list[Source]
    confidence: float = Field(description="0 to 1")
    # Research-specific extra: structured themes, for handing forward to Content Studio.
    themes: list[Theme] = []
    filters_applied: Filters | None = None
