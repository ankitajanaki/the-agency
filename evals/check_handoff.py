"""Check the router's hand-off agent: does it fill in earlier results, remove mentions of the
pipeline ("step 1", "from the insights data", "[result of step 1]"), and pick out the key facts
the next step must carry?

    uv run evals/check_handoff.py
    uv run evals/check_handoff.py --repeat 3

The sub-questions are real ones the planner wrote. The earlier results are fixed, so each case
knows which facts the rewrite must carry. Only the hand-off agent runs, not the specialists.
"""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so `agency` imports when run as a script

from agency.research.schema import AgentResponse, Quote, Theme  # noqa: E402
from agency.router import PIPELINE_MENTION, StepResult, _fill_in  # noqa: E402

BEST_EVENT = "The best-attended event was the Grand Opening Party on July 11, 2026, with 117 attendees out of 150 RSVPs."
RUNNERS = "The Saturday Run Club has had 21 runs with 672 attendees in total, an average of 32 per run."
SHOWUP = "The Saturday Run Club's show-up rate is 83.1% (672 of 809 RSVPs)."
CPC = "The Saturday Run Club had the lowest cost per conversion: $3.57 (896 conversions, $3,200 spent)."
TOP_TIKTOK = "The best-performing TikTok post was 'POV: your 8am 5K ends with a cortado' on Sep 12, with 48,210 impressions and 3,904 likes."
# Research as the router holds it: the researcher's response object, quotes included.
RESEARCH = AgentResponse(
    answer='Runners love the no-drop pace: "I never felt like the slow one" (INT-014). They praise the run leaders.',
    sources=[], confidence=0.8,
    themes=[Theme(theme="No-drop pace", summary="Runners say nobody gets left behind.", mentions=6,
                  quotes=[Quote(quote="I never felt like the slow one", doc_id="INT-014")]),
            Theme(theme="Run leaders", summary="Runners praise the run leaders by name and the coffee after.", mentions=4)],
)
RESEARCH_WORDS = ["no-drop", "left behind", "slow one", "run leaders"]  # must not become key_facts

# (sub-question as the planner wrote it, earlier results, facts the rewrite must contain (any one
# word per group), facts key_facts must contain (same form; for posts built on insights numbers,
# which the studio has to carry))
CASES = [
    ("Write a social media post celebrating our best-attended event, which was {result_1}.",
     [("insights", BEST_EVENT)], [["grand opening"]], [["117"]]),
    ("Write an Instagram post celebrating our best-attended event from the insights data.",
     [("insights", BEST_EVENT)], [["grand opening"]], [["117"]]),
    ("Write a LinkedIn post about how many runners our run club has had, featuring the attendance data from step 1.",
     [("insights", RUNNERS)], [["672"]], [["672"]]),
    ("Write a LinkedIn post about MarketMind Coffee's Saturday Run Club, highlighting that we have had a total of this number of runners: [Step 1].",
     [("insights", RUNNERS)], [["672"]], [["672"]]),
    ("What did customers say about the campaign with the lowest cost per conversion identified in step 1?",
     [("insights", CPC)], [["run club"]], []),
    ("Write three more TikTok posts like our best-performing TikTok post, which was found to be step 1.",
     [("insights", TOP_TIKTOK)], [["cortado", "pov"]], [["cortado", "pov"]]),
    ("Write Instagram posts for the upcoming Saturday Run Club on Sat Dec 12 with Maya Chen that reflect what runners told us in step 1.",
     [("research", RESEARCH)], [["dec 12", "december 12"], ["pace", "left behind", "run leader"]], []),
    ("Write an Instagram post to encourage more people to actually show up for the Saturday Run Club, incorporating the show-up rate from step 1 and runner feedback from step 2.",
     [("insights", SHOWUP), ("research", RESEARCH)], [["83.1"]], [["83.1"]]),
]


async def check(sub_question, earlier, must_have, facts_must_have):
    results = [StepResult(i, agent, "", data.model_dump_json(), data=data) if agent == "research"
               else StepResult(i, agent, "", data) for i, (agent, data) in enumerate(earlier, start=1)]
    handoff = await _fill_in(sub_question, results)
    rewritten, facts = handoff.sub_question, " | ".join(handoff.key_facts)
    problems = []
    if PIPELINE_MENTION.search(rewritten):
        problems.append("still mentions the pipeline")
    for group in must_have:
        if not any(w in rewritten.lower() for w in group):
            problems.append(f"missing {group}")
    for group in facts_must_have:
        if not any(w in facts.lower() for w in group):
            problems.append(f"key_facts missing {group}")
    if "slow one" in (rewritten + facts).lower():
        problems.append("copied a research quote")
    if any(w in facts.lower() for w in RESEARCH_WORDS):
        problems.append("put customer research in key_facts")
    return f"{rewritten}\n         key facts: {handoff.key_facts}", problems


async def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repeat", type=int, default=1)
    args = p.parse_args()
    runs = await asyncio.gather(*(check(*c) for c in CASES for _ in range(args.repeat)))
    for (rewritten, problems), case in zip(runs, [c for c in CASES for _ in range(args.repeat)]):
        print(f"{'FAIL' if problems else 'PASS'}  {case[0][:90]}")
        print(f"      -> {rewritten}")
        for pr in problems:
            print(f"      {pr}")
    failed = sum(bool(pr) for _, pr in runs)
    print(f"\nPassed {len(runs) - failed}/{len(runs)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
