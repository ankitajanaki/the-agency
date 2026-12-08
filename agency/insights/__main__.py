"""Ask the Insights Analyst one question from the terminal, and watch its tool calls:

    uv run -m agency.insights "Which platform drives the most RSVPs?"
"""

import asyncio
import json
import sys

from agents import RunHooks

from . import run_insights


class PrintToolCalls(RunHooks):
    async def on_tool_end(self, context, agent, tool, result):
        args = json.loads(getattr(context, "tool_arguments", None) or "{}")
        shown = args.get("query") or ", ".join(f"{k}={v!r}" for k, v in args.items())
        print(f"  -> {tool.name}({shown})")
        if '"error"' in str(result) or str(result).startswith("Rejected"):
            print(f"     {str(result)[:300]}")


async def main(question: str) -> None:
    print(f"Q: {question}\n")
    result = await run_insights(question, hooks=PrintToolCalls())
    output = result.final_output
    if result.context_wrapper.context.get("ran_out_of_turns"):
        print("\n(Hit the turn limit: this answer was written from the queries already run.)")
    print(f"\nA: {output.answer}\n")
    for query in output.sql:
        print(f"SQL: {query}\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit('Usage: uv run -m agency.insights "your question"')
    asyncio.run(main(" ".join(sys.argv[1:])))
