"""Run the router test set and score the planner's routing.

    uv run evals/run_router_evals.py                    # every case, once
    uv run evals/run_router_evals.py --repeat 3         # each case 3 times: is routing consistent?
    uv run evals/run_router_evals.py --category multi   # one category
    uv run evals/run_router_evals.py --case oos_hi      # one case

Only the planner runs (one model call per case), not the specialists, so the whole set takes about
a minute. The plan is tidied first, as it is before running: the route scored is the one that
would run, which follows from the plan's steps. When the planner's own route label disagrees with
its steps, the report counts it.

A case passes when every check holds:
- route:     the route equals expected_route.
- agents:    the steps use expected_agents, in that order if order_matters. Otherwise any order,
             except that content comes last: it writes about what the others found.
- forward:   the step for forward_to's agent uses an earlier step's results.
- follow-up: some step's sub-question contains one of sub_question_has (case-insensitive).
- clean:     a sub-question that mentions the router's machinery ("from the insights data",
             "step 1") goes through the hand-off agent, which rewrites it. evals/check_handoff.py
             checks the rewrites.

Each run is saved to evals/results/ so you can compare runs, e.g. before and after a prompt change.
"""

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so `agency` imports when run as a script

from agency.models import MODEL_NAME  # noqa: E402
from agency.router import PIPELINE_MENTION, plan_request, tidy_plan  # noqa: E402

CASES_PATH = Path(__file__).parent / "router_cases.json"
RESULTS_DIR = Path(__file__).parent / "results"
ROUTES = ["insights", "research", "content", "multi", "out_of_scope"]


def history_messages(case: dict) -> list[dict]:
    out = []
    for user, assistant in case.get("history", []):
        out += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
    return out


def score(case: dict, plan) -> list[dict]:
    """The checks for one case, each {check, passed, detail}."""
    checks = [{"check": "route", "passed": plan.route == case["expected_route"],
               "detail": f"expected {case['expected_route']}, got {plan.route}"}]
    agents = [s.agent for s in plan.steps]

    if "expected_agents" in case:
        expected = case["expected_agents"]
        if case.get("order_matters"):
            ok = agents == expected
        else:
            ok = sorted(agents) == sorted(expected) and ("content" not in agents or agents[-1] == "content")
        checks.append({"check": "agents", "passed": ok, "detail": f"expected {expected}, got {agents}"})

    if "forward_to" in case:
        target = [s for s in plan.steps if s.agent == case["forward_to"]]
        # The Content Studio always gets earlier research, so for content only insights results count.
        ok = bool(target) and bool(target[-1].uses_results_from)
        checks.append({"check": "forward", "passed": ok,
                       "detail": f"{case['forward_to']} step uses {target[-1].uses_results_from if target else 'no step'}"})

    # Specialists don't know about each other. A sub-question that mentions the pipeline is fine
    # only if it uses earlier results: then the hand-off agent rewrites it before it runs.
    leaks = [s.sub_question for s in plan.steps
             if PIPELINE_MENTION.search(s.sub_question) and not s.uses_results_from]
    checks.append({"check": "clean", "passed": not leaks, "detail": f"mentions the pipeline, no hand-off: {leaks}"})

    if "sub_question_has" in case:
        words = [w.lower() for w in case["sub_question_has"]]
        ok = any(w in s.sub_question.lower() for s in plan.steps for w in words)
        checks.append({"check": "follow-up", "passed": ok,
                       "detail": f"needs one of {case['sub_question_has']}"})
    return checks


async def run_case(case: dict, semaphore: asyncio.Semaphore) -> dict:
    async with semaphore:
        start = time.perf_counter()
        try:
            raw = await plan_request(case["message"], history_messages(case))
        except Exception as e:
            return {"id": case["id"], "category": case["category"], "passed": False,
                    "error": f"{type(e).__name__}: {str(e)[:300]}", "route": None,
                    "seconds": round(time.perf_counter() - start, 1)}
        plan = tidy_plan(raw)
        checks = score(case, plan)
        return {
            "id": case["id"], "category": case["category"], "message": case["message"],
            "passed": all(c["passed"] for c in checks), "checks": checks,
            "route": plan.route, "label": raw.route, "label_mismatch": raw.route != plan.route,
            "reason": plan.reason,
            "steps": [s.model_dump() for s in plan.steps],
            "seconds": round(time.perf_counter() - start, 1),
        }


def report(cases: list[dict], runs: list[dict]) -> None:
    by_id = {c["id"]: c for c in cases}
    for r in runs:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"{mark}  {r['id']:<36} {r.get('route') or 'error':<13} {r['seconds']:>5}s")
        if r.get("error"):
            print(f"      error: {r['error']}")
        for c in r.get("checks", []):
            if not c["passed"]:
                print(f"      {c['check']}: {c['detail']}")
        if not r["passed"] and r.get("steps"):
            for i, s in enumerate(r["steps"], start=1):
                print(f"      {i}. {s['agent']}: {s['sub_question']}")

    n, passed = len(runs), sum(r["passed"] for r in runs)
    route_ok = sum(r.get("route") == by_id[r["id"]]["expected_route"] for r in runs)
    print(f"\nPassed {passed}/{n} runs. Route correct in {route_ok}/{n}.")

    print("\nBy expected route:")
    for route in ROUTES:
        rs = [r for r in runs if by_id[r["id"]]["expected_route"] == route]
        if rs:
            print(f"  {route:<13} route {sum(r.get('route') == route for r in rs)}/{len(rs)}"
                  f"   all checks {sum(r['passed'] for r in rs)}/{len(rs)}")

    # Confusion matrix: rows are the expected route, columns the route the plan would run.
    cols = ROUTES + ["error"]
    counts = Counter((by_id[r["id"]]["expected_route"], r.get("route") or "error") for r in runs)
    print("\nConfusion (rows expected, columns got):")
    print(" " * 14 + "".join(f"{c[:8]:>9}" for c in cols))
    for route in ROUTES:
        print(f"  {route:<12}" + "".join(f"{counts[(route, c)] or '.':>9}" for c in cols))

    mismatches = sum(r.get("label_mismatch", False) for r in runs)
    print(f"\nPlanner's route label disagreed with its own steps in {mismatches} of {n} runs (tidied before scoring).")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", help="Run only this case id (repeatable)")
    parser.add_argument("--category", action="append", help="Run only this category (repeatable)")
    parser.add_argument("--repeat", type=int, default=1, help="Run each case this many times")
    parser.add_argument("--concurrency", type=int, default=8, help="Cases to run at once")
    parser.add_argument("--label", default="", help="A note saved with the results")
    args = parser.parse_args()

    cases = json.loads(CASES_PATH.read_text())["cases"]
    if args.case:
        cases = [c for c in cases if c["id"] in args.case]
    if args.category:
        cases = [c for c in cases if c["category"] in args.category]
    if not cases:
        raise SystemExit("No cases match.")

    semaphore = asyncio.Semaphore(args.concurrency)
    runs = await asyncio.gather(*(run_case(c, semaphore) for c in cases for _ in range(args.repeat)))
    report(cases, runs)

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"router_{datetime.now():%Y%m%d-%H%M%S}{'_' + args.label if args.label else ''}.json"
    out.write_text(json.dumps({
        "model": MODEL_NAME, "label": args.label, "repeat": args.repeat,
        "passed": sum(r["passed"] for r in runs), "total": len(runs), "runs": runs,
    }, indent=2))
    print(f"\nSaved {out.relative_to(ROOT)}")
    sys.exit(0 if all(r["passed"] for r in runs) else 1)


if __name__ == "__main__":
    asyncio.run(main())
