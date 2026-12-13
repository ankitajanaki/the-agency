"""Brand knowledge the generator, critic and rule checks share: the three brand docs, the
event list, the per-platform limits and the banned word lists."""

import json
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from . import config


@lru_cache(maxsize=None)
def doc(name: str) -> str:
    """'brand_voice', 'platform_rules' or 'compliance_rules'."""
    return (config.BRAND_DIR / f"{name}.md").read_text()


def brand_docs_text() -> str:
    return "\n\n".join(f"<{n}>\n{doc(n)}\n</{n}>" for n in ("brand_voice", "platform_rules", "compliance_rules"))


@dataclass(frozen=True)
class PlatformSpec:
    name: str
    hard_limit: int
    target: tuple[int, int]
    hashtags: tuple[int, int]
    max_emoji: int
    cta_examples: str


# Mirrors data/brand/platform_rules.md. Keep the two in sync.
PLATFORMS = {
    "instagram": PlatformSpec("Instagram", 2200, (125, 300), (3, 5), 2, '"RSVP at the link in bio", "save a spot"'),
    "tiktok": PlatformSpec("TikTok", 2200, (40, 150), (2, 4), 2, '"see you Saturday at 8", "follow for Friday lineups"'),
    "x": PlatformSpec("X", 280, (100, 240), (0, 2), 1, 'one short link or "come through"'),
    "linkedin": PlatformSpec("LinkedIn", 3000, (400, 1200), (0, 3), 0, '"learn more", "come say hi"'),
}

PLATFORM_ALIASES = {
    "instagram": "instagram", "insta": "instagram", "ig": "instagram", "reel": "instagram",
    "tiktok": "tiktok", "tik tok": "tiktok",
    "x": "x", "twitter": "x", "tweet": "x", "tweets": "x",
    "linkedin": "linkedin",
}

# Compliance rule 1, exactly as listed in compliance_rules.md.
BANNED_PHRASES = ["best coffee", "best in town", "best in brooklyn", "best in nyc", "best in new york", "#1",
                  "number one", "world-class", "award-winning", "the only"]

# brand_voice.md "Words we avoid": phrase -> what to try instead.
AVOID_WORDS = {
    "best": 'say "our favorite" or "we\'re proud of"',
    "world class": 'say "we\'re proud of"',
    "epic": 'say "a good one" or "deep"', "insane": 'say "a good one" or "warm"', "lit": 'say "warm" or "deep"',
    "banger": 'name the record or the style instead', "bangers": 'name the records or the style instead',
    "guys": 'say "friends", "neighbors", "everyone" or "y\'all"',
    "hurry": 'say "save a spot"', "last chance": 'say "save a spot"', "don't miss out": 'say "come through"',
    "dont miss out": 'say "come through"', "don't miss": 'say "come through"', "fomo": 'say "save a spot"',
    "artisanal": "describe the actual thing", "curated": "describe the actual thing",
    "no excuses": 'say "all paces welcome"', "no pain no gain": 'say "all paces welcome"',
    "no pain, no gain": 'say "all paces welcome"', "beast mode": 'say "at your own pace"',
    "crush it": 'say "enjoy the run"', "crush your goals": 'say "enjoy the run"',
}

# Compliance rule 8: no loud / all-night framing (it matters most for Friday Night Sessions).
LATE_NIGHT_PHRASES = ["all night", "all-night", "until 2am", "till 2am", "til 2am", "until late", "till late", "the whole night", "all evening long",
                      "til late", "into the morning", "till dawn", "until dawn", "get loud", "turn it up",
                      "loud and proud", "crank it"]

# Compliance rule 7: claims that the café changed something ("we turned it down", "we've added more
# seating"). Allowed only when the brief's key points state the change.
CHANGE_CLAIM_RE = (r"\b(we|we've|we have|we're|we are|we just)\s+(already\s+|finally\s+|now\s+)?"
                   r"(turned|turning|lowered|lowering|dialed|dialled|toned|added|adding|fixed|installed|extended|"
                   r"launched|set up|setting up|opened up|moved|brought in|made|changed|upgraded|expanded|rearranged)\b"
                   r"|\b(is|are) now (live|open|available|quieter|lower)\b|\bnew (hours|menu|seating|corner)\b")

ALCOHOL_WORDS = ["beer", "beers", "wine", "cocktail", "cocktails", "booze", "boozy", "happy hour",
                 "open bar", "bar tab", "mezcal", "tequila", "spritz", "drunk", "21+"]


@lru_cache(maxsize=1)
def competitors() -> list[str]:
    return json.loads((config.BRAND_DIR / "competitors.json").read_text())["names"]


@lru_cache(maxsize=1)
def client_settings() -> dict:
    """data/ui.json: the client's name, tagline and look."""
    return json.loads((config.DATA_DIR / "ui.json").read_text())


@lru_cache(maxsize=1)
def events_data() -> dict:
    return json.loads(config.EVENTS_PATH.read_text())


def event(event_id: str | None) -> dict | None:
    if not event_id:
        return None
    return next((e for e in events_data()["events"] if e["event_id"] == event_id), None)


def campaign(campaign_id: str | None) -> dict | None:
    return next((c for c in events_data()["campaigns"] if c["campaign_id"] == campaign_id), None)


def host_names() -> list[str]:
    """Everyone who hosts events: run leaders and DJs."""
    return sorted({e["host_name"] for e in events_data()["events"] if e.get("host_name")})


SERIES_BY_TYPE = {"run_club": "Saturday Run Club", "dj_night": "Friday Night Sessions"}


def event_facts(event_id: str | None) -> dict | None:
    """Event details a post may state: name, host (run leader or DJ), date, start/end time, campaign."""
    e = event(event_id)
    if not e:
        return None
    d = date.fromisoformat(e["event_date"])
    start, end = config.EVENT_TIMES.get(e["type"], ("", ""))
    c = campaign(e["campaign_id"]) or {}
    return {
        # The series is the recurring event (Friday Night Sessions sit inside the Loyalty Launch campaign).
        "event_id": e["event_id"], "name": e["name"], "series": SERIES_BY_TYPE.get(e["type"], c.get("name", "")),
        "campaign": c.get("name", ""), "type": e["type"],
        "host_name": e.get("host_name"), "host_role": e.get("host_role") or "host", "date": e["event_date"],
        "date_display": f"{d.strftime('%a %b')} {d.day}",  # "Sat Dec 12"
        "start": start, "end": end, "capacity": e["capacity"],
    }


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()
