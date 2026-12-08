"""How a Brief is shown to the generator, the critic and the eval judge."""

from . import brand
from .schema import Brief


def brief_block(brief: Brief) -> str:
    spec = brand.PLATFORMS[brief.platform]
    lines = [
        f"Platform: {spec.name}. Hard limit {spec.hard_limit} characters; target {spec.target[0]} to {spec.target[1]}. "
        f"Hashtags: {spec.hashtags[0]} to {spec.hashtags[1]}"
        + (", including #MarketMindCoffee, all at the end" if brief.platform in ("instagram", "tiktok") else "")
        + f". Emoji: at most {spec.max_emoji}. CTA style: {spec.cta_examples}.",
        f"Goal: {brief.goal or 'not given'}",
        f"Audience: {brief.audience}",
    ]
    if brief.key_points:
        lines.append("Key points the post must carry:\n" + "\n".join(f"- {k}" for k in brief.key_points))
    facts = brand.event_facts(brief.event_id)
    if facts:
        lines.append(
            f"Event: {facts['name']}" + (f" ({facts['series']})" if facts["series"] != facts["name"] else "")
            + f", {facts['date_display']}, {facts['start']} to {facts['end']}. "
            + (f"{facts['host_role'].capitalize()}: {facts['host_name']} (credit by name, spelled exactly like this). "
               if facts["host_name"] else "")
            + f"Capacity {facts['capacity']}. "
            + ("Serves alcohol: posts must say \"21+ with ID\"." if brief.serves_alcohol else "No alcohol is served.")
        )
    if brief.as_of:
        lines.append(f"Today's date: {brief.as_of}")
    if brief.research_themes:
        th = []
        for t in brief.research_themes:
            qs = "\n".join(f'    quote [{q.doc_id}]: "{q.quote}"' for q in t.quotes)
            th.append(f"- {t.theme} ({t.mentions} mentions): {t.summary}" + (f"\n{qs}" if qs else ""))
        lines.append("What guests told us (from the Customer Researcher):\n" + "\n".join(th))
    else:
        lines.append("What guests told us: no research was passed for this brief.")
    if brief.request:
        lines.append(f"Original request: {brief.request}")
    return "\n\n".join(lines)
