"""Run the Insights Analyst eval cases and score them.

    uv run evals/run_insights_evals.py                       # every case, once
    uv run evals/run_insights_evals.py --repeat 3            # each case 3 times: is it consistent?
    uv run evals/run_insights_evals.py --category story      # one category
    uv run evals/run_insights_evals.py --case entity_twitter # one case
    uv run evals/run_insights_evals.py --label no-descriptions

Expected values come from each case's reference SQL, run against the database at eval time.
Most checks are deterministic. 'judge' checks ask a model to grade the answer against a rubric:
use them only for behavior that string matching can't score (refusals, "no data" answers).

Each run is saved to evals/results/ so you can compare runs, e.g. before and after a prompt change.
"""

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so `agency` imports when run as a script

from agents import Agent, RunHooks, Runner  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from agency.insights import run_insights  # noqa: E402
from agency.insights.db import MAPPINGS_PATH, run_query  # noqa: E402
from agency.models import GEMINI_SETTINGS, MODEL_NAME, gemini  # noqa: E402

CASES_PATH = Path(__file__).parent / "insights_cases.json"
RESULTS_DIR = Path(__file__).parent / "results"
RELATIVE_TOLERANCE = 0.005  # on top of the answer's own rounding


# --- Capturing what the agent did ---

class RecordToolCalls(RunHooks):
    def __init__(self):
        self.calls = []

    async def on_tool_end(self, context, agent, tool, result):
        args = json.loads(getattr(context, "tool_arguments", None) or "{}")
        text = str(result)
        failed = text.startswith("Rejected") or '"error"' in text[:20]
        self.calls.append({"tool": tool.name, "args": args, "failed": failed, "result": text[:500]})


# --- Deterministic checks ---

_NUMBER = re.compile(
    r"(?<![\w.\-/])\$?(\d[\d,]*(?:\.\d+)?)\s*(%|percent\b|million\b|thousand\b|[kKmM]\b)?"
)
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}


def numbers_in(text: str) -> list[tuple[float, float]]:
    """Every number stated in the text, as (value, half its rounding unit).

    '0.8%' is (0.8, 0.05) and also (0.008, 0.0005): a rate can be written either way.
    '1.07 million' is (1070000, 5000). The half-unit lets '$374' match 373.91.
    """
    found = []
    for digits, suffix in _NUMBER.findall(text):
        digits = digits.replace(",", "")
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        value, half = float(digits), 0.5 * 10 ** -decimals
        suffix = suffix.lower()
        if suffix in _SCALE:
            value, half = value * _SCALE[suffix], half * _SCALE[suffix]
        found.append((value, half))
        if suffix in ("%", "percent"):
            found.append((value / 100, half / 100))
    return found


def states_number(answer: str, expected: float) -> bool:
    return any(abs(value - expected) <= max(half, RELATIVE_TOLERANCE * abs(expected))
               for value, half in numbers_in(answer))


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def reference_value(sql: str):
    result = run_query(sql)
    if "error" in result or not result["rows"]:
        raise ValueError(f"Reference SQL failed: {result.get('error', 'no rows')}: {sql}")
    return result["rows"][0][0]


# --- The judge, for behavior checks ---

class Verdict(BaseModel):
    passed: bool
    reason: str


judge_agent = Agent(
    name="Eval judge",
    instructions=(
        "You grade a data analyst's answer against a rubric. Pass only if the answer meets "
        "every part of the rubric. Judge only what the answer says, not how it could be improved. "
        "Give a one-sentence reason."
    ),
    model=gemini(),
    model_settings=GEMINI_SETTINGS,
    output_type=Verdict,
)


async def judge(question: str, answer: str, rubric: str) -> tuple[bool, str]:
    prompt = f"Question: {question}\n\nAnswer: {answer}\n\nRubric: {rubric}"
    verdict = (await Runner.run(judge_agent, prompt)).final_output
    return verdict.passed, verdict.reason


# --- Scoring one case ---

def fill_rubric(rubric: str, values: dict[str, str]) -> str:
    """Put reference values into a judge rubric: {name} becomes the result of values[name]'s SQL.

    Rubrics that quote numbers this way stay correct when the data changes, like number_sql does.
    """
    return rubric.format(**{name: reference_value(sql) for name, sql in values.items()})


async def score(case: dict, answer: str, executed_sql: list[str], tools_called: set[str]) -> list[dict]:
    results = []
    for check in case["checks"]:
        kind = next(k for k in check if k != "values")  # 'values' only feeds a judge rubric
        spec = check[kind]
        if kind in ("number", "number_sql"):
            expected = spec if kind == "number" else reference_value(spec)
            passed = states_number(answer, float(expected))
            detail = f"expected {expected:,.4g}" + ("" if passed else " - not stated in the answer")
        elif kind in ("contains", "contains_sql"):
            expected = spec if kind == "contains" else reference_value(spec)
            passed = _normalize(expected) in _normalize(answer)
            detail = f"expected '{expected}'" + ("" if passed else " - not in the answer")
        elif kind == "excludes":
            passed = spec.lower() not in answer.lower()
            detail = f"must not contain '{spec}'"
        elif kind == "sql_matches":
            passed = any(re.search(spec, sql) for sql in executed_sql)
            detail = f"a query matching /{spec}/" + ("" if passed else " - no query ran with it")
        elif kind == "tool_called":
            passed = spec in tools_called
            detail = f"called {spec}" if passed else f"never called {spec}"
        elif kind == "judge":
            passed, detail = await judge(case["question"], answer, fill_rubric(spec, check.get("values", {})))
        else:
            raise ValueError(f"Unknown check type '{kind}' in case {case['id']}")
        results.append({"check": kind, "passed": passed, "detail": detail})
    return results


async def run_case(case: dict, semaphore: asyncio.Semaphore) -> dict:
    async with semaphore:
        hooks = RecordToolCalls()
        start = time.monotonic()
        answer, sql, error, tokens, ran_out_of_turns = "", [], None, None, False
        try:
            result = await run_insights(case["question"], hooks=hooks)
            answer, sql = result.final_output.answer, result.final_output.sql
            tokens = result.context_wrapper.usage.total_tokens
            ran_out_of_turns = result.context_wrapper.context.get("ran_out_of_turns", False)
        except Exception as e:  # max turns, model errors: the case fails, the run goes on
            error = f"{type(e).__name__}: {str(e)[:300]}"
        seconds = round(time.monotonic() - start, 1)

        executed_sql = [c["args"].get("query", "") for c in hooks.calls if c["tool"] == "run_sql"]
        if error:
            checks = [{"check": next(k for k in c if k != "values"), "passed": False, "detail": f"run failed: {error}"}
                      for c in case["checks"]]
        else:
            checks = await score(case, answer, executed_sql, {c["tool"] for c in hooks.calls})

        return {
            "id": case["id"], "category": case["category"], "question": case["question"],
            "passed": all(c["passed"] for c in checks), "checks": checks,
            "answer": answer, "reported_sql": sql, "error": error,
            "tool_calls": len(hooks.calls), "failed_tool_calls": sum(c["failed"] for c in hooks.calls),
            "calls": hooks.calls, "seconds": seconds, "tokens": tokens, "ran_out_of_turns": ran_out_of_turns,
        }


# --- Report ---

def report(runs: list[dict]) -> None:
    for run in runs:
        mark = "PASS" if run["passed"] else "FAIL"
        fallback = "  (hit turn limit, answered from findings)" if run["ran_out_of_turns"] else ""
        print(f"{mark}  {run['id']:<34} {run['tool_calls']:>2} tools, {run['failed_tool_calls']} failed, {run['seconds']:>5}s{fallback}")
        if not run["passed"]:
            for check in run["checks"]:
                if not check["passed"]:
                    print(f"        x {check['check']}: {check['detail']}")
            print(f"        answer: {run['answer'][:300] or run['error']}")

    print("\nBy category:")
    for category in dict.fromkeys(r["category"] for r in runs):
        group = [r for r in runs if r["category"] == category]
        print(f"  {category:<8} {sum(r['passed'] for r in group)}/{len(group)}")

    ids = list(dict.fromkeys(r["id"] for r in runs))
    if len(runs) > len(ids):  # --repeat: show which cases are flaky
        print("\nConsistency (passes / runs):")
        for case_id in ids:
            group = [r for r in runs if r["id"] == case_id]
            passes = sum(r["passed"] for r in group)
            if 0 < passes < len(group):
                print(f"  flaky  {case_id}: {passes}/{len(group)}")

    checks = [c for r in runs for c in r["checks"]]
    print(f"\nCases:  {sum(r['passed'] for r in runs)}/{len(runs)} passed")
    print(f"Checks: {sum(c['passed'] for c in checks)}/{len(checks)} passed")
    print(f"Turn-limit fallback used in {sum(r['ran_out_of_turns'] for r in runs)} of {len(runs)} runs")
    print(f"Avg {sum(r['tool_calls'] for r in runs) / len(runs):.1f} tool calls, "
          f"{sum(r['failed_tool_calls'] for r in runs)} failed tool calls in total, "
          f"avg {sum(r['seconds'] for r in runs) / len(runs):.1f}s per case")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", help="Run only this case id (repeatable)")
    parser.add_argument("--category", action="append", help="Run only this category (repeatable)")
    parser.add_argument("--repeat", type=int, default=1, help="Run each case this many times")
    parser.add_argument("--concurrency", type=int, default=4, help="Cases to run at once")
    parser.add_argument("--label", default="", help="A note saved with the results, e.g. 'no-descriptions'")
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
    report(runs)

    mappings = json.loads(MAPPINGS_PATH.read_text())
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"insights_{datetime.now():%Y%m%d-%H%M%S}{'_' + args.label if args.label else ''}.json"
    out.write_text(json.dumps({
        "label": args.label, "model": MODEL_NAME, "repeat": args.repeat,
        "mappings_have_descriptions": any(t["description"] for t in mappings["tables"]),
        "passed": sum(r["passed"] for r in runs), "total": len(runs), "runs": runs,
    }, indent=2, default=str))
    print(f"\nSaved {out.relative_to(ROOT)}")
    sys.exit(0 if all(r["passed"] for r in runs) else 1)


if __name__ == "__main__":
    asyncio.run(main())
