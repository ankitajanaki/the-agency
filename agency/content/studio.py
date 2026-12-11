"""The Content Studio agent (WS4): generator/critic loop over a brief.

    from agency.content import create_posts
    r = create_posts("Draft three Instagram posts for this Saturday's run club", research=research_response)
    r.answer, r.sources, r.confidence, r.drafts

For each draft: hard rule checks in code, then the critic scores it on the brand-voice rubric
(1 to 5 per item). If any rule fails or any item is under 4, the generator revises it with the
critic's fixes. This repeats until the draft passes or after 3 revisions; the best version wins.
Nothing is published here: drafts wait for a person to approve them (agency/content/approval.py).
"""

import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from . import brand, config, critic, details, generator, rules
from .schema import Brief, ContentResponse, ContentSource, Draft, ResearchQuote, ResearchTheme, Version

# --- turning a request into a brief ---

_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "a couple of": 2, "a few": 3, "a": 1, "an": 1}


def _pick_in_series(etype: str, t: str, as_of: date) -> str | None:
    """One event of a series: the host (run leader or DJ) named in the request if any; the last one
    for a thank-you or recap, otherwise the next upcoming one."""
    same = [e for e in brand.events_data()["events"] if e["type"] == etype]
    same = [e for e in same if e.get("host_name") and e["host_name"].lower() in t] or same
    past_intent = re.search(r"\b(thank\w*|recap\w*|last|was|were|came|went|yesterday)\b", t)
    upcoming = sorted((e for e in same if date.fromisoformat(e["event_date"]) >= as_of), key=lambda e: e["event_date"])
    past = sorted((e for e in same if date.fromisoformat(e["event_date"]) < as_of), key=lambda e: e["event_date"])
    pick = (past or [None])[-1] if past_intent else (upcoming[0] if upcoming else (past or [None])[-1])
    return pick["event_id"] if pick else None


def _infer_event(text: str, as_of: date) -> str | None:
    from agency.research.researcher import infer_filters  # reuse the researcher's alias matching

    f = infer_filters(text)
    t = text.lower()
    if f and f.event_id:
        ev = brand.event(f.event_id[0])
        # An alias can still name a series rather than one event: pick by time instead, unless the
        # request names a dated alias ("next friday", "this saturday") or a one-off ("halloween run").
        dated = re.search(r"\b(next|this) (friday|saturday|run)\b|halloween", t)
        if ev["type"] in ("dj_night", "run_club") and not dated:
            return _pick_in_series(ev["type"], t, as_of) or ev["event_id"]
        return ev["event_id"]
    if re.search(r"\bsaturday|\brun club|\bthe run\b|\b5k\b|\brunners?\b", t):
        return _pick_in_series("run_club", t, as_of)
    if re.search(r"\bfriday|\bdj night|friday night session", t):
        return _pick_in_series("dj_night", t, as_of)
    if f and f.campaign_id:  # a campaign, not an event: pick its next upcoming event, if any
        upcoming = sorted((e for e in brand.events_data()["events"] if e["campaign_id"] in f.campaign_id
                           and date.fromisoformat(e["event_date"]) >= as_of), key=lambda e: e["event_date"])
        if upcoming:
            return upcoming[0]["event_id"]
    return None


def brief_from_request(request: str, research=None, platform: str | None = None, event_id: str | None = None,
                       n_drafts: int | None = None, as_of: str | None = None, infer_event: bool = True,
                       key_points: list[str] | None = None, photo: str = "") -> Brief:
    """Build a Brief from a plain request like "draft three Instagram posts for this Saturday's run club".
    key_points are extra facts the post must carry (e.g. numbers from the Insights Analyst), added
    after the event's own."""
    t = " " + request.lower() + " "
    if not platform:
        for alias, p in sorted(brand.PLATFORM_ALIASES.items(), key=lambda kv: -len(kv[0])):
            if re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", t) and not (alias == "x" and not re.search(r"\bon x\b|\bx post|\bfor x\b|\bx\b,", t)):
                platform = p
                break
    if not n_drafts:
        m = re.search(r"\b(\d|one|two|three|four|five|a couple of|a few|an?)\s+(?:\w+\s+){0,3}?(posts?|drafts?|captions?|tweets?|options?|versions?)\b", t)
        if m:
            n_drafts = int(m.group(1)) if m.group(1).isdigit() else _NUMBERS[m.group(1)]
    as_of = as_of or config.AS_OF
    as_of_d = date.fromisoformat(as_of) if as_of else date.today()
    if not event_id and infer_event:
        event_id = _infer_event(request, as_of_d)
    extra_key_points = key_points
    facts = brand.event_facts(event_id)
    key_points, goal = [], ""
    if facts:
        host = f" with {facts['host_name']}" if facts["host_name"] else ""
        key_points = [f"{facts['series']}{host}", f"{facts['date_display']}, {facts['start']} to {facts['end']}"]
        camp = brand.campaign(brand.event(event_id)["campaign_id"]) or {}
        upcoming = date.fromisoformat(facts["date"]) >= as_of_d
        goal = (f"Get RSVPs and {camp.get('goal', 'visits').replace('_', ' ')} for {facts['name']}, {facts['date_display']}"
                if upcoming else f"Thank guests and recap {facts['name']}, {facts['date_display']}")
    return Brief(
        platform=platform or "instagram", goal=goal or "Build awareness and bring neighbors in",
        key_points=key_points + [k for k in (extra_key_points or []) if k.strip()],
        event_id=event_id, research_themes=themes_from(research), n_drafts=min(max(n_drafts or config.N_DRAFTS, 1), 5),
        as_of=as_of_d.isoformat(), request=request, photo=photo,
    )


def themes_from(research) -> list[ResearchTheme]:
    """Accept research handed forward by the router in any shape: an agency.research AgentResponse,
    its JSON, a dict, a list of themes, or plain text (one theme per line)."""
    if research is None or research == "":
        return []
    if isinstance(research, str):
        s = research.strip()
        try:
            research = json.loads(s)
        except json.JSONDecodeError:
            return [ResearchTheme(theme=line.strip("-• ").strip()) for line in s.splitlines() if line.strip("-• ").strip()]
    if hasattr(research, "model_dump"):
        research = research.model_dump()
    if isinstance(research, dict):
        research = research.get("themes") or research.get("research_themes") or []
    out = []
    for t in research:
        if isinstance(t, str):
            out.append(ResearchTheme(theme=t))
        else:
            # The router hands over the researcher's Theme objects, a JSON caller sends dicts:
            # turn either into plain dicts, quotes included.
            t = t.model_dump() if hasattr(t, "model_dump") else dict(t)
            quotes = [q.model_dump() if hasattr(q, "model_dump") else dict(q) for q in t.get("quotes") or []]
            t["quotes"] = [ResearchQuote(quote=q["quote"], doc_id=q["doc_id"]) for q in quotes if q.get("quote") and q.get("doc_id")]
            out.append(ResearchTheme(**{k: v for k, v in t.items() if k in ResearchTheme.model_fields}))
    return out


# --- the generator/critic loop ---

def _evaluate(brief: Brief, rnd: int, text: str, alt: str, changes: str = "") -> Version:
    violations = rules.check(text, brief, alt)
    scores = critic.critique(brief, text, violations)
    return Version(round=rnd, text=text, alt_text=alt, violations=violations, scores=scores, changes=changes)


def _best(history: list[Version]) -> Version:
    # Fewest rule errors first, then the weakest rubric item, then the mean; later rounds win ties.
    return max(reversed(history), key=lambda v: (-len(v.errors), v.min_score, v.mean_score))


def refine(brief: Brief, draft_id: int, angle: str, text: str, alt: str, doc_ids: list[str],
           max_revisions: int | None = None, pass_score: int | None = None) -> Draft:
    max_revisions = config.MAX_REVISIONS if max_revisions is None else max_revisions
    pass_score = pass_score or config.PASS_SCORE
    history = [_evaluate(brief, 0, text, alt)]
    while not history[-1].passed(pass_score) and len(history) <= max_revisions:
        cur = history[-1]
        rev = generator.revise(brief, cur.text, cur.alt_text, cur.violations, cur.scores, pass_score)
        history.append(_evaluate(brief, len(history), rev.text, rev.alt_text, rev.changes))
    best = _best(history)
    known = {q.doc_id for t in brief.research_themes for q in t.quotes}
    return Draft(draft_id=draft_id, angle=angle, status="passed" if best.passed(pass_score) else "needs_review",
                 text=best.text, alt_text=best.alt_text, research_doc_ids=[d for d in doc_ids if d in known],
                 history=history)


def run(brief: Brief, max_revisions: int | None = None, save: bool = True) -> ContentResponse:
    raw = generator.generate(brief)
    with ThreadPoolExecutor(max_workers=max(1, len(raw))) as ex:
        drafts = list(ex.map(lambda ia: refine(brief, ia[0] + 1, ia[1].angle, ia[1].text, ia[1].alt_text,
                                               ia[1].research_doc_ids, max_revisions), enumerate(raw)))
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    resp = ContentResponse(answer=_answer(brief, drafts, run_id), sources=_sources(brief, drafts),
                           confidence=_confidence(drafts), run_id=run_id, brief=brief, drafts=drafts)
    if save:
        config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
        (config.RUNS_DIR / f"{run_id}.json").write_text(resp.model_dump_json(indent=2))
    return resp


def create_posts(request: str, research=None, brief: Brief | None = None, allow_missing: bool = False,
                 **brief_kwargs) -> ContentResponse:
    """The agent entry point: a sub-question (plus research handed forward) in, ContentResponse out.
    Raises details.NeedsDetails if it's for an event and the date, time or place is nowhere to be
    found; allow_missing drafts it anyway."""
    if brief is None:
        brief = brief_from_request(request, research=research, **brief_kwargs)
        d, same, go_ahead = details.resolve(request, brief, keep_event=bool(brief_kwargs.get("event_id")))
        if brief.event_id and not same:
            # "A latte class this Friday" isn't Friday Night Sessions: drop the listed event it was
            # matched to, so its host and time don't end up on this post.
            brief = brief_from_request(request, research=research, **brief_kwargs, infer_event=False)
        gaps = details.missing(d)
        if gaps and not (allow_missing or go_ahead):
            raise details.NeedsDetails(gaps, d.name)
        points = []
        if d and not brief.event_id:
            points = [x for x in (d.date_display, d.time, d.place) if x]
            points = ["When and where: " + ", ".join(points)] if points else []
        elif d and d.place and d.place.lower() in request.lower():
            points = [f"Where: {d.place}"]
        brief = brief.model_copy(update={"details": d, "key_points": brief.key_points + points})
    elif research is not None and not brief.research_themes:
        brief = brief.model_copy(update={"research_themes": themes_from(research)})
    return run(brief)


def _confidence(drafts: list[Draft]) -> float:
    if not drafts:
        return 0.0
    passed = sum(d.status == "passed" for d in drafts) / len(drafts)
    finals = [next(v for v in reversed(d.history) if v.text == d.text) for d in drafts]
    quality = sum(v.min_score for v in finals) / (5 * len(finals))
    return round(0.5 * passed + 0.5 * quality, 2)


def _sources(brief: Brief, drafts: list[Draft]) -> list[ContentSource]:
    src = [ContentSource(doc_id=f"data/brand/{n}.md", title=t, kind="brand") for n, t in
           [("brand_voice", "Brand voice guide"), ("platform_rules", "Platform rules"), ("compliance_rules", "Compliance rules")]]
    if (f := brand.event_facts(brief.event_id)):
        host = f" with {f['host_name']}" if f["host_name"] else ""
        src.append(ContentSource(doc_id=f["event_id"], title=f"{f['name']}{host}, {f['date']}", kind="event"))
    used = dict.fromkeys(d_id for d in drafts for d_id in d.research_doc_ids)
    titles = {q.doc_id: t.theme for t in brief.research_themes for q in t.quotes}
    src += [ContentSource(doc_id=d_id, title=f"Research quote ({titles.get(d_id, 'theme')})", kind="research") for d_id in used]
    return src


def _answer(brief: Brief, drafts: list[Draft], run_id: str) -> str:
    spec = brand.PLATFORMS[brief.platform]
    n_pass = sum(d.status == "passed" for d in drafts)
    head = (f"{len(drafts)} {spec.name} drafts" + (f" for {brand.event_facts(brief.event_id)['name']}" if brief.event_id else "")
            + f". {n_pass} of {len(drafts)} passed every brand rule and scored 4 or higher on every rubric item.")
    parts = [head]
    for d in drafts:
        final = next(v for v in reversed(d.history) if v.text == d.text)
        first = d.history[0]
        scores = ", ".join(f"{s.item} {s.score}" for s in final.scores)
        note = "" if d.status == "passed" else "  Needs a human edit: " + "; ".join(
            [v.message for v in final.errors] + [f"{s.item}: {s.fix or s.reason}" for s in final.scores if s.score < config.PASS_SCORE])
        parts.append(f"Draft {d.draft_id} ({d.angle}), {d.status}, {len(d.history) - 1} revision(s), "
                     f"rubric mean {first.mean_score} -> {final.mean_score} [{scores}]\n{d.text}\nAlt text: {d.alt_text}{note}")
    parts.append(f"Not published. A person approves drafts with: uv run python -m agency.content.approval {run_id} <draft numbers> --by <name>")
    return "\n\n".join(parts)
