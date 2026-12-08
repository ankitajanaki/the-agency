"""Ask the Customer Researcher from the command line.

    uv run python -m agency.research "What did guests say about the wait at the grand opening?"
    uv run python -m agency.research "What do people think of the music?" --event-id EVT-009 --mode hybrid
"""

import argparse

from .researcher import research
from .schema import Filters
from .search import MODES


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question")
    p.add_argument("--event-id", nargs="*")
    p.add_argument("--campaign-id", nargs="*")
    p.add_argument("--doc-type", nargs="*", choices=["interview", "survey", "review"])
    p.add_argument("--date-from")
    p.add_argument("--date-to")
    p.add_argument("--mode", default="hybrid_rerank", choices=MODES)
    p.add_argument("--json", action="store_true", help="print the full AgentResponse as JSON")
    a = p.parse_args()
    f = Filters(event_id=a.event_id, campaign_id=a.campaign_id, doc_type=a.doc_type, date_from=a.date_from, date_to=a.date_to)
    filters = f if any(v is not None for v in f.model_dump().values()) else None
    r = research(a.question, filters, mode=a.mode)
    if a.json:
        print(r.model_dump_json(indent=2))
        return
    print(r.answer)
    print(f"\nconfidence: {r.confidence}   filters: {r.filters_applied.model_dump(exclude_none=True) if r.filters_applied else 'none'}")
    print("sources: " + ", ".join(dict.fromkeys(s.doc_id for s in r.sources)))


if __name__ == "__main__":
    main()
