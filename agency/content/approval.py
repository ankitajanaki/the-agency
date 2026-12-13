"""Human-in-the-loop approval. Nothing is "published" until a person approves it: approving a
draft re-runs the hard rule checks and, if they pass, appends it to data/content/scheduled.jsonl
with status "scheduled".

    uv run python -m agency.content.approval --list                       # recent runs and their drafts
    uv run python -m agency.content.approval <run_id> 1 3 --by Noor       # approve drafts 1 and 3
    uv run python -m agency.content.approval --scheduled                  # what is scheduled
"""

import argparse
from datetime import date, datetime, timedelta

from pydantic import BaseModel

from . import brand, config, rules
from .schema import ContentResponse


class ScheduledPost(BaseModel):
    post_id: str
    run_id: str
    draft_id: int
    platform: str
    event_id: str | None
    text: str
    alt_text: str
    image: str | None = None  # file in data/content/images
    status: str = "scheduled"
    scheduled_for: str
    approved_by: str
    approved_at: str
    research_doc_ids: list[str] = []


class ApprovalError(Exception):
    pass


def load_run(run_id: str) -> ContentResponse:
    path = config.RUNS_DIR / f"{run_id}.json"
    if not path.exists():
        raise ApprovalError(f"No run {run_id} in {config.RUNS_DIR}. Use --list to see runs.")
    return ContentResponse.model_validate_json(path.read_text())


def _default_slot(event_id: str | None) -> str:
    """Two days before an upcoming event at 10am, otherwise tomorrow at 10am."""
    tomorrow = date.today() + timedelta(days=1)
    f = brand.event_facts(event_id)
    if f:
        d = date.fromisoformat(f["date"]) - timedelta(days=2)
        if d >= tomorrow:
            return f"{d.isoformat()}T10:00"
    return f"{tomorrow.isoformat()}T10:00"


def scheduled() -> list[ScheduledPost]:
    if not config.SCHEDULED_PATH.exists():
        return []
    return [ScheduledPost.model_validate_json(l) for l in config.SCHEDULED_PATH.read_text().splitlines() if l.strip()]


def approve(run_id: str, draft_id: int, approved_by: str, scheduled_for: str | None = None,
            text: str | None = None, allow_needs_review: bool = False) -> ScheduledPost:
    """Approve one draft. `text` lets the person edit it first; the edit is rule-checked too."""
    if not approved_by.strip():
        raise ApprovalError("An approval needs the approver's name.")
    run = load_run(run_id)
    d = next((d for d in run.drafts if d.draft_id == draft_id), None)
    if d is None:
        raise ApprovalError(f"Run {run_id} has no draft {draft_id}.")
    if d.status != "passed" and text is None and not allow_needs_review:
        raise ApprovalError(f"Draft {draft_id} is marked needs_review. Edit it (pass the new text) or approve it explicitly.")
    final_text = text if text is not None else d.text
    errs = rules.errors(rules.check(final_text, run.brief, d.alt_text))
    if errs:
        raise ApprovalError("Can't schedule, the post breaks hard rules:\n" + "\n".join(f"- {e.message}" for e in errs))
    post_id = f"{run_id}-{draft_id}"
    if any(p.post_id == post_id for p in scheduled()):
        raise ApprovalError(f"{post_id} is already scheduled.")
    post = ScheduledPost(post_id=post_id, run_id=run_id, draft_id=draft_id, platform=run.brief.platform,
                         event_id=run.brief.event_id, text=final_text, alt_text=d.alt_text, image=d.image,
                         scheduled_for=scheduled_for or _default_slot(run.brief.event_id), approved_by=approved_by,
                         approved_at=datetime.now().isoformat(timespec="seconds"), research_doc_ids=d.research_doc_ids)
    config.SCHEDULED_PATH.parent.mkdir(parents=True, exist_ok=True)
    with config.SCHEDULED_PATH.open("a") as f:
        f.write(post.model_dump_json() + "\n")
    return post


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_id", nargs="?")
    p.add_argument("draft_ids", nargs="*", type=int)
    p.add_argument("--by", help="who is approving")
    p.add_argument("--at", help="when to post, e.g. 2026-12-09T10:00 (default: 2 days before the event)")
    p.add_argument("--force", action="store_true", help="approve a needs_review draft as is (rules still apply)")
    p.add_argument("--list", action="store_true", help="list recent runs")
    p.add_argument("--scheduled", action="store_true", help="list scheduled posts")
    a = p.parse_args()
    if a.list:
        for path in sorted(config.RUNS_DIR.glob("*.json"))[-10:]:
            r = ContentResponse.model_validate_json(path.read_text())
            print(f"{r.run_id}  {r.brief.platform}  {r.brief.event_id or '-'}  " +
                  "  ".join(f"#{d.draft_id}:{d.status}" for d in r.drafts))
        return
    if a.scheduled:
        for s in scheduled():
            print(f"{s.scheduled_for}  {s.platform}  {s.post_id}  by {s.approved_by}\n  {s.text[:120]}...")
        return
    if not a.run_id or not a.draft_ids or not a.by:
        p.error("give a run_id, one or more draft numbers, and --by <name>")
    for i in a.draft_ids:
        try:
            post = approve(a.run_id, i, a.by, a.at, allow_needs_review=a.force)
            print(f"Scheduled draft {i} for {post.scheduled_for} ({post.post_id}).")
        except ApprovalError as e:
            print(f"Draft {i} not scheduled. {e}")


if __name__ == "__main__":
    main()
