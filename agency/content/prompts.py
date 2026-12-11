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
    d = brief.details
    if d and not facts:
        lines.append("Event: " + ". ".join(x for x in (
            d.name, f"Date: {d.date_display}" if d.date else "", f"Time: {d.time}" if d.time else "",
            f"Place: {d.place}" if d.place else "",
            f"Host: {d.host} (credit by name, spelled exactly like this)" if d.host else "") if x)
            + ". State the date, time and place. No alcohol is served.")
        if d.past:
            lines.append("This event has already happened: the post is a recap. Don't ask people to RSVP to it.")
    if not facts and not d:
        # The platform CTA styles are written for events ("RSVP at the link in bio", "save a spot").
        # Without this, a post with no event asks for an RSVP to nothing, the critic marks it down,
        # and the reviser keeps it.
        lines.append("This post isn't about an event, so there is nothing to RSVP to. Its one call to action "
                     "fits the platform's style and points to the shop or to the action the key points give, e.g. "
                     "\"Find us at the link in bio\" or \"Sign up at the counter\". Don't ask for an RSVP or to save a spot.")
    if brief.as_of:
        lines.append(f"Today's date: {brief.as_of}")
        if facts and facts["date"] < brief.as_of:
            # The platform CTA styles ("RSVP at the link in bio", "save a spot") are for upcoming
            # events. Without this, a recap's CTA swings between "RSVPs to a past event" and "not an
            # approved CTA style" and never passes.
            lines.append("This event has already happened: the post is a recap. Its one call to action points to "
                         "what's next, in the platform's CTA style, e.g. \"Save a spot for the next one at the link "
                         "in bio\". Don't ask people to RSVP to this event.")
    if brief.research_themes:
        th = []
        for t in brief.research_themes:
            qs = "\n".join(f'    quote [{q.doc_id}]: "{q.quote}"' for q in t.quotes)
            th.append(f"- {t.theme} ({t.mentions} mentions): {t.summary}" + (f"\n{qs}" if qs else ""))
        lines.append("What guests told us (from the Customer Researcher):\n" + "\n".join(th))
    else:
        lines.append("What guests told us: no research was passed for this brief.")
    if brief.photo:
        lines.append(f"The post goes with a photo (background only, the post doesn't have to describe it): {brief.photo}")
    if brief.request:
        lines.append(f"Original request (facts it states are part of the brief): {brief.request}")
    return "\n\n".join(lines)
