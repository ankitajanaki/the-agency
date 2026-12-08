"""Generate the coffee shop's marketing database: data/marketing.db (SQLite).

Run once, offline, before the Insights Analyst:

    uv run scripts/generate_marketing_data.py

The data is fake but not random noise. A few stories are built in on purpose, so demos
and evals have known right answers. They are set in STORY below and checked at the end:

  1. TikTok gets the most views (impressions), but Instagram drives the most RSVPs.
  2. The paid Pre-Opening Teaser spends the most but converts the least
     (fewest conversions, highest cost per conversion). It also gets the most impressions of any
     campaign: paid reach doesn't mean customers.
  3. Saturday Run Club brings the most repeat visits.

The shop runs two kinds of recurring event: the Saturday Run Club (the main one, every Saturday
at 8am) and Friday Night Sessions, a DJ night on six Fridays from 8 to 11pm that members of the
loyalty program get early RSVP to.

Metric definitions (these go in the agent's glossary, so it computes them the same way):
  - cost per conversion = campaigns.spend_usd / number of conversions for that campaign
  - show-up rate        = attended RSVPs / all RSVPs
  - repeat visit        = a conversion of type 'repeat_visit': a contact attending an event
                          after the first event they attended

Seeded: every run builds the identical database. If a check at the end fails, the build
fails, so a change to STORY can't quietly break an eval answer.
"""

import random
import re
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

from faker import Faker

# --- 1. Config ---

SEED = 42
DATA = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA / "marketing.db"

SHOP_NAME = "MarketMind Coffee"
OPENING_DAY = date(2026, 7, 10)       # Grand Opening Weekend is Fri Jul 10 to Sun Jul 12
END_DATE = date(2026, 12, 6)          # last day of data

rng = random.Random(SEED)             # every random draw goes through this one generator
Faker.seed(SEED)
fake = Faker("en_US")

PLATFORMS = ["instagram", "tiktok", "x", "linkedin"]
# Where contacts live. Weights are relative: most contacts are spread across both boroughs.
NEIGHBORHOOD_WEIGHTS = {
    # Manhattan
    "Harlem": 6, "Morningside Heights": 5, "Upper West Side": 7, "Upper East Side": 6,
    "Midtown": 4, "Chelsea": 6, "Greenwich Village": 6, "East Village": 8,
    "Lower East Side": 7, "SoHo": 4, "Tribeca": 3, "Financial District": 4,
    # Brooklyn
    "Williamsburg": 10, "Greenpoint": 7, "Bushwick": 8, "Bedford-Stuyvesant": 6,
    "Fort Greene": 5, "Park Slope": 7, "Prospect Heights": 5, "Crown Heights": 6,
    "Brooklyn Heights": 4, "DUMBO": 3,
}
NEIGHBORHOODS = list(NEIGHBORHOOD_WEIGHTS)
CONTACT_SOURCES = ["instagram", "tiktok", "x", "linkedin", "walk_in", "referral"]
CONTACT_SOURCE_WEIGHTS = [40, 22, 6, 3, 17, 12]
RUN_LEADERS = ["Maya Chen", "Andre Brooks", "Priya Raman", "Sam Okafor", "Lucia Torres"]
DJS = ["DJ Crema", "Lo-Fi Lena", "Selector Ruiz", "DJ Static Bloom"]

# --- 2. Schema ---

SCHEMA = """
CREATE TABLE campaigns (
    campaign_id  INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL UNIQUE,
    channel      TEXT    NOT NULL CHECK (channel IN ('paid_social', 'organic_social', 'events', 'email')),
    is_paid      INTEGER NOT NULL CHECK (is_paid IN (0, 1)),
    start_date   TEXT    NOT NULL,
    end_date     TEXT    NOT NULL,
    budget_usd   REAL    NOT NULL CHECK (budget_usd >= 0),
    spend_usd    REAL    NOT NULL CHECK (spend_usd >= 0),
    goal         TEXT    NOT NULL,
    CHECK (end_date >= start_date)
);

CREATE TABLE social_posts (
    post_id      INTEGER PRIMARY KEY,
    campaign_id  INTEGER NOT NULL REFERENCES campaigns (campaign_id),
    platform     TEXT    NOT NULL CHECK (platform IN ('instagram', 'tiktok', 'x', 'linkedin')),
    posted_at    TEXT    NOT NULL,
    text         TEXT    NOT NULL,
    impressions  INTEGER NOT NULL CHECK (impressions >= 0),
    clicks       INTEGER CHECK (clicks >= 0),            -- NULL when the platform didn't report it
    likes        INTEGER NOT NULL CHECK (likes >= 0),
    shares       INTEGER NOT NULL CHECK (shares >= 0),
    comments     INTEGER NOT NULL CHECK (comments >= 0),
    CHECK (clicks IS NULL OR clicks <= impressions)
);

CREATE TABLE events (
    event_id     INTEGER PRIMARY KEY,
    campaign_id  INTEGER NOT NULL REFERENCES campaigns (campaign_id),
    name         TEXT    NOT NULL,
    event_date   TEXT    NOT NULL,
    type         TEXT    NOT NULL CHECK (type IN ('popup', 'grand_opening', 'run_club', 'dj_night')),
    host_name    TEXT,                                   -- DJ, run leader, etc. NULL for pop-ups
    cost_usd     REAL    NOT NULL CHECK (cost_usd >= 0),
    capacity     INTEGER NOT NULL CHECK (capacity > 0)
);

CREATE TABLE contacts (
    contact_id   INTEGER PRIMARY KEY,
    first_name   TEXT    NOT NULL,
    email        TEXT    NOT NULL UNIQUE,
    neighborhood TEXT    NOT NULL,
    source       TEXT    NOT NULL CHECK (source IN ('instagram', 'tiktok', 'x', 'linkedin', 'walk_in', 'referral')),
    signup_date  TEXT    NOT NULL
);

CREATE TABLE rsvps (
    rsvp_id         INTEGER PRIMARY KEY,
    event_id        INTEGER NOT NULL REFERENCES events (event_id),
    contact_id      INTEGER NOT NULL REFERENCES contacts (contact_id),
    source_platform TEXT    NOT NULL CHECK (source_platform IN ('instagram', 'tiktok', 'x', 'linkedin', 'email')),
    rsvp_at         TEXT    NOT NULL,
    attended        INTEGER NOT NULL CHECK (attended IN (0, 1)),
    UNIQUE (event_id, contact_id)
);

CREATE TABLE conversions (
    conversion_id INTEGER PRIMARY KEY,
    contact_id    INTEGER NOT NULL REFERENCES contacts (contact_id),
    campaign_id   INTEGER NOT NULL REFERENCES campaigns (campaign_id),
    converted_at  TEXT    NOT NULL,
    type          TEXT    NOT NULL CHECK (type IN ('first_order', 'loyalty_signup', 'repeat_visit')),
    revenue_usd   REAL    NOT NULL CHECK (revenue_usd >= 0)
);

CREATE INDEX idx_posts_campaign       ON social_posts (campaign_id);
CREATE INDEX idx_events_campaign      ON events (campaign_id);
CREATE INDEX idx_rsvps_event          ON rsvps (event_id);
CREATE INDEX idx_rsvps_contact        ON rsvps (contact_id);
CREATE INDEX idx_conversions_campaign ON conversions (campaign_id);
CREATE INDEX idx_conversions_contact  ON conversions (contact_id);
"""

# --- 3. Story settings: the only place that decides what's true in the data ---

STORY = {
    # Story 1: reach multiplier per platform. TikTok posts reach the most people...
    "platform_reach": {"instagram": 1.5, "tiktok": 3.5, "x": 0.5, "linkedin": 0.25},
    # ...but RSVPs mostly come from Instagram.
    "rsvp_source_share": {"instagram": 50, "tiktok": 18, "x": 8, "linkedin": 4, "email": 20},
    # Story 2: chance a contact places a first order, by the campaign that acquired them.
    # The paid teaser buys lots of attention and sign-ups but few orders.
    "first_order_rate": {"Pre-Opening Teaser": 0.04, "Grand Opening Weekend": 0.50,
                         "Saturday Run Club": 0.40, "Loyalty Launch": 0.35},
    # Story 3: chance a past attendee comes back to the next event of the same kind.
    "return_prob": {"run_club": 0.45, "other": 0.10},
    # How many contacts each campaign acquired (1,500 in total).
    "contacts_acquired": {"Pre-Opening Teaser": 450, "Grand Opening Weekend": 250,
                          "Saturday Run Club": 500, "Loyalty Launch": 300},
    # Share of capacity that RSVPs, and share of RSVPs that show up, by event type. The fill rate
    # is an average: each event's own rate varies by FILL_JITTER, so events don't all tie.
    "fill_rate": {"popup": 0.70, "grand_opening": 0.95, "run_club": 0.90, "dj_night": 0.80},
    "show_up_rate": {"popup": 0.60, "grand_opening": 0.75, "run_club": 0.80, "dj_night": 0.85},
}

# Posting volume and engagement rates (not part of a story, just realism).
POSTS_PER_WEEK = {"instagram": 5, "tiktok": 4, "x": 3, "linkedin": 1}
# The teaser posts more heavily (paid), which keeps it clearly ahead on impressions (story 2).
POST_INTENSITY = {"Pre-Opening Teaser": 1.8, "Grand Opening Weekend": 5.0,
                  "Saturday Run Club": 1.0, "Loyalty Launch": 0.8}
FILL_JITTER = (0.85, 1.1)              # each event's fill rate is the type's rate times a draw from this
BASE_IMPRESSIONS = 1200
PAID_REACH_BOOST = 2.5                 # paid posts reach more people
CTR = {"instagram": 0.012, "tiktok": 0.006, "x": 0.009, "linkedin": 0.015}
LIKE_RATE = {"instagram": 0.050, "tiktok": 0.040, "x": 0.010, "linkedin": 0.020}
SHARE_RATE = {"instagram": 0.004, "tiktok": 0.008, "x": 0.003, "linkedin": 0.002}
COMMENT_RATE = {"instagram": 0.003, "tiktok": 0.004, "x": 0.001, "linkedin": 0.002}
MISSING_CLICKS_RATE = {"x": 0.08, "linkedin": 0.08}   # some posts have no click data: NULL
EVENT_HOUR = {"popup": 10, "grand_opening": 12, "run_club": 8, "dj_night": 20}

POST_TEMPLATES = {
    "Pre-Opening Teaser": [
        "Something is brewing. {shop} opens July 10.",
        "Coffee by day, records by night. {shop} is almost here.",
        "Catch our pop-up this weekend and taste the house blend before we open.",
        "Countdown is on. Follow along for opening day perks.",
    ],
    "Grand Opening Weekend": [
        "We're open! Come say hi this weekend at {shop}.",
        "Grand opening party Saturday: free drip coffee until noon, DJ all afternoon.",
        "Thank you for an unreal first day. See you tomorrow.",
        "Last day of opening weekend specials. Don't miss it.",
    ],
    "Saturday Run Club": [
        "Saturday Run Club meets at {shop} at 8am. Easy 5K loop, coffee after. Led by {host}.",
        "All paces welcome. RSVP for this Saturday's run with {host}.",
        "Recap from last Saturday's run. Who's joining us this week?",
        "Run 5K, earn your cold brew. See you Saturday at {shop}.",
    ],
    "Loyalty Launch": [
        "Join the {shop} loyalty club: every 8th drink is on us.",
        "Members get early RSVP to Friday Night Sessions, our DJ night with {host}.",
        "Already a regular? Make it official. Loyalty sign-up takes 30 seconds.",
        "Loyalty members, your double-points week starts now.",
    ],
}


# --- Helpers ---

def random_date(start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, (end - start).days))


def at_time(day: date, hour_lo: int, hour_hi: int) -> str:
    """A timestamp on `day` between hour_lo:00 and hour_hi:59, as 'YYYY-MM-DD HH:MM:SS'."""
    return datetime.combine(day, time(rng.randint(hour_lo, hour_hi), rng.randint(0, 59))).isoformat(sep=" ")


def jitter(lo: float = 0.8, hi: float = 1.2) -> float:
    return rng.uniform(lo, hi)


# --- 4. Generators, in foreign-key order ---

def make_campaigns() -> list[dict]:
    """Hand-written: these are the backbone of the stories."""
    # Spend covers each campaign's event costs plus promotion. The teaser must stay the biggest
    # spender by MIN_MARGIN, so raise its spend if you make Saturday Run Club pricier.
    rows = [
        (1, "Pre-Opening Teaser", "paid_social", 1, "2026-06-01", "2026-07-09", 9000, 8600, "awareness"),
        (2, "Grand Opening Weekend", "organic_social", 0, "2026-07-10", "2026-07-12", 2000, 1900, "foot_traffic"),
        (3, "Saturday Run Club", "events", 0, "2026-07-18", "2026-12-05", 3500, 3200, "repeat_visits"),
        (4, "Loyalty Launch", "email", 0, "2026-09-15", "2026-11-30", 1200, 1100, "loyalty_signups"),
    ]
    keys = ["campaign_id", "name", "channel", "is_paid", "start_date", "end_date", "budget_usd", "spend_usd", "goal"]
    return [dict(zip(keys, row)) for row in rows]


def make_contacts(campaigns: list[dict]) -> tuple[list[dict], dict[int, int]]:
    """Each contact is acquired by one campaign and signs up during its window.

    Returns the rows and {contact_id: acquiring campaign_id}. The acquiring campaign is not a
    column: the agent can't see it directly, only through conversions.
    """
    rows, acquired_by = [], {}
    contact_id = 0
    for campaign in campaigns:
        start, end = date.fromisoformat(campaign["start_date"]), date.fromisoformat(campaign["end_date"])
        for _ in range(STORY["contacts_acquired"][campaign["name"]]):
            contact_id += 1
            first = fake.first_name()
            rows.append({
                "contact_id": contact_id,
                "first_name": first,
                "email": f"{re.sub(r'[^a-z]', '', first.lower())}{contact_id}@example.com",  # clearly fake
                "neighborhood": rng.choices(NEIGHBORHOODS, weights=list(NEIGHBORHOOD_WEIGHTS.values()))[0],
                "source": rng.choices(CONTACT_SOURCES, weights=CONTACT_SOURCE_WEIGHTS)[0],
                "signup_date": random_date(start, end).isoformat(),
            })
            acquired_by[contact_id] = campaign["campaign_id"]
    return rows, acquired_by


def make_events(campaign_id: dict[str, int]) -> list[dict]:
    """Pop-ups before opening, one grand opening party, a run club every Saturday, DJ nights every other Friday."""
    events = []

    def add(campaign, name, day, type_, host, cost, capacity):
        events.append({"event_id": len(events) + 1, "campaign_id": campaign_id[campaign], "name": name,
                       "event_date": day.isoformat(), "type": type_, "host_name": host,
                       "cost_usd": cost, "capacity": capacity})

    for i, day in enumerate([date(2026, 6, 6), date(2026, 6, 20), date(2026, 6, 27)], start=1):
        assert day.weekday() == 5, f"{day} is not a Saturday"
        add("Pre-Opening Teaser", f"Pre-Opening Pop-Up #{i}", day, "popup", None, 400, 80)

    add("Grand Opening Weekend", "Grand Opening Party", date(2026, 7, 11), "grand_opening", "DJ Crema", 1200, 150)

    # Cost per run: free coffee for runners plus a small stipend for the run leader.
    day = date(2026, 7, 18)
    while day <= date(2026, 12, 5):
        assert day.weekday() == 5, f"{day} is not a Saturday"
        add("Saturday Run Club", "Saturday Run Club", day, "run_club", rng.choice(RUN_LEADERS), 120, 50)
        day += timedelta(days=7)

    # Friday Night Sessions: six DJ nights, 8 to 11pm, promoted to loyalty members.
    # The dates are chosen so the insights eval cases' close calls still hold; re-run the evals if you move them.
    dj_fridays = [date(2026, 9, 18), date(2026, 10, 2), date(2026, 10, 9),
                  date(2026, 10, 30), date(2026, 11, 6), date(2026, 11, 13)]
    for day in dj_fridays:
        assert day.weekday() == 4, f"{day} is not a Friday"
        add("Loyalty Launch", "Friday Night Sessions", day, "dj_night", rng.choice(DJS), 120, 30)

    return events


def make_rsvps(events: list[dict], contacts: list[dict]) -> list[dict]:
    """Fill each event with returning attendees first, then newcomers who had signed up by then.

    Returning attendees are how the repeat-visit story happens: someone who ran with the
    Saturday Run Club is likely (STORY['return_prob']) to RSVP to the next one.
    """
    rsvps = []
    attended_before = {"run_club": set(), "other": set()}
    signup = {c["contact_id"]: date.fromisoformat(c["signup_date"]) for c in contacts}

    for event in sorted(events, key=lambda e: e["event_date"]):
        kind = "run_club" if event["type"] == "run_club" else "other"
        event_day = date.fromisoformat(event["event_date"])
        fill = STORY["fill_rate"][event["type"]] * rng.uniform(*FILL_JITTER)
        target = min(event["capacity"], round(event["capacity"] * fill))

        returning = [cid for cid in sorted(attended_before[kind]) if rng.random() < STORY["return_prob"][kind]]
        if len(returning) > target:
            returning = rng.sample(returning, target)
        taken = set(returning)
        pool = [cid for cid, day in signup.items() if day <= event_day and cid not in taken]
        newcomers = rng.sample(pool, min(target - len(returning), len(pool)))

        for contact_id in returning + newcomers:
            # RSVP up to two weeks ahead, never before signing up, never after the event starts.
            earliest = max(signup[contact_id], event_day - timedelta(days=14))
            latest = max(signup[contact_id], event_day - timedelta(days=1))
            rsvp_day = random_date(earliest, latest)
            # Same-day RSVPs land 6:00-6:59am, before the earliest event (the 8am run).
            rsvp_at = at_time(rsvp_day, 6, 6) if rsvp_day == event_day else at_time(rsvp_day, 8, 22)
            attended = rng.random() < STORY["show_up_rate"][event["type"]]
            if attended:
                attended_before[kind].add(contact_id)
            rsvps.append({
                "rsvp_id": len(rsvps) + 1,
                "event_id": event["event_id"],
                "contact_id": contact_id,
                "source_platform": rng.choices(list(STORY["rsvp_source_share"]),
                                               weights=list(STORY["rsvp_source_share"].values()))[0],
                "rsvp_at": rsvp_at,
                "attended": int(attended),
            })
    return rsvps


def make_social_posts(campaigns: list[dict], events: list[dict]) -> list[dict]:
    """Posts per platform per campaign. Generate impressions, derive engagement from them."""
    posts = []
    for campaign in campaigns:
        start, end = date.fromisoformat(campaign["start_date"]), date.fromisoformat(campaign["end_date"])
        weeks = ((end - start).days + 1) / 7
        hosts = [e["host_name"] for e in events if e["campaign_id"] == campaign["campaign_id"] and e["host_name"]]
        for platform, per_week in POSTS_PER_WEEK.items():
            n_posts = max(2, round(per_week * weeks * POST_INTENSITY[campaign["name"]]))
            for _ in range(n_posts):
                # Multiplier x noise. lognormvariate gives a long tail: a few posts take off.
                impressions = int(BASE_IMPRESSIONS * STORY["platform_reach"][platform]
                                  * (PAID_REACH_BOOST if campaign["is_paid"] else 1)
                                  * rng.lognormvariate(0, 0.5))
                clicks = int(impressions * CTR[platform] * jitter())
                if rng.random() < MISSING_CLICKS_RATE.get(platform, 0):
                    clicks = None
                template = rng.choice(POST_TEMPLATES[campaign["name"]])
                posts.append({
                    "post_id": len(posts) + 1,
                    "campaign_id": campaign["campaign_id"],
                    "platform": platform,
                    "posted_at": at_time(random_date(start, end), 7, 21),
                    "text": template.format(shop=SHOP_NAME, host=rng.choice(hosts) if hosts else "our team"),
                    "impressions": impressions,
                    "clicks": clicks,
                    "likes": int(impressions * LIKE_RATE[platform] * jitter(0.7, 1.3)),
                    "shares": int(impressions * SHARE_RATE[platform] * jitter(0.7, 1.3)),
                    "comments": int(impressions * COMMENT_RATE[platform] * jitter(0.7, 1.3)),
                })
    posts.sort(key=lambda p: p["posted_at"])
    for i, post in enumerate(posts, start=1):  # number posts in time order
        post["post_id"] = i
    return posts


def make_conversions(contacts, acquired_by, campaigns, events, rsvps) -> list[dict]:
    """Three kinds of conversion, each tied to the campaign that earned it."""
    conversions = []
    campaign_id = {c["name"]: c["campaign_id"] for c in campaigns}
    campaign_name = {c["campaign_id"]: c["name"] for c in campaigns}
    loyalty = next(c for c in campaigns if c["name"] == "Loyalty Launch")
    loyalty_start, loyalty_end = date.fromisoformat(loyalty["start_date"]), date.fromisoformat(loyalty["end_date"])

    def add(contact_id, campaign, when, type_, revenue):
        conversions.append({"conversion_id": 0, "contact_id": contact_id, "campaign_id": campaign,
                            "converted_at": when, "type": type_, "revenue_usd": round(revenue, 2)})

    # First orders: chance set by the acquiring campaign. Nobody orders before the shop opens.
    first_ordered = set()
    for contact in contacts:
        cid, acquirer = contact["contact_id"], acquired_by[contact["contact_id"]]
        if rng.random() < STORY["first_order_rate"][campaign_name[acquirer]]:
            earliest = max(date.fromisoformat(contact["signup_date"]), OPENING_DAY)
            day = min(earliest + timedelta(days=rng.randint(0, 14)), END_DATE)
            add(cid, acquirer, at_time(day, 7, 19), "first_order", rng.uniform(4.5, 16))
            first_ordered.add(cid)

    # Loyalty sign-ups: credited to Loyalty Launch, only during its window. No revenue.
    for contact in contacts:
        cid, signup = contact["contact_id"], date.fromisoformat(contact["signup_date"])
        if acquired_by[cid] == campaign_id["Loyalty Launch"]:
            if rng.random() < 0.55:
                day = min(signup + timedelta(days=rng.randint(0, 3)), loyalty_end)
                add(cid, campaign_id["Loyalty Launch"], at_time(day, 7, 21), "loyalty_signup", 0)
        elif cid in first_ordered and signup <= loyalty_end and rng.random() < 0.12:
            day = random_date(max(signup, loyalty_start), loyalty_end)
            add(cid, campaign_id["Loyalty Launch"], at_time(day, 7, 21), "loyalty_signup", 0)

    # Repeat visits: every attended event after a contact's first one, credited to that event's campaign.
    # Only events at the shop count, so not pre-opening pop-ups (though a pop-up can be the first event).
    event_by_id = {e["event_id"]: e for e in events}
    attended_by_contact: dict[int, list[dict]] = {}
    for rsvp in rsvps:
        if rsvp["attended"]:
            attended_by_contact.setdefault(rsvp["contact_id"], []).append(event_by_id[rsvp["event_id"]])
    for cid, attended in sorted(attended_by_contact.items()):
        attended.sort(key=lambda e: e["event_date"])
        for event in attended[1:]:
            if date.fromisoformat(event["event_date"]) < OPENING_DAY:
                continue
            hour = EVENT_HOUR[event["type"]]
            when = at_time(date.fromisoformat(event["event_date"]), hour, hour + 2)
            add(cid, event["campaign_id"], when, "repeat_visit", rng.uniform(6, 28))

    conversions.sort(key=lambda c: c["converted_at"])
    for i, conversion in enumerate(conversions, start=1):
        conversion["conversion_id"] = i
    return conversions


# --- 5. Insert ---

def insert(conn: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    # Table and column names come from this file; values always go through ? placeholders.
    columns = list(rows[0])
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"
    conn.executemany(sql, [tuple(row[c] for c in columns) for row in rows])


# --- 6. Verify ---

# (story, SQL returning (label, value) rows best-first, expected winner, "highest" or "lowest",
#  and optionally a minimum margin for this story instead of MIN_MARGIN)
STORY_CHECKS = [
    ("TikTok gets the most views",
     "SELECT platform, SUM(impressions) FROM social_posts GROUP BY platform ORDER BY 2 DESC",
     "tiktok", "highest"),
    ("Instagram drives the most RSVPs",
     "SELECT source_platform, COUNT(*) FROM rsvps GROUP BY source_platform ORDER BY 2 DESC",
     "instagram", "highest"),
    ("The paid teaser spends the most",
     "SELECT name, spend_usd FROM campaigns ORDER BY 2 DESC",
     "Pre-Opening Teaser", "highest"),
    ("The paid teaser has the fewest conversions",
     """SELECT c.name, COUNT(v.conversion_id) FROM campaigns c
        LEFT JOIN conversions v ON v.campaign_id = c.campaign_id
        GROUP BY c.campaign_id ORDER BY 2 ASC""",
     "Pre-Opening Teaser", "lowest"),
    ("The paid teaser has the highest cost per conversion",
     """SELECT c.name, c.spend_usd / COUNT(v.conversion_id) FROM campaigns c
        JOIN conversions v ON v.campaign_id = c.campaign_id
        GROUP BY c.campaign_id ORDER BY 2 DESC""",
     "Pre-Opening Teaser", "highest"),
    # Paid reach is big but not 1.5x everything else, so this one has its own, smaller margin.
    ("The paid teaser gets the most impressions of any campaign",
     """SELECT c.name, SUM(p.impressions) FROM social_posts p JOIN campaigns c ON c.campaign_id = p.campaign_id
        GROUP BY c.name ORDER BY 2 DESC""",
     "Pre-Opening Teaser", "highest", 1.15),
    ("Saturday Run Club brings the most repeat visits",
     """SELECT c.name, COUNT(*) FROM conversions v JOIN campaigns c ON c.campaign_id = v.campaign_id
        WHERE v.type = 'repeat_visit' GROUP BY c.name ORDER BY 2 DESC""",
     "Saturday Run Club", "highest"),
]
MIN_MARGIN = 1.5   # the winner must beat second place by this factor, so noise can't flip a story

SANITY_CHECKS = [
    ("No event has more attendees than capacity",
     """SELECT COUNT(*) FROM events e WHERE capacity <
        (SELECT COUNT(*) FROM rsvps r WHERE r.event_id = e.event_id AND r.attended = 1)"""),
    ("No RSVP is after its event",
     "SELECT COUNT(*) FROM rsvps r JOIN events e USING (event_id) WHERE date(r.rsvp_at) > e.event_date"),
    ("No RSVP is before the contact signed up",
     "SELECT COUNT(*) FROM rsvps r JOIN contacts c USING (contact_id) WHERE date(r.rsvp_at) < c.signup_date"),
    ("No order or repeat visit before opening day",
     f"SELECT COUNT(*) FROM conversions WHERE type != 'loyalty_signup' AND date(converted_at) < '{OPENING_DAY}'"),
    ("Nothing after the last day of data",
     f"SELECT COUNT(*) FROM conversions WHERE date(converted_at) > '{END_DATE}'"),
]


def verify(conn: sqlite3.Connection) -> None:
    failures = [f"foreign key violation: {row}" for row in conn.execute("PRAGMA foreign_key_check")]

    for name, sql in SANITY_CHECKS:
        bad = conn.execute(sql).fetchone()[0]
        if bad:
            failures.append(f"{name}: {bad} rows break it")

    print("\nStories:")
    for name, sql, expected, direction, *margin_override in STORY_CHECKS:
        min_margin = margin_override[0] if margin_override else MIN_MARGIN
        rows = conn.execute(sql).fetchall()
        (winner, top), (_, second) = rows[0], rows[1]
        margin = top / second if direction == "highest" else (second / top if top else float("inf"))
        ok = winner == expected and margin >= min_margin
        print(f"  [{'ok' if ok else 'FAIL'}] {name}: {winner} = {top:,.2f} ({margin:.2f}x second place)")
        if not ok:
            failures.append(f"Story broken ({name}): expected {expected} by {min_margin}x, got {winner} by {margin:.2f}x")

    if failures:
        raise SystemExit("\nBuild failed:\n  " + "\n  ".join(failures))


# --- Main ---

def main() -> None:
    campaigns = make_campaigns()
    campaign_id = {c["name"]: c["campaign_id"] for c in campaigns}
    contacts, acquired_by = make_contacts(campaigns)
    events = make_events(campaign_id)
    rsvps = make_rsvps(events, contacts)
    social_posts = make_social_posts(campaigns, events)
    conversions = make_conversions(contacts, acquired_by, campaigns, events, rsvps)

    DATA.mkdir(exist_ok=True)
    DB_PATH.unlink(missing_ok=True)                 # start fresh every time
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")        # SQLite ignores REFERENCES without this
    conn.executescript(SCHEMA)
    tables = {"campaigns": campaigns, "contacts": contacts, "events": events,
              "rsvps": rsvps, "social_posts": social_posts, "conversions": conversions}
    for table, rows in tables.items():
        insert(conn, table, rows)
    conn.commit()

    print(f"Built {DB_PATH.relative_to(DATA.parent)}:")
    for table, rows in tables.items():
        print(f"  {table:<13} {len(rows):>5} rows")

    try:
        verify(conn)
    finally:
        conn.close()
    print("\nAll stories hold.")


if __name__ == "__main__":
    main()
