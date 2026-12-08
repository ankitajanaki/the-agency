# Content Studio (WS4): generator / critic

Drafts on-brand social posts for MarketMind Coffee (its Saturday Run Club first, Friday Night Sessions DJ nights second) and refuses to hand over anything that breaks a brand rule.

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
uv run python -m agency.content "Draft three Instagram posts for this Saturday's run club" --with-research
uv run python -m agency.content "Instagram post for Friday's DJ night" --with-research
uv run python -m agency.content "Two tweets thanking everyone who came to the Halloween run"
uv run python -m agency.content "..." --review    # approve drafts right after the run
uv run python -m agency.content.approval --list
uv run python -m agency.content.approval <run_id> 1 3 --by Noor
uv run python -m agency.content.approval --scheduled
```

`--with-research` asks the Customer Researcher what guests said about the event's series first and
passes its themes in, which is what the router does for the demo prompt.

## For the router

The router (`agency/router.py`) already calls this as its `content_studio` tool. Same interface as the other agents: request in, `answer`, `sources`, `confidence` out.

```python
from agency.content.tool import draft_social_posts       # OpenAI Agents SDK function tool
Agent(..., tools=[search_customer_research, draft_social_posts])

# or call it directly, handing the researcher's output forward:
from agency.content import create_posts
r = create_posts("Draft three Instagram posts for this Saturday's run club", research=research_response)
r.answer, r.sources, r.confidence, r.drafts
```

`research` accepts the researcher's `AgentResponse`, its JSON, a list of themes, or plain text.
The request is turned into a brief in code: platform ("Instagram", "tweet", ...), number of drafts
("three posts"), and the event ("this Saturday's run club" is EVT-033 with Maya Chen; "next
Friday's DJ night" is EVT-032 with DJ Static Bloom; "thank everyone who came to the run" is the
last Saturday run before today). Pass `platform`, `event_id` or `n_drafts`
to override.

Pass `key_points` for facts the posts must carry, each saying what its number counts, e.g.
`["117 people came to the Grand Opening Party, out of 150 who RSVP'd"]`. The router does this
with numbers from the Insights Analyst. Key points are added after the event's own. The
`key_point` rule warns when a key point is missing from a draft: a key point with numbers needs
one of them, written as digits. Facts stated in the request itself are part of the brief too,
but only key points are checked.

The platforms' call-to-action styles ("RSVP at the link in bio", "save a spot") are written for
upcoming events. For other posts, the brief tells the generator and critic what the call to action
should be:
- A recap of a past event points to what's next ("Save a spot for the next one at the link in bio"),
  not an RSVP to the event that already happened.
- A post with no event (opening hours, the loyalty program) points to the shop or to the action in
  the key points ("Find us at the link in bio", "Sign up at the counter"), with no RSVP.

Without this, the critic marks down an RSVP that makes no sense, then also marks down a call to
action that isn't in the platform's style, and the draft ends `needs_review`.

## Hard rules (agency/content/rules.py)

Checked in code before the critic, from data/brand/compliance_rules.md and platform_rules.md.
A draft with any error is never marked `passed` and can't be approved.

| Rule id | What |
|---|---|
| char_limit | over the platform's hard limit (X 280, Instagram 2,200, ...) |
| banned_phrase, avoid_word | "best coffee", "#1", "world-class"...; "epic", "guys", "hurry", "curated", "no excuses", "beast mode"... |
| competitor | names a café or venue in data/brand/competitors.json, or compares against "other cafés" |
| host_credit, event_date, event_time | event posts name the host exactly (run leader or DJ); upcoming events give date and start time |
| alcohol | no alcohol words unless the brief says the event serves it; then "21+ with ID" is required |
| unsourced_quote | anything in double quotes must be verbatim from the research quotes passed in |
| privacy | no emails or phone numbers |
| unbriefed_offer | no prices, % off, discounts or freebies that aren't in the brief |
| unbacked_change | no "we turned it down", "we've added...", "now live" unless the brief's key points state that change |
| late_night | no "all night", "the whole night", "till late", "get loud" (DJ nights end at 11pm) |
| hashtag_count, brand_hashtag, emoji_count, link_in_body | platform rules |
| exclamation, all_caps | at most one "!", no shouting |

Warnings don't block `passed`. They go to the critic and the reviser as style notes: `target_length`, `other_host`, `check_change`, `hashtag_position`, `alt_text`, and `key_point` (a key point from the brief is missing from the post).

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

- `data/brand/example_posts.jsonl`: 12 good and 14 bad example posts, each bad one labeled with the rules it breaks
- `evals/content_briefs.jsonl`: 25 sample briefs across all four platforms
- `evals/content_research_fixtures.json`: research themes with verbatim corpus quotes, used by the briefs
- `data/content/`: runs, approvals (`scheduled.jsonl`) and the model cache; git-ignored

Settings (model, drafts, rounds, pass score) are in `agency/content/config.py`, overridable with
`CONTENT_*` environment variables.
