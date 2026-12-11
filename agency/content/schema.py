"""Content Studio data types. Input is a Brief (or a plain request the studio turns into one);
output is ContentResponse, which follows the shared agent interface (answer, sources, confidence)
and adds the drafts with their scores."""

from datetime import date as Date
from typing import Literal

from pydantic import BaseModel, Field

Platform = Literal["instagram", "tiktok", "x", "linkedin"]
RUBRIC_ITEMS = ["warmth", "laid_back_tone", "event_detail", "cta_clarity", "platform_fit", "grounded_in_research"]


class ResearchQuote(BaseModel):
    quote: str
    doc_id: str


class ResearchTheme(BaseModel):
    """What the Customer Researcher hands forward (same fields as agency.research.schema.Theme)."""

    theme: str
    summary: str = ""
    mentions: int = 0
    quotes: list[ResearchQuote] = []


class EventDetails(BaseModel):
    """When and where, as the post and its picture state them (agency/content/details.py)."""

    name: str = ""
    date: str = ""       # ISO
    time: str = ""       # "8am", "6:30pm to 9pm"
    place: str = ""
    host: str = ""
    past: bool = False   # a recap: nothing left to invite people to

    @property
    def date_display(self) -> str:
        d = Date.fromisoformat(self.date) if self.date else None
        return f"{d.strftime('%a %b')} {d.day}" if d else ""


class Brief(BaseModel):
    platform: Platform = "instagram"
    goal: str = Field("", description="What the post should achieve, e.g. 'RSVPs for Saturday's run club'")
    audience: str = "New York neighbors, runners of every pace, remote workers, students and music fans"
    key_points: list[str] = Field(default_factory=list, description="Facts the post must carry")
    event_id: str | None = None
    details: EventDetails | None = Field(None, description="When and where, for an event post")
    research_themes: list[ResearchTheme] = []
    n_drafts: int = 3
    photo: str = Field("", description="What the photo the post goes with shows, if the person picked one")
    serves_alcohol: bool = False
    as_of: str | None = Field(None, description="ISO date the post is written on; default today")
    request: str = Field("", description="The original request, if the brief was built from one")


class RuleViolation(BaseModel):
    rule: str          # short id, e.g. 'char_limit', 'banned_phrase'
    severity: Literal["error", "warning"]
    message: str       # what is wrong and how to fix it


class ItemScore(BaseModel):
    item: str
    score: int = Field(ge=1, le=5)
    reason: str
    fix: str = ""


class Version(BaseModel):
    """One version of a draft: its text, the hard-rule results and the critic's scores."""

    round: int
    text: str
    alt_text: str = ""
    violations: list[RuleViolation] = []
    scores: list[ItemScore] = []
    changes: str = ""  # what the reviser changed to get here

    @property
    def errors(self) -> list[RuleViolation]:
        return [v for v in self.violations if v.severity == "error"]

    @property
    def min_score(self) -> int:
        return min((s.score for s in self.scores), default=0)

    @property
    def mean_score(self) -> float:
        return round(sum(s.score for s in self.scores) / len(self.scores), 2) if self.scores else 0.0

    def passed(self, pass_score: int) -> bool:
        return not self.errors and bool(self.scores) and self.min_score >= pass_score


class Draft(BaseModel):
    draft_id: int
    angle: str
    status: Literal["passed", "needs_review"]  # passed = no rule errors and every rubric item >= pass score
    text: str
    alt_text: str
    image: str | None = None  # file in data/content/images, once the picture has been made
    research_doc_ids: list[str] = []
    history: list[Version]  # first draft first; the final text is the best version

    @property
    def final(self) -> Version | None:
        """The version in the history that became the draft's text."""
        return next((v for v in reversed(self.history) if v.text == self.text), None)


class ContentSource(BaseModel):
    doc_id: str
    title: str
    kind: Literal["brand", "event", "research"]


class ContentResponse(BaseModel):
    agent: str = "content"
    answer: str
    sources: list[ContentSource]
    confidence: float = Field(description="0 to 1")
    run_id: str
    brief: Brief
    drafts: list[Draft]
