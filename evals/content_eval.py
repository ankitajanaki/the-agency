"""Content Studio eval (WS4).

    uv run python evals/content_eval.py --rules-only          # offline: rule checker on the example posts (no model calls)
    uv run python evals/content_eval.py                        # full eval on the 25 sample briefs
    uv run python evals/content_eval.py --limit 5 --note "tried a stricter critic"

What it measures:
1. Rule checker: on data/brand/example_posts.jsonl, does every bad post trip the rules it should,
   and does every good post pass? (precision / recall of rule ids)
2. Critic calibration: the critic's mean rubric score on good vs bad example posts (good must be higher).
3. The loop, on evals/content_briefs.jsonl: hard-rule pass rate on approved drafts (must be 100%),
   first vs final draft on an independent LLM judge's rubric (final must beat first), plus the
   critic's own scores, the share of drafts that passed, and revisions used.

Results go to evals/results/content_eval.json and .md, and one line is added to
evals/results/content_changelog.md.
"""

import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agency.content import brand, config, critic, llm, rules  # noqa: E402
from agency.content.prompts import brief_block  # noqa: E402
from agency.content.schema import RUBRIC_ITEMS, Brief  # noqa: E402
from agency.content.studio import brief_from_request, run, themes_from  # noqa: E402

EVALS = ROOT / "evals"
RESULTS = EVALS / "results"
FIXTURES = json.loads((EVALS / "content_research_fixtures.json").read_text())


def research_for(key):
    return themes_from(FIXTURES[key]) if key else []


# --- 1. rule checker ---

def eval_rules():
    rows, tp, fp, fn = [], 0, 0, 0
    for line in (config.BRAND_DIR / "example_posts.jsonl").read_text().splitlines():
        e = json.loads(line)
        b = Brief(platform=e["platform"], event_id=e["event_id"], as_of=e["as_of"], research_themes=research_for(e["research"]),
                  key_points=e.get("key_points", []))
        got = {v.rule for v in rules.errors(rules.check(e["text"], b, "alt text"))}
        exp = set(e["expect"])
        tp += len(got & exp); fp += len(got - exp); fn += len(exp - got)
        rows.append({"id": e["id"], "label": e["label"], "expected": sorted(exp), "got": sorted(got),
                     "ok": got == exp})
    good = [r for r in rows if r["label"] == "good"]
    bad = [r for r in rows if r["label"] == "bad"]
    return {
        "precision": round(tp / (tp + fp), 3) if tp + fp else 1.0,
        "recall": round(tp / (tp + fn), 3) if tp + fn else 1.0,
        "good_posts_clean": f"{sum(not r['got'] for r in good)}/{len(good)}",
        "bad_posts_caught": f"{sum(bool(r['got']) for r in bad)}/{len(bad)}",
        "rows": rows,
    }


# --- 2. critic calibration ---

def eval_critic():
    lines = [json.loads(l) for l in (config.BRAND_DIR / "example_posts.jsonl").read_text().splitlines()]

    def score(e):
        b = Brief(platform=e["platform"], event_id=e["event_id"], as_of=e["as_of"], research_themes=research_for(e["research"]),
                  key_points=e.get("key_points", []))
        s = critic.critique(b, e["text"], rules.check(e["text"], b, "alt text"))
        return e["id"], e["label"], statistics.mean(x.score for x in s)

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(score, lines))
    g = [m for _, l, m in res if l == "good"]
    bd = [m for _, l, m in res if l == "bad"]
    return {"good_mean": round(statistics.mean(g), 2), "bad_mean": round(statistics.mean(bd), 2),
            "separates": statistics.mean(g) > statistics.mean(bd), "per_post": {i: round(m, 2) for i, _, m in res}}


# --- 3. the loop, scored by an independent judge ---

JUDGE_SYSTEM = """You are an experienced social media editor judging posts for MarketMind Coffee, a
New York coffee shop known for its Saturday Run Club and Friday Night Sessions DJ nights, against
its brand guide. You did not write these
posts. Score strictly; a 5 means you would publish it unchanged.

{docs}

Score each item 1 to 5: warmth, laid_back_tone, event_detail, cta_clarity, platform_fit,
grounded_in_research (reflects what guests said where relevant, honestly; if no research is given,
whether it avoids claims that contradict the feedback in the brand guide)."""


class _JScore(BaseModel):
    item: str
    score: int
    reason: str


class _Judge(BaseModel):
    scores: list[_JScore]


def judge(brief: Brief, text: str) -> float:
    prompt = f"{brief_block(brief)}\n\n<post>\n{text}\n</post>\n\nScore: {', '.join(RUBRIC_ITEMS)}."
    out = llm.generate_json(prompt, _Judge, JUDGE_SYSTEM.format(docs=brand.brand_docs_text()),
                            cache_name="judge", model=config.JUDGE_MODEL)
    by = {s.item.strip().lower().replace(" ", "_"): max(1, min(5, s.score)) for s in out.scores}
    return statistics.mean(by.get(i, 1) for i in RUBRIC_ITEMS)


def load_briefs(n_drafts: int, limit: int | None):
    briefs = []
    for line in (EVALS / "content_briefs.jsonl").read_text().splitlines()[:limit]:
        e = json.loads(line)
        b = brief_from_request(e["request"], platform=e["platform"], event_id=e["event_id"], n_drafts=n_drafts,
                               as_of=e["as_of"], infer_event=False)
        b = b.model_copy(update={"goal": e["goal"] or b.goal, "key_points": b.key_points + e["key_points"],
                                 "research_themes": research_for(e["research"]), "serves_alcohol": e["serves_alcohol"]})
        briefs.append((e["id"], b))
    return briefs


def eval_loop(n_drafts: int, limit: int | None, workers: int):
    briefs = load_briefs(n_drafts, limit)

    def one(item):
        bid, b = item
        r = run(b, save=False)
        rows = []
        for d in r.drafts:
            first, final = d.history[0], next(v for v in reversed(d.history) if v.text == d.text)
            rows.append({
                "brief": bid, "draft": d.draft_id, "platform": b.platform, "status": d.status,
                "revisions": len(d.history) - 1,
                "first_rules_pass": not first.errors, "final_rules_pass": not final.errors,
                "final_rule_errors": [v.rule for v in final.errors],
                "critic_first": first.mean_score, "critic_final": final.mean_score,
                "critic_first_min": first.min_score, "critic_final_min": final.min_score,
                "judge_first": round(judge(b, first.text), 3), "judge_final": round(judge(b, final.text), 3),
                "first_text": first.text, "final_text": final.text,
            })
        return rows

    with ThreadPoolExecutor(workers) as ex:
        rows = [r for rs in ex.map(one, briefs) for r in rs]
    approved = [r for r in rows if r["status"] == "passed"]
    mean = lambda k, rs=rows: round(statistics.mean(r[k] for r in rs), 3) if rs else None  # noqa: E731
    return {
        "briefs": len(briefs), "drafts": len(rows),
        "approved_drafts": len(approved),
        "approved_rule_pass_rate": round(sum(r["final_rules_pass"] for r in approved) / len(approved), 3) if approved else None,
        "first_rule_pass_rate": mean("first_rules_pass"), "final_rule_pass_rate": mean("final_rules_pass"),
        "judge_first_mean": mean("judge_first"), "judge_final_mean": mean("judge_final"),
        "critic_first_mean": mean("critic_first"), "critic_final_mean": mean("critic_final"),
        "mean_revisions": mean("revisions"),
        "final_beats_first": (mean("judge_final") or 0) > (mean("judge_first") or 0),
        "rows": rows,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rules-only", action="store_true")
    p.add_argument("--limit", type=int, help="only the first N briefs")
    p.add_argument("--n-drafts", type=int, default=2, help="drafts per brief (default 2)")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--note", default="", help="what changed, for the change log")
    a = p.parse_args()

    out = {"when": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": config.LLM_MODEL, "judge": config.JUDGE_MODEL,
           "rules": eval_rules()}
    r = out["rules"]
    print(f"Rule checker: precision {r['precision']}, recall {r['recall']}, good posts clean {r['good_posts_clean']}, "
          f"bad posts caught {r['bad_posts_caught']}")
    for row in r["rows"]:
        if not row["ok"]:
            print(f"  {row['id']}: expected {row['expected']}, got {row['got']}")
    if a.rules_only:
        return

    out["critic"] = c = eval_critic()
    print(f"Critic calibration: good {c['good_mean']} vs bad {c['bad_mean']} ({'separates' if c['separates'] else 'DOES NOT separate'})")
    out["loop"] = L = eval_loop(a.n_drafts, a.limit, a.workers)
    print(f"Loop: {L['briefs']} briefs, {L['drafts']} drafts, {L['approved_drafts']} passed the loop, mean revisions {L['mean_revisions']}")
    print(f"  rule pass rate on approved drafts: {L['approved_rule_pass_rate']}  (first drafts {L['first_rule_pass_rate']}, all finals {L['final_rule_pass_rate']})")
    print(f"  judge rubric mean, first -> final: {L['judge_first_mean']} -> {L['judge_final_mean']}  "
          f"({'final beats first' if L['final_beats_first'] else 'final does NOT beat first'})")
    print(f"  critic rubric mean, first -> final: {L['critic_first_mean']} -> {L['critic_final_mean']}")

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "content_eval.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    md = [f"# Content Studio eval, {out['when']}", "",
          f"Model {out['model']}, judge {out['judge']}, {L['briefs']} briefs x {a.n_drafts} drafts.", "",
          "| Metric | Value |", "|---|---|",
          f"| Rule checker precision / recall (example posts) | {r['precision']} / {r['recall']} |",
          f"| Critic mean, good vs bad example posts | {c['good_mean']} vs {c['bad_mean']} |",
          f"| Drafts that passed the loop | {L['approved_drafts']} / {L['drafts']} |",
          f"| Rule pass rate on approved drafts (target 100%) | {L['approved_rule_pass_rate']} |",
          f"| Rule pass rate, first drafts / all final drafts | {L['first_rule_pass_rate']} / {L['final_rule_pass_rate']} |",
          f"| Judge rubric mean, first -> final (final must be higher) | {L['judge_first_mean']} -> {L['judge_final_mean']} |",
          f"| Critic rubric mean, first -> final | {L['critic_first_mean']} -> {L['critic_final_mean']} |",
          f"| Mean revisions per draft | {L['mean_revisions']} |", ""]
    stuck = [x for x in L["rows"] if x["status"] != "passed"]
    if stuck:
        md += ["## Drafts that still need a human", ""] + [f"- {x['brief']} #{x['draft']} ({x['platform']}): rule errors {x['final_rule_errors'] or 'none'}, critic min {x['critic_final_min']}" for x in stuck]
    (RESULTS / "content_eval.md").write_text("\n".join(md) + "\n")
    log = RESULTS / "content_changelog.md"
    if not log.exists():
        log.write_text("# Content Studio change log\n\n| When | Change | Passed loop | Rule pass on approved | Judge first -> final | Critic first -> final | Mean revisions |\n|---|---|---|---|---|---|---|\n")
    with log.open("a") as f:
        f.write(f"| {out['when']} | {a.note or 'run'} | {L['approved_drafts']}/{L['drafts']} | {L['approved_rule_pass_rate']} | "
                f"{L['judge_first_mean']} -> {L['judge_final_mean']} | {L['critic_first_mean']} -> {L['critic_final_mean']} | {L['mean_revisions']} |\n")
    print(f"\nWrote {RESULTS / 'content_eval.md'} and added a line to content_changelog.md")


if __name__ == "__main__":
    main()
