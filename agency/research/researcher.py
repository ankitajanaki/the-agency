"""The Customer Researcher agent.

    from agency.research import research
    result = research("What did guests say about the wait at the grand opening?")
    result.answer, result.sources, result.confidence, result.themes

Input: a sub-question and optional metadata filters. Output: AgentResponse (answer, sources,
confidence), the interface every agent shares with the router. The answer groups findings into
themes, and every quote cites the document it came from. Quotes are checked against the source
text in code; a quote that isn't verbatim in its cited document is dropped.
"""

import json
import re
from functools import lru_cache

from pydantic import BaseModel

from . import config, vertex
from .schema import AgentResponse, Filters, Quote, Source, Theme
from .search import Hit, ResearchIndex


@lru_cache(maxsize=1)
def get_index() -> ResearchIndex:
    return ResearchIndex.load()


# --- filter inference: "at our grand opening" -> campaign CMP-02 ---

@lru_cache(maxsize=1)
def _aliases():
    data = json.loads(config.EVENTS_PATH.read_text())
    out = []  # (phrase, kind, id), longest phrases first so "opening party" beats "opening"
    for c in data["campaigns"]:
        for a in [c["name"], *c["aliases"]]:
            out.append((a.lower(), "campaign_id", c["campaign_id"]))
    # A series name shared by many events ("Saturday Run Club") names the campaign, not one event:
    # only unique event names and the aliases map to a single event.
    name_counts = {}
    for e in data["events"]:
        name_counts[e["name"].lower()] = name_counts.get(e["name"].lower(), 0) + 1
    for e in data["events"]:
        names = [e["name"]] if name_counts[e["name"].lower()] == 1 else []
        for a in [*names, *e["aliases"]]:
            out.append((a.lower(), "event_id", e["event_id"]))
    return sorted(out, key=lambda x: -len(x[0]))


def infer_filters(question: str) -> Filters | None:
    """Match event and campaign names or aliases in the question. Event matches win over campaigns."""
    q = " " + re.sub(r"[^a-z0-9#]+", " ", question.lower()) + " "
    events, campaigns = set(), set()
    for phrase, kind, _id in _aliases():
        p = " " + re.sub(r"[^a-z0-9#]+", " ", phrase) + " "
        if p in q:
            (events if kind == "event_id" else campaigns).add(_id)
            q = q.replace(p, " ")  # consume, so a shorter alias inside it doesn't match again
    if events:
        return Filters(event_id=sorted(events))
    if campaigns:
        return Filters(campaign_id=sorted(campaigns))
    return None


# --- synthesis ---

class _Quote(BaseModel):
    quote: str
    doc_id: str


class _Theme(BaseModel):
    theme: str
    summary: str
    doc_ids: list[str]
    quotes: list[_Quote]


class _Synthesis(BaseModel):
    summary: str
    themes: list[_Theme]
    enough_evidence: bool


SYSTEM = """You are the Customer Researcher for MarketMind Coffee, a New York coffee shop whose main
event is the Saturday Run Club (a 5K from the shop at 8am), with Friday Night Sessions (a DJ night,
8 to 11pm) as its second. You answer questions using ONLY the customer research excerpts provided (interviews,
post-event surveys and public reviews).

Rules:
- Group what customers said into 1 to 5 themes, most mentioned first. Name each theme plainly.
- For each theme, list every excerpt doc_id that supports it, and give 1 to 3 short quotes.
- Every quote must be copied word for word from the excerpt whose doc_id you cite. Never merge,
  fix or paraphrase quotes. Never invent anything not in the excerpts.
- Note disagreement or mixed feelings when you see it.
- The summary is 1 to 3 sentences answering the question directly.
- If the excerpts don't answer the question, say so and set enough_evidence to false."""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().strip().strip('"“”')).strip()


def _excerpts(hits: list[Hit]) -> str:
    out = []
    for h in hits:
        m = h.chunk.meta
        ev = f", event {m['event_id']}" if m["event_id"] else ""
        out.append(f"<excerpt doc_id=\"{h.chunk.doc_id}\" type=\"{m['doc_type']}\" date=\"{m['date']}\"{ev}>\n"
                   f"{h.chunk.text}\n</excerpt>")
    return "\n\n".join(out)


def _confidence(hits: list[Hit], themes: list[Theme], enough: bool) -> float:
    if not hits:
        return 0.0
    top = hits[0].score
    if config.RERANKER == "llm" and "rerank" in hits[0].ranks:
        relevance = min(1.0, top / 10)
    elif "rerank" in hits[0].ranks:
        relevance = max(0.0, min(1.0, top))
    else:
        relevance = 0.6
    support = min(1.0, max((t.mentions for t in themes), default=0) / 4)
    c = 0.6 * relevance + 0.4 * support
    return round(c if enough else c * 0.4, 2)


def research(sub_question: str, filters: Filters | dict | None = None, *, mode: str = "hybrid_rerank",
             k: int | None = None, auto_filters: bool = True) -> AgentResponse:
    """Answer a question from the customer research corpus with themes and cited quotes."""
    index = get_index()
    k = k or config.FINAL_K
    if isinstance(filters, dict):
        filters = Filters(**filters)
    applied = filters
    if applied is None and auto_filters:
        applied = infer_filters(sub_question)
    hits = index.search(sub_question, applied, mode=mode, k=k)
    if applied is not None and filters is None and len(hits) < 3:
        applied, hits = None, index.search(sub_question, None, mode=mode, k=k)  # inferred filter too narrow
    if not hits:
        return AgentResponse(answer="I found no customer research matching that question and those filters.",
                             sources=[], confidence=0.0, filters_applied=applied)

    syn = vertex.generate_json(
        f"Question: {sub_question}\n\nExcerpts:\n{_excerpts(hits)}", _Synthesis, system=SYSTEM)

    # Keep only verbatim quotes from the cited document.
    text_by_doc = {}
    for h in hits:
        text_by_doc[h.chunk.doc_id] = text_by_doc.get(h.chunk.doc_id, "") + " " + _norm(h.chunk.text)
    themes = []
    for t in syn.themes:
        verified = [Quote(quote=q.quote.strip().strip('"“”'), doc_id=q.doc_id) for q in t.quotes
                    if q.doc_id in text_by_doc and _norm(q.quote) and _norm(q.quote) in text_by_doc[q.doc_id]]
        docs = {d for d in t.doc_ids if d in text_by_doc} | {q.doc_id for q in verified}
        # The corpus repeats stock phrases across documents: show each quote text once, at most 3 per theme.
        quotes, seen = [], set()
        for q in verified:
            if _norm(q.quote) not in seen and len(quotes) < 3:
                seen.add(_norm(q.quote))
                quotes.append(q)
        themes.append(Theme(theme=t.theme, summary=t.summary, mentions=len(docs), quotes=quotes))

    lines = [syn.summary.strip()]
    if themes:
        lines.append("")
        for n, t in enumerate(themes, 1):
            lines.append(f"{n}. **{t.theme}** ({t.mentions} of {len(text_by_doc)} sources): {t.summary}")
            for q in t.quotes:
                lines.append(f'   > "{q.quote}" [{q.doc_id}]')
    sources = [Source(doc_id=h.chunk.doc_id, chunk_id=h.chunk.chunk_id, doc_type=h.chunk.meta["doc_type"],
                      date=h.chunk.meta["date"], event_id=h.chunk.meta["event_id"], title=h.chunk.meta["title"],
                      snippet=h.chunk.text[:300], score=round(float(h.score), 4)) for h in hits]
    return AgentResponse(answer="\n".join(lines), sources=sources,
                         confidence=_confidence(hits, themes, syn.enough_evidence),
                         themes=themes, filters_applied=applied)
