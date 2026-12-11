"""Ask the whole assistant (plan, run, combine) from the terminal, and watch the routing:

    uv run -m agency "Which event had the best attendance? Write an Instagram post about it."

Pass several messages to test a conversation: each runs as the next turn of one session.

    uv run -m agency "Which platform gets the most views?" "What about RSVPs?"
"""

import asyncio
import sys

from agents import SQLiteSession

from .router import AGENT_LABELS, handle


def print_plan(plan):
    print(f"  route: {plan.route} ({plan.reason})")
    for i, s in enumerate(plan.steps, start=1):
        uses = f"  [uses step {', '.join(map(str, s.uses_results_from))}]" if s.uses_results_from else ""
        print(f"  {i}. {AGENT_LABELS[s.agent]}: {s.sub_question}{uses}")


def print_step(r):
    status = "" if r.ok else " FAILED"
    print(f"  -> step {r.step} done{status}: {r.sub_question}")
    if r.key_facts:
        print(f"     key facts: {r.key_facts}")
    print(f"     {r.output[:250]}")
    for d in getattr(r.data, "drafts", None) or []:  # the reply only summarizes drafts; show them here
        print(f"\n     Draft {d.draft_id} ({d.angle}, {d.status}):\n     " + d.text.replace("\n", "\n     "))


async def main(messages: list[str]) -> None:
    session = SQLiteSession("cli")  # in memory: the conversation lasts for this command only
    for message in messages:
        print(f"\nYou: {message}")
        turn = await handle(message, session, on_plan=print_plan, on_step=print_step)
        print(f"\nAssistant: {turn.reply}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit('Usage: uv run -m agency "your message" ["a follow-up" ...]')
    asyncio.run(main(sys.argv[1:]))
