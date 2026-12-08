"""The Content Studio as an OpenAI Agents SDK tool. The router (agency/router.py) uses it as its
`content_studio` specialist.

    from agency.content.tool import draft_social_posts
    Agent(..., tools=[draft_social_posts])

For multi-agent requests, pass the Customer Researcher's output (its JSON, or just the themes)
as research_themes so the drafts are grounded in what guests said.
"""

import asyncio
import json
import re
from datetime import date
from functools import lru_cache

from agents import function_tool

from . import brand, config
from .schema import ResearchQuote
from .studio import _infer_event, create_posts, themes_from


@lru_cache(maxsize=1)
def _corpus_text() -> dict[str, str]:
    from agency.research.config import CORPUS_PATH

    if not CORPUS_PATH.exists():
        return {}
    docs = (json.loads(line) for line in CORPUS_PATH.read_text().splitlines() if line.strip())
    return {d["doc_id"]: brand.norm(d["text"]) for d in docs}


def _verified_themes(research):
    """The router copies the researcher's quotes by hand and can garble them. Keep only quotes that
    are word for word in the document they cite, so a post never quotes a guest inaccurately."""
    themes = themes_from(research)
    corpus = _corpus_text()
    if not corpus:
        return themes
    out = []
    for t in themes:
        quotes = [q for q in t.quotes if brand.norm(q.quote).strip(" .") in corpus.get(q.doc_id, "")]
        out.append(t.model_copy(update={"quotes": [ResearchQuote(quote=q.quote, doc_id=q.doc_id) for q in quotes]}))
    return out


def _check_event_id(request: str, event_id: str | None) -> str | None:
    """The router sometimes passes the wrong night of a series, e.g. last Saturday's run for "this
    Saturday's run". If the request reads as promoting an upcoming event but the id given is a past
    one, use the event the request itself names."""
    ev = brand.event(event_id) if event_id else None
    if event_id and not ev:
        return None  # unknown id: let the studio infer it from the request
    if not ev:
        return event_id
    today = date.fromisoformat(config.AS_OF) if config.AS_OF else date.today()
    if date.fromisoformat(ev["event_date"]) < today and not re.search(
            r"\b(thank\w*|recap\w*|last|was|were|came|went|yesterday)\b", request.lower()):
        inferred = _infer_event(request, today)
        inf = brand.event(inferred) if inferred else None
        if inf and date.fromisoformat(inf["event_date"]) >= today:
            return inferred
    return event_id


@function_tool(name_override="content_studio")
async def draft_social_posts(
    request: str,
    platform: str | None = None,
    event_id: str | None = None,
    n_drafts: int | None = None,
    research_themes: str | None = None,
    key_points: list[str] | None = None,
) -> str:
    """Drafts on-brand social posts for MarketMind Coffee. Each draft is checked against the brand's
    hard rules and scored by a brand-voice critic, then revised until it passes (up to 3 rounds).
    Returns the drafts with scores, sources and a confidence score, as JSON. Drafts are NOT
    published: a person approves them afterwards.

    Args:
        request: What to write, including any facts the copy should use, e.g. "Draft three Instagram
            posts for this Saturday's run club".
        platform: Optional, one of 'instagram', 'tiktok', 'x', 'linkedin'. Inferred from the request if omitted.
        event_id: Optional event id from data/events.json, e.g. 'EVT-033' (this Saturday's run) or
            'EVT-032' (this Friday's DJ night). Inferred from the request if omitted.
        n_drafts: Optional number of drafts, 1 to 5. Inferred from the request, default 3.
        research_themes: Optional. The customer_researcher's output (its full JSON or its themes), so
            the posts reflect what guests said.
        key_points: Optional facts the posts must carry, each with what its number counts, e.g.
            ["117 people came to the Grand Opening Party, out of 150 who RSVP'd"].
    """
    try:
        event_id = _check_event_id(request, event_id or None)
        # create_posts() makes blocking model calls: run it off the event loop.
        research = _verified_themes(research_themes) if research_themes else None
        r = await asyncio.to_thread(create_posts, request, research=research, platform=platform or None,
                                    event_id=event_id, n_drafts=n_drafts or None, key_points=key_points or None)
    except Exception as e:  # no gcloud credentials, model errors, ...: tell the router instead of crashing the run
        return json.dumps({"status": "error", "message": f"The Content Studio failed: {type(e).__name__}: {str(e)[:300]}"})
    return r.model_dump_json(exclude={"drafts": {"__all__": {"history"}}})
