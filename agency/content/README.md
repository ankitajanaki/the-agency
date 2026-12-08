# Content Studio (WS4): generator / critic

Drafts on-brand social posts for Bassline Café and refuses to hand over anything that breaks a brand rule.

```
brief ──> generator (N drafts) ──> for each draft:
            hard rule checks in code ──> critic scores 6 rubric items (1-5) with fixes
            any rule error or any item < 4?  ──> generator revises ──> check + critique again
            (up to 3 revisions; the best version wins)
        ──> ContentResponse (answer, sources, confidence, drafts)  ──> a person approves ──> "scheduled"
```

## Run it

```bash
gcloud auth application-default login            # once, same as the Customer Researcher
uv run python -m agency.content "Draft three Instagram posts for next Friday's DJ night" --with-research
uv run python -m agency.content "Two tweets thanking people for the vinyl Sunday"
uv run python -m agency.content "..." --review    # approve drafts right after the run
uv run python -m agency.content.approval --list
uv run python -m agency.content.approval <run_id> 1 3 --by Noor
uv run python -m agency.content.approval --scheduled
```

`--with-research` asks the Customer Researcher what guests said about the event's series first and
passes its themes in, which is what the router does for the demo prompt.

## For the router (Person A)

Same interface as the other agents: request in, `answer`, `sources`, `confidence` out.

```python
from agency.content.tool import draft_social_posts       # OpenAI Agents SDK function tool
Agent(..., tools=[search_customer_research, draft_social_posts])

# or call it directly, handing the researcher's output forward:
from agency.content import create_posts
r = create_posts("Draft three Instagram posts for next Friday's DJ night", research=research_response)
r.answer, r.sources, r.confidence, r.drafts
```

`research` accepts the researcher's `AgentResponse`, its JSON, a list of themes, or plain text.
The request is turned into a brief in code: platform ("Instagram", "tweet", ...), number of drafts
("three posts"), and the event ("next Friday's DJ night" is EVT-015 with Selector Rue; "thank
everyone who came Sunday" is the last Vinyl Sunday). Pass `platform`, `event_id` or `n_drafts`
to override.

## Hard rules (agency/content/rules.py)

Checked in code before the critic, from data/brand/compliance_rules.md and platform_rules.md.
A draft with any error is never marked `passed` and can't be approved.

| Rule id | What |
|---|---|
| char_limit | over the platform's hard limit (X 280, Instagram 2,200, ...) |
| banned_phrase, avoid_word | "best coffee", "#1", "world-class"...; "epic", "guys", "hurry", "curated"... |
| competitor | names a café or venue in data/brand/competitors.json, or compares against "other cafés" |
| dj_credit, event_date, event_time | event posts name the DJ exactly; upcoming events give date and start time |
| alcohol | no alcohol words unless the brief says the event serves it; then "21+ with ID" is required |
| unsourced_quote | anything in double quotes must be verbatim from the research quotes passed in |
| privacy | no emails or phone numbers |
| unbriefed_offer | no prices, % off, discounts or freebies that aren't in the brief |
| unbacked_change | no "we turned it down", "we've added...", "now live" unless the brief's key points state that change |
| late_night | no "all night", "the whole night", "till late", "get loud" (events end at 11pm) |
| hashtag_count, brand_hashtag, emoji_count, link_in_body | platform rules |
| exclamation, all_caps | at most one "!", no shouting |

## Eval

```bash
uv run python evals/content_eval.py --rules-only    # no model calls: rule checker vs the example posts
uv run python evals/content_eval.py                 # 25 briefs x 2 drafts, about 400 Gemini calls the first time, cached after
```

Reports the rule pass rate on approved drafts (target 100%), an independent LLM judge's rubric mean
for first vs final drafts (final must be higher), critic calibration on good vs bad example posts,
and adds a line to `evals/results/content_changelog.md`. Set `CONTENT_JUDGE_MODEL` to a stronger
model for the judge if you have one.

## Files

- `data/brand/example_posts.jsonl`: 10 good and 13 bad example posts, each bad one labeled with the rules it breaks
- `evals/content_briefs.jsonl`: 25 sample briefs across all four platforms
- `evals/content_research_fixtures.json`: research themes with verbatim corpus quotes, used by the briefs
- `data/content/`: runs, approvals (`scheduled.jsonl`) and the model cache; git-ignored

Settings (model, drafts, rounds, pass score) are in `agency/content/config.py`, overridable with
`CONTENT_*` environment variables.
