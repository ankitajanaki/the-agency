"""Ask the Content Studio from the command line.

    uv run python -m agency.content "Draft three Instagram posts for this Saturday's run club" --with-research
    uv run python -m agency.content "Instagram post for Friday's DJ night" --with-research
    uv run python -m agency.content "Two tweets thanking everyone who came to the Halloween run" --event-id EVT-020
    uv run python -m agency.content "..." --review      # approve drafts right after, human in the loop

--with-research first asks the Customer Researcher what guests said about the event's series,
and hands its themes to the Content Studio (what the router does for the demo prompt).
"""

import argparse

from . import brand
from .approval import ApprovalError, approve
from .studio import brief_from_request, run

RESEARCH_QUESTIONS = {
    "run_club": "What did runners say about the Saturday Run Club: the pace, the run leaders, the route and the coffee after?",
    "dj_night": "What did guests say about Friday Night Sessions: the music, the DJs, the volume and the room?",
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("request")
    p.add_argument("--platform", choices=list(brand.PLATFORMS))
    p.add_argument("--event-id")
    p.add_argument("-n", "--n-drafts", type=int)
    p.add_argument("--with-research", action="store_true", help="ground the drafts in the Customer Researcher's themes")
    p.add_argument("--research-question", help="what to ask the researcher (default: built from the event)")
    p.add_argument("--max-revisions", type=int)
    p.add_argument("--review", action="store_true", help="approve drafts interactively after the run")
    p.add_argument("--json", action="store_true", help="print the full ContentResponse as JSON")
    a = p.parse_args()

    brief = brief_from_request(a.request, platform=a.platform, event_id=a.event_id, n_drafts=a.n_drafts)
    if a.with_research:
        from agency.research import research
        from agency.research.schema import Filters

        f = brand.event_facts(brief.event_id)
        ev = brand.event(brief.event_id) if f else None
        q = a.research_question or (RESEARCH_QUESTIONS.get(f["type"], f"What did guests say about {f['name']}?")
                                    if f else "What do guests say about MarketMind Coffee?")
        # Every past night of the same series (all run club Saturdays, or all DJ nights), not just this one.
        series = [e["event_id"] for e in brand.events_data()["events"] if ev and e["type"] == ev["type"]]
        filters = Filters(event_id=series) if ev else None
        r = research(q, filters)
        print(f"Research: {r.answer}\n")
        brief = brief.model_copy(update={"research_themes": brief_from_request("", research=r).research_themes})

    resp = run(brief, max_revisions=a.max_revisions)
    if a.json:
        print(resp.model_dump_json(indent=2))
    else:
        print(resp.answer)
        print(f"\nconfidence: {resp.confidence}   run: {resp.run_id}")

    if a.review:
        who = input("\nYour name (for the approval log): ").strip()
        picks = input("Approve which drafts? (e.g. 1,3, or blank for none): ").strip()
        for tok in [t for t in picks.replace(" ", ",").split(",") if t]:
            try:
                post = approve(resp.run_id, int(tok), who)
                print(f"Scheduled draft {tok} for {post.scheduled_for}.")
            except (ApprovalError, ValueError) as e:
                print(f"Draft {tok} not scheduled. {e}")


if __name__ == "__main__":
    main()
