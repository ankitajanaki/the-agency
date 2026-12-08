"""The Content Studio as an OpenAI Agents SDK tool, for the router (agency/router.py).

    from agency.content.tool import draft_social_posts
    Agent(..., tools=[draft_social_posts])

For multi-agent requests, pass the Customer Researcher's output (its JSON, or just the themes)
as research_themes so the drafts are grounded in what guests said.
"""

from agents import function_tool

from .studio import create_posts


@function_tool
def draft_social_posts(
    request: str,
    platform: str | None = None,
    event_id: str | None = None,
    n_drafts: int | None = None,
    research_themes: str | None = None,
) -> str:
    """Draft on-brand social posts for Bassline Café. Each draft is checked against the brand's hard
    rules and scored by a brand-voice critic, then revised until it passes (up to 3 rounds). Returns
    the drafts with scores, sources and a confidence score, as JSON. Drafts are NOT published: a person
    approves them afterwards.

    Args:
        request: What to write, e.g. "Draft three Instagram posts for next Friday's DJ night".
        platform: Optional, one of 'instagram', 'tiktok', 'x', 'linkedin'. Inferred from the request if omitted.
        event_id: Optional event id from data/events.json, e.g. 'EVT-015'. Inferred from the request if omitted.
        n_drafts: Optional number of drafts, 1 to 5. Inferred from the request, default 3.
        research_themes: Optional. The Customer Researcher's output (its full JSON or its themes), so
            the posts reflect what guests said.
    """
    r = create_posts(request, research=research_themes, platform=platform, event_id=event_id, n_drafts=n_drafts)
    return r.model_dump_json(exclude={"drafts": {"__all__": {"history"}}})
