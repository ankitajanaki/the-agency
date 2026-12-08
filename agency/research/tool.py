"""The Customer Researcher as an OpenAI Agents SDK tool. The router (agency/router.py) uses it as
its `customer_researcher` specialist.

    from agency.research.tool import search_customer_research
    Agent(..., tools=[search_customer_research])
"""

import asyncio
import json
from functools import lru_cache

from agents import function_tool

from . import config
from .researcher import research
from .schema import Filters


@lru_cache(maxsize=1)
def _known_ids() -> tuple[set[str], set[str]]:
    data = json.loads(config.EVENTS_PATH.read_text())
    return {e["event_id"] for e in data["events"]}, {c["campaign_id"] for c in data["campaigns"]}


@function_tool(name_override="customer_researcher")
async def search_customer_research(
    question: str,
    event_id: list[str] | None = None,
    campaign_id: list[str] | None = None,
    doc_type: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """Finds what customers say about MarketMind Coffee in its customer research (interviews,
    post-event surveys, reviews) and returns themes with cited quotes, the source documents, and a
    confidence score, as JSON. Pass one self-contained question. Event and campaign names in the
    question ("the run club", "the opening party", "Friday's DJ night") are matched automatically,
    so leave event_id and campaign_id empty unless the user gave you exact ids.

    Args:
        question: What to find out, e.g. 'What do runners say about the Saturday Run Club pace?'
        event_id: Optional event ids from data/events.json, e.g. ['EVT-004'] for the Grand Opening Party.
        campaign_id: Optional campaign ids: CMP-01 Pre-Opening Teaser, CMP-02 Grand Opening Weekend,
            CMP-03 Saturday Run Club, CMP-04 Loyalty Launch (includes the Friday Night Sessions DJ nights).
        doc_type: Optional, any of 'interview', 'survey', 'review'.
        date_from: Optional ISO date, inclusive.
        date_to: Optional ISO date, inclusive.
    """
    # Ids that don't exist are dropped (the router sometimes invents them).
    event_id = [e for e in (event_id or []) if e in _known_ids()[0]]
    campaign_id = [c for c in (campaign_id or []) if c in _known_ids()[1]]
    # Models often send [] or "" for "no filter": treat those as unset, not as "match nothing".
    f = Filters(event_id=event_id or None, campaign_id=campaign_id or None, doc_type=doc_type or None,
                date_from=date_from or None, date_to=date_to or None)
    filters = f if any(v is not None for v in f.model_dump().values()) else None
    try:
        # research() makes blocking model calls: run it off the event loop so the web app stays responsive.
        r = await asyncio.to_thread(research, question, filters)
    except Exception as e:  # missing index, no gcloud credentials, ...: tell the router instead of crashing the run
        return json.dumps({"status": "error", "message": f"The Customer Researcher failed: {type(e).__name__}: {str(e)[:300]}"})
    return r.model_dump_json()
