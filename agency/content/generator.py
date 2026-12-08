"""The generator: writes N drafts from a brief, and revises a draft from the critic's fixes and
the rule violations."""

from pydantic import BaseModel, Field

from . import brand, config, llm
from .prompts import brief_block
from .schema import Brief, ItemScore, RuleViolation

SYSTEM = """You write social posts for MarketMind Coffee, a neighborhood coffee shop in New York. Its
main event is the Saturday Run Club (a 5K from the shop every Saturday at 8am, then coffee); its
second is Friday Night Sessions (a DJ night, 8 to 11pm). Follow the brand voice guide, platform rules and compliance rules below
exactly; they are hard requirements.

{docs}

Writing rules:
- Warm, laid-back, community-minded. Short sentences. At most one exclamation mark. No all caps.
- One call to action per post.
- Event posts name the host exactly as given (the run leader for run club, the DJ for a DJ night),
  and upcoming events give the date and start time (for example "Sat Dec 12, 8am" or
  "Fri Dec 11, 8pm"). Never say "till late" or "all night": DJ nights end at 11pm.
- Run club posts welcome every pace and never pressure or shame ("no excuses", "beast mode").
- Use what guests told us where it fits: acknowledge feedback honestly ("we hear you on the pace",
  "we hear you on the volume"). Never say the café changed something (a slower pace group, a bag
  drop, the volume turned down, added seating, new hours) unless that change is in the brief's key points.
- Double quotation marks are only for guest quotes, copied word for word from the research quotes
  given, without names. Don't put song titles or anything else in double quotes.
- Carry every key point, with its numbers and names exactly as given, and facts the original request
  states too. Use each number only for what it counts: if 117 of 150 people who RSVP'd came, there
  were 117 guests, not 150.
- Never invent prices, discounts, hours, events, statistics or partners: numbers come only from the
  key points, the event details and the original request.
- Hashtags go together at the end."""


class _Draft(BaseModel):
    angle: str = Field(description="The draft's idea in a few words, different for every draft")
    text: str = Field(description="The full post text, hashtags included")
    alt_text: str = Field(description="Alt text for the image that goes with the post")
    research_doc_ids: list[str] = Field(description="doc_ids of the research quotes or themes the post draws on")


class _Drafts(BaseModel):
    drafts: list[_Draft]


class _Revision(BaseModel):
    text: str
    alt_text: str
    changes: str = Field(description="One sentence on what you changed")


def system() -> str:
    return SYSTEM.format(docs=brand.brand_docs_text())


def generate(brief: Brief, n: int | None = None) -> list[_Draft]:
    n = n or brief.n_drafts
    prompt = (f"{brief_block(brief)}\n\nWrite {n} distinct drafts for this brief. Give each a different angle "
              f"(for example the host and the route or the music, the coffee and the people, what guests told us). "
              f"Each must stand on its own and meet every rule.")
    out = llm.generate_json(prompt, _Drafts, system(), cache_name="generate", temperature=config.GENERATOR_TEMPERATURE)
    drafts = [d for d in out.drafts if d.text.strip()][:n]
    if len(drafts) < n:  # the model returned too few: ask once more for the rest
        more = llm.generate_json(prompt, _Drafts, system(), cache_name="generate",
                                 temperature=config.GENERATOR_TEMPERATURE, variant="retry")
        drafts += [d for d in more.drafts if d.text.strip()][: n - len(drafts)]
    return drafts


def revise(brief: Brief, text: str, alt_text: str, violations: list[RuleViolation], scores: list[ItemScore],
           pass_score: int) -> _Revision:
    must = [f"- [rule: {v.rule}] {v.message}" for v in violations if v.severity == "error"]
    should = [f"- [style: {v.rule}] {v.message}" for v in violations if v.severity == "warning"]
    fixes = [f"- [{s.item}, scored {s.score}/5] {s.fix or s.reason}" for s in scores if s.score < pass_score]
    keep = [s.item for s in scores if s.score >= pass_score]
    prompt = (
        f"{brief_block(brief)}\n\n<draft>\n{text}\n</draft>\n<alt_text>{alt_text}</alt_text>\n\n"
        + ("Hard rule errors (must all be fixed):\n" + "\n".join(must) + "\n\n" if must else "")
        + ("Critic fixes (raise every one of these to at least "
           f"{pass_score}/5):\n" + "\n".join(fixes) + "\n\n" if fixes else "")
        + ("Style notes:\n" + "\n".join(should) + "\n\n" if should else "")
        + (f"Already good, keep: {', '.join(keep)}.\n\n" if keep else "")
        + "Rewrite the draft to fix all of the above. Keep its angle and everything that already works. "
          "Return the full new post text."
    )
    return llm.generate_json(prompt, _Revision, system(), cache_name="revise", temperature=0.3)
