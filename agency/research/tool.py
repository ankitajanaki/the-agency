"""The Customer Researcher as an OpenAI Agents SDK tool, for the router (agency/router.py).

    from agency.research.tool import search_customer_research
    Agent(..., tools=[search_customer_research])
"""

from agents import function_tool

from .researcher import research
from .schema import Filters


@function_tool
def search_customer_research(
    question: str,
    event_id: list[str] | None = None,
    campaign_id: list[str] | None = None,
    doc_type: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """Search Bassline Café's customer research (interviews, post-event surveys, reviews) and
    return themes with cited quotes, the source documents, and a confidence score, as JSON.

    Args:
        question: What to find out, e.g. 'What did guests say about the music at the grand opening?'
        event_id: Optional event ids from data/events.json, e.g. ['EVT-003'].
        campaign_id: Optional campaign ids: CMP-01 Pre-Opening Teaser, CMP-02 Grand Opening Weekend,
            CMP-03 Friday Night Sessions, CMP-04 Loyalty Launch.
        doc_type: Optional, any of 'interview', 'survey', 'review'.
        date_from: Optional ISO date, inclusive.
        date_to: Optional ISO date, inclusive.
    """
    f = Filters(event_id=event_id, campaign_id=campaign_id, doc_type=doc_type, date_from=date_from, date_to=date_to)
    filters = f if any(v is not None for v in f.model_dump().values()) else None
    return research(question, filters).model_dump_json()
