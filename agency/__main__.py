"""Ask the whole assistant (router plus specialists) from the terminal, and watch the routing:

    uv run -m agency "Which campaign had the best ROAS? Write an Instagram post about it."

Pass several messages to test a conversation: each runs as the next turn of one session.

    uv run -m agency "Which platform gets the most views?" "What about RSVPs?"
"""

import asyncio
import json
import sys

from agents import RunHooks, Runner, SQLiteSession

from .router import MAX_TURNS, router_agent


class PrintRouting(RunHooks):
    async def on_tool_end(self, context, agent, tool, result):
        args = json.loads(getattr(context, "tool_arguments", None) or "{}")
        print(f"  -> {tool.name}: {args.get('input', args)}")
        print(f"     {str(result)[:250]}")


async def main(messages: list[str]) -> None:
    session = SQLiteSession("cli")  # in memory: the conversation lasts for this command only
    for message in messages:
        print(f"\nYou: {message}")
        result = await Runner.run(router_agent, message, session=session, max_turns=MAX_TURNS, hooks=PrintRouting())
        print(f"\nAssistant: {result.final_output}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit('Usage: uv run -m agency "your message" ["a follow-up" ...]')
    asyncio.run(main(sys.argv[1:]))
