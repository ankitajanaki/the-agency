"""The critic: scores a draft 1 to 5 on each brand-voice rubric item, with a specific fix for
any item under 5. Runs after the hard rule checks, which it also sees."""

from pydantic import BaseModel, Field

from . import brand, llm
from .prompts import brief_block
from .schema import RUBRIC_ITEMS, Brief, ItemScore, RuleViolation

SYSTEM = """You are the brand critic for MarketMind Coffee, a New York coffee shop whose main event is
the Saturday Run Club, with Friday Night Sessions (a DJ night) as its second. You score social post drafts against the rubric in the brand voice guide. Be strict and
specific: a 5 is a post you would publish unchanged, a 4 is good with a small nit, 3 is a clear
problem. Do not reward length or enthusiasm.

{docs}

Rubric items (score each 1 to 5, using the table in the brand voice guide):
- warmth: speaks to the reader as a neighbor, inclusive; not corporate or salesy.
- laid_back_tone: calm rhythm, at most one exclamation mark, no all caps, no hype or pressure.
- event_detail: accurate, specific detail (the run leader or DJ by name; for runs the 5K, the pace,
  the coffee after; for DJ nights the genre and the room); not generic "great vibes". Carries the
  brief's key points and the facts the request states, each number used for what it counts
  (people who came are not people who RSVP'd).
- cta_clarity: exactly one clear next step that fits the platform.
- platform_fit: length, hashtags, emoji and format follow the platform rules for this platform.
- grounded_in_research: reflects what guests actually said where relevant, honestly and without
  overpromising. If no research was passed, score whether the post avoids claims that contradict
  the known feedback in the brand voice guide.

For every item under 5, `fix` must say exactly what to change (quote the words to cut or add).
For a 5, leave `fix` empty."""


class _Score(BaseModel):  # unconstrained, so an out-of-range number is clamped instead of failing the parse
    item: str
    score: int
    reason: str
    fix: str = ""


class _Scores(BaseModel):
    scores: list[_Score] = Field(description="One entry per rubric item, in the order listed")


def system() -> str:
    return SYSTEM.format(docs=brand.brand_docs_text())


def critique(brief: Brief, text: str, violations: list[RuleViolation]) -> list[ItemScore]:
    rule_notes = "\n".join(f"- [{v.severity}: {v.rule}] {v.message}" for v in violations) or "- none"
    prompt = (f"{brief_block(brief)}\n\n<draft>\n{text}\n</draft>\n\nCharacter count: {len(text)}.\n"
              f"Automated rule check results:\n{rule_notes}\n\n"
              f"Score the draft on these items, in order: {', '.join(RUBRIC_ITEMS)}.")
    out = llm.generate_json(prompt, _Scores, system(), cache_name="critic")
    by_item = {s.item.strip().lower().replace(" ", "_"): s for s in out.scores}
    scores = []
    for item in RUBRIC_ITEMS:  # keep the rubric order; a missing item counts as a fail, not a pass
        s = by_item.get(item)
        scores.append(ItemScore(item=item, score=max(1, min(5, s.score)), reason=s.reason, fix=s.fix) if s
                      else ItemScore(item=item, score=1, reason="The critic returned no score.", fix="Re-check this item."))
    return scores
