"""Generate the mock customer research corpus for MarketMind Coffee.

Writes, deterministically (fixed seed):
  data/research/corpus.jsonl        one document per line: interviews, survey open-ends, reviews
  data/research/corpus_labels.json  the planted themes and "needles" per document (ground truth;
                                    never indexed, used only to build and check the gold set)

Run:  uv run scripts/generate_research_corpus.py

Event and campaign ids come from data/events.json, which mirrors the marketing database
(EVT-005 is events.event_id 5 in data/marketing.db). The storyline:
  - Saturday Run Club (CMP-03, EVT-005..025): the main event, a 5K from the shop every Saturday at 8am.
  - Friday Night Sessions (CMP-04, EVT-026..031): the second event, a DJ night from 8 to 11pm.
  - Before those: three pre-opening pop-ups (CMP-01) and the Grand Opening Party on Sat Jul 11 (CMP-02).

How the corpus is built
- Recurring THEMES are planted on purpose in many documents with varied wording, so the agent has
  real patterns to find. The headline ones: the run club pace is too fast for beginners (the main
  pain point), great espresso, the long line at the opening, and wanting more run times. The DJ
  nights have their own: too loud to talk, praise for the DJs, the sound system.
- NEEDLES are specific facts planted in only 2 to 4 documents each (oat milk ran out at the opening
  party, the Halloween costume run, nowhere to leave bags during the run, ...). Retrieval gold
  questions mostly target needles, so "did the right documents come back?" has a precise answer.
- Noise: typos, off-topic reviews and filler sentences, so the data isn't too clean.
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVENTS = json.loads((ROOT / "data" / "events.json").read_text())
OUT_DIR = ROOT / "data" / "research"
SEED = 7
rng = random.Random(SEED)

LAST_DAY = "2026-12-06"  # research runs to the same last day as the marketing database
# Only events that have already happened get feedback (EVT-032 and EVT-033 are scheduled).
EVENTS_BY_ID = {e["event_id"]: e for e in EVENTS["events"] if e["event_date"] <= LAST_DAY}
POPUP_IDS = [i for i, e in EVENTS_BY_ID.items() if e["type"] == "popup"]
OPENING_IDS = [i for i, e in EVENTS_BY_ID.items() if e["type"] == "grand_opening"]
RUN_IDS = [i for i, e in EVENTS_BY_ID.items() if e["type"] == "run_club"]
DJ_IDS = [i for i, e in EVENTS_BY_ID.items() if e["type"] == "dj_night"]
HALLOWEEN_RUN = next(i for i, e in EVENTS_BY_ID.items() if "halloween run" in e["aliases"])
RAINY_POPUP = next(i for i, e in EVENTS_BY_ID.items() if "rainy pop-up" in e["aliases"])

RUN_LEADERS = sorted({e["host_name"] for e in EVENTS_BY_ID.values() if e["type"] == "run_club"})
DJS = sorted({e["host_name"] for e in EVENTS_BY_ID.values() if e["type"] in ("dj_night", "grand_opening")})


def context_of(event_id):
    if event_id is None:
        return "general"
    return {"popup": "popup", "grand_opening": "opening", "run_club": "run", "dj_night": "dj"}[EVENTS_BY_ID[event_id]["type"]]


# ---------------------------------------------------------------------------------------------
# Themes: recurring patterns. "ctx" = contexts where the theme can appear. "tone" feeds ratings.
# {leader} is replaced with a run leader and {dj} with a DJ: the event's host, or a random one.
# ---------------------------------------------------------------------------------------------
ALL = {"popup", "opening", "run", "dj", "general"}
THEMES = {
    "pace_too_fast": {
        "ctx": {"run", "general"}, "tone": -1,
        "lines": [
            "The group took off way too fast and I was on my own by the first mile.",
            "As a beginner I couldn't keep up, there's no slower pace group.",
            "Everyone says all paces welcome but the pack runs at like an 8 minute mile.",
            "I got dropped halfway and had to find my own way back to the shop.",
            "Would love a slower group, the pace was too much for a new runner.",
            "Nobody waited for the back of the pack, which made it hard to come back.",
            "The run was fun but way too fast for me, I walked most of the second half.",
            "Please add pace groups, the fast runners set the tempo for everyone.",
            "I felt like I was holding people up, the pace was more race than social run.",
            "It's billed as easy but the front of the group treats it like a tempo run.",
        ],
    },
    "great_espresso": {
        "ctx": ALL, "tone": 1,
        "lines": [
            "The espresso is genuinely excellent, rich and not bitter at all.",
            "Best cortado I've had in the neighborhood, perfectly pulled.",
            "Their flat white is smooth and the beans taste really fresh.",
            "Coffee itself is top notch, you can tell they care about the roast.",
            "The shots are balanced, chocolatey, a little fruity. Really well made.",
            "I came for the run and stayed for the coffee, it's that good.",
            "My oat latte was perfect, nice microfoam and strong coffee flavor.",
            "The single-origin espresso they had that week was outstanding.",
            "Seriously good coffee, I've switched my morning stop to here.",
        ],
    },
    "long_line_opening": {
        "ctx": {"opening"}, "tone": -1,
        "lines": [
            "The line at the opening went around the block, we waited almost 45 minutes.",
            "We queued forever to get in, the wait was brutal.",
            "Waited close to an hour just to order a drink on opening day.",
            "The line was out the door and barely moving.",
            "It took ages to get served, they clearly didn't expect that many people.",
            "Long wait outside, would have been nice if someone came by with water or samples.",
            "We almost gave up because the queue was so slow.",
            "Getting a coffee took about forty minutes from joining the line.",
        ],
    },
    "more_run_times": {
        "ctx": {"run", "dj", "general"}, "tone": 0,
        "lines": [
            "8am on a Saturday is tough for me, a weekday evening run would be perfect.",
            "Could you add a second run during the week? Saturdays don't always work.",
            "I'd come every week if there was a later start, like 10am.",
            "A Sunday long run option would be amazing for people training for a half.",
            "Please add an after-work run, I can't do weekend mornings.",
            "Wish the run club met more than once a week.",
            "A Wednesday evening run would fit my schedule much better than Saturday.",
            "More run times please, the one Saturday slot is hard with work and kids.",
        ],
    },
    "run_leader_praise": {
        "ctx": {"run"}, "tone": 1,
        "lines": [
            "{leader} was such a great run leader, upbeat and really welcoming.",
            "Huge thanks to {leader} for checking in on everyone at the turnaround.",
            "{leader} made the warm-up fun and learned everybody's name.",
            "Came because a friend raved about {leader}, and they were right.",
            "{leader} kept it social and easy, exactly what I needed on a Saturday.",
        ],
    },
    "post_run_coffee_wait": {
        "ctx": {"run"}, "tone": -1,
        "lines": [
            "After the run fifty of us hit the counter at once and the coffee took twenty minutes.",
            "The post-run coffee line is long, they need more hands on bar at 9am Saturdays.",
            "Waited ages for my latte after the run, everyone orders at the same time.",
            "The cafe gets slammed right when the runners get back.",
            "Took forever to get a drink after the 5K, the baristas were swamped.",
        ],
    },
    "friendly_staff": {
        "ctx": ALL, "tone": 1,
        "lines": [
            "The baristas are super friendly and remember your order.",
            "Staff were warm and welcoming even when it was slammed.",
            "Everyone working there was kind and chatty in the best way.",
            "Shoutout to the barista with the headphones around her neck, she was lovely.",
            "The team made us feel like regulars on our first visit.",
            "Service was quick and really friendly.",
        ],
    },
    "seating_laptop": {
        "ctx": {"general"}, "tone": -1,
        "lines": [
            "Not many seats, and almost no outlets, so it's tough to work from here.",
            "As a remote worker I need plugs and a table, and both are scarce.",
            "The DJ booth takes up the corner where the best tables would be.",
            "I couldn't find anywhere to set up my laptop for more than an hour.",
            "There are only like four power outlets in the whole place.",
            "Would come daily to work if there was more seating.",
        ],
    },
    "price_high": {
        "ctx": ALL, "tone": -1,
        "lines": [
            "A bit pricey, six fifty for a latte adds up.",
            "Prices are on the high side for the neighborhood.",
            "Good but expensive, I can't make it a daily habit.",
            "Drinks cost more than I expected.",
            "$7 for an iced oat latte is steep.",
        ],
    },
    "music_too_loud": {
        "ctx": {"opening", "dj", "general"}, "tone": -1,
        "lines": [
            "The music was so loud we couldn't hear each other talk.",
            "Honestly the volume was a bit much, I had to shout my order at the barista.",
            "Love the vibe but it's way too loud to have a conversation once the music starts.",
            "We left early because we literally could not hear ourselves think.",
            "Turn it down a notch, the bass was rattling my cup.",
            "Great tunes, but my date and I were yelling across a tiny table.",
            "It was hard to chat with friends over the speakers.",
            "Couldn't really talk, it felt more like a club than a cafe.",
        ],
    },
    "dj_praise": {
        "ctx": {"opening", "dj"}, "tone": 1,
        "lines": [
            "{dj} absolutely killed it, the set was deep and groovy.",
            "Huge props to {dj}, the track selection was perfect.",
            "{dj} read the room so well, everyone was dancing by the end.",
            "Came specifically to see {dj} and was not disappointed.",
            "The DJ, {dj}, kept the energy warm without going too hard.",
            "{dj}'s set was the highlight of my week.",
        ],
    },
    "sound_quality": {
        "ctx": {"opening", "dj", "general"}, "tone": 1,
        "lines": [
            "The sound system is incredible, warm and clear even at low volume.",
            "Hearing records on those speakers was a treat, so much detail.",
            "Audio setup is clearly high end, the low end is clean not muddy.",
            "Vinyl sounds amazing in there, really warm.",
            "Whoever tuned the room did a great job, it sounds beautiful.",
        ],
    },
    "pastries_sold_out": {
        "ctx": ALL, "tone": -1,
        "lines": [
            "The pastries were all gone by the time we got there.",
            "Food sold out super early, nothing left but one sad muffin.",
            "Wish they had more baked goods, the case was empty by 2pm.",
            "They ran out of croissants really fast.",
            "Pastry selection was empty when I arrived.",
        ],
    },
    "wifi_slow": {
        "ctx": {"general"}, "tone": -1,
        "lines": [
            "The wifi kept dropping during my video calls.",
            "Internet is painfully slow, couldn't upload a file.",
            "WiFi password works but the connection is unusable at lunchtime.",
            "Spotty wifi, which is a dealbreaker for working there.",
        ],
    },
    "cozy_vibe": {
        "ctx": ALL, "tone": 1,
        "lines": [
            "The space feels cozy and the record wall is gorgeous.",
            "Such a good vibe, plants, warm lights, records everywhere.",
            "It feels like hanging out in a friend's living room with a great stereo.",
            "Love the decor, the vinyl crates by the window are a nice touch.",
            "Chill atmosphere during the day, perfect for reading.",
        ],
    },
    "run_community": {
        "ctx": {"run", "general"}, "tone": 1,
        "lines": [
            "I moved here in the spring and the run club is how I made friends in the city.",
            "Love that we all hang out over coffee after the run, it feels like a community.",
            "The Saturday run has become the best part of my week.",
            "Met so many neighbors through the run, people stick around for an hour after.",
            "It's a really social group, more chatting than racing for most of us.",
        ],
    },
}
HEAVY_THEMES = {"pace_too_fast": 3, "long_line_opening": 3, "great_espresso": 3, "music_too_loud": 2}

# ---------------------------------------------------------------------------------------------
# Needles: specific facts planted in a few documents. "where" lists placement slots as
# (doc_type, allowed event_ids or None for no constraint). Each slot gets one distinct line.
# ---------------------------------------------------------------------------------------------
NEEDLES = {
    "oat_milk_ran_out": {
        "lines": [
            "They ran out of oat milk halfway through the opening party so I had to get my latte with whole milk.",
            "No oat milk left by mid-afternoon, which is rough when you're lactose intolerant.",
            "By 3pm the plant-based milk was gone and they could only offer dairy.",
        ],
        "where": [("survey", OPENING_IDS), ("survey", OPENING_IDS), ("review", OPENING_IDS)],
    },
    "card_reader_down": {
        "lines": [
            "The card machine went down at the opening party and it was cash only for like twenty minutes.",
            "Their payment terminal crashed so nobody could tap to pay for a while.",
            "POS system died during the opening day rush, people were running to the ATM.",
        ],
        "where": [("survey", OPENING_IDS), ("survey", OPENING_IDS), ("review", OPENING_IDS)],
    },
    "halloween_costume_run": {
        "lines": [
            "Lucia Torres led the Halloween run dressed as a pumpkin, and half the group came in costume.",
            "Running a 5K in a full skeleton onesie on Halloween morning was ridiculous and great.",
            "The costume run was the most fun I've had at the club, someone did the whole loop as a banana.",
        ],
        "where": [("survey", [HALLOWEEN_RUN]), ("survey", [HALLOWEEN_RUN]), ("survey", [HALLOWEEN_RUN])],
    },
    "one_restroom": {
        "lines": [
            "There's only one bathroom, and the line for it after the run is ridiculous.",
            "A single restroom for fifty sweaty runners is not enough.",
            "Waited fifteen minutes for the toilet on Friday night.",
            "They need a second loo, one restroom can't handle a crowd.",
        ],
        "where": [("survey", RUN_IDS), ("survey", DJ_IDS), ("review", None), ("interview", None)],
    },
    "finish_line_tonic": {
        "lines": [
            "The Finish Line Tonic, cold brew with tonic and orange zest, is my new favorite drink.",
            "That espresso tonic with the orange peel is so refreshing after a run, I order it every time.",
            "Their signature cold brew and tonic thing with citrus is incredible.",
        ],
        "where": [("review", None), ("survey", RUN_IDS), ("interview", None)],
    },
    "neighbor_noise": {
        "lines": [
            "I live upstairs on the block and the bass from the Friday DJ nights goes until 11, which keeps my kid awake.",
            "As a neighbor, the late noise and the crowd smoking outside after the Friday party is a problem.",
            "People spilling onto the sidewalk after the DJ set are loud late at night, we hear it through our windows.",
        ],
        "where": [("interview", None), ("review", None), ("interview", None)],
    },
    "kids_family_run": {
        "lines": [
            "Would you ever do a stroller-friendly run? I'd join if I could bring my toddler.",
            "A kids' fun run on a Saturday morning would be amazing for parents in the area.",
            "Something parents can bring little ones to, like a one-mile family jog, would be a hit.",
        ],
        "where": [("interview", None), ("survey", RUN_IDS), ("review", None)],
    },
    "student_discount": {
        "lines": [
            "Please add a student discount, a lot of us from the college would come more.",
            "Any deal for students? I'm on a tight budget but love studying here.",
            "Ten percent off with a student ID would make me a regular.",
        ],
        "where": [("interview", None), ("interview", None), ("review", None)],
    },
    "pour_over_slow": {
        "lines": [
            "Pour-overs take forever during the morning rush, I missed my train waiting.",
            "The hand-brewed filter coffee is lovely but the wait is ten minutes at 8am.",
            "Ordering a V60 before work was a mistake, too slow when it's busy.",
        ],
        "where": [("review", None), ("review", None), ("interview", None)],
    },
    "wheelchair_step": {
        "lines": [
            "There's a step at the front entrance and no ramp, so my friend in a wheelchair couldn't get in easily.",
            "Accessibility could be better, the doorway has a lip that's tricky with a stroller or wheels.",
            "Please add a ramp, I use a mobility scooter and had to be helped inside.",
        ],
        "where": [("review", None), ("survey", OPENING_IDS), ("interview", None)],
    },
    "cardamom_bun": {
        "lines": [
            "The cardamom bun is unreal, sticky and fragrant, get one before they're gone.",
            "That Scandinavian-style spiced knot pastry is the best thing on the counter.",
            "I dream about their cardamom buns.",
        ],
        "where": [("review", None), ("review", None), ("survey", RUN_IDS)],
    },
    "too_dark_menu": {
        "lines": [
            "It's so dim on Friday nights that I couldn't read the menu board.",
            "Lighting is really low during the DJ sets, had to use my phone flashlight to see the drinks list.",
            "Too dark at night to see what you're ordering.",
        ],
        "where": [("survey", DJ_IDS), ("survey", DJ_IDS), ("review", None)],
    },
    "earplugs_quiet_room": {
        "lines": [
            "Maybe hand out earplugs at the door on DJ nights like some venues do.",
            "A quieter back room or patio where you can step away from the speakers would help.",
            "Offering free foam earplugs would be a thoughtful touch.",
        ],
        "where": [("survey", DJ_IDS), ("survey", OPENING_IDS), ("interview", None)],
    },
    "loyalty_points_missing": {
        "lines": [
            "I signed up for the rewards program but my points never showed up in the app.",
            "The loyalty app says zero stamps even though I've bought like six coffees.",
            "Joined the loyalty thing at the register and my account still has no points.",
        ],
        "where": [("survey", DJ_IDS), ("review", None), ("interview", None)],
    },
    "bag_check": {
        "lines": [
            "There's nowhere to leave your bag or keys during the run, I had to run with my jacket tied around me.",
            "Could the cafe hold our stuff while we run? I carried my backpack the whole 5K.",
            "A few cubbies or a bag drop by the counter would make Saturday mornings so much easier.",
        ],
        "where": [("survey", RUN_IDS), ("survey", RUN_IDS), ("interview", None)],
    },
    "no_water_station": {
        "lines": [
            "There was no water at the finish, just the coffee line, which is rough on a hot morning.",
            "Please put out a water jug for runners when we get back, I was so thirsty.",
            "A cooler of cups and water after the run would go a long way when it's warm out.",
        ],
        "where": [("survey", RUN_IDS), ("survey", RUN_IDS), ("review", None)],
    },
    "popup_rain_tent": {
        "lines": [
            "It poured at the second pop-up and the tent started leaking right over the coffee station.",
            "Rain soaked the pop-up, the canopy dripped on everyone in line.",
            "The weather ruined the stall a bit, the tent couldn't keep the rain out.",
        ],
        "where": [("survey", [RAINY_POPUP]), ("survey", [RAINY_POPUP]), ("survey", [RAINY_POPUP])],
    },
    "bike_rack": {
        "lines": [
            "There's nowhere to lock up a bike out front, please add a rack.",
            "I cycle over and had to chain my bike to a tree.",
            "A couple of bike racks outside would make it easier to stop by on my ride.",
        ],
        "where": [("review", None), ("interview", None), ("interview", None)],
    },
    "decaf_at_night": {
        "lines": [
            "At night I want something without caffeine, but there's only one decaf option.",
            "More caffeine-free drinks for the Friday night events please, I can't have espresso at 10pm.",
            "Decaf choices are limited, which matters when the party is at night.",
        ],
        "where": [("survey", DJ_IDS), ("survey", DJ_IDS), ("review", None)],
    },
    "matcha_too_sweet": {
        "lines": [
            "The matcha latte was way too sweet, tasted like syrup.",
            "Green tea latte had so much sugar I couldn't finish it.",
            "Their matcha drink is overly sugary, please make an unsweetened version.",
        ],
        "where": [("review", None), ("review", None), ("survey", OPENING_IDS)],
    },
    "running_store_collab": {
        "lines": [
            "You should team up with a running shop for a shoe demo day before the Saturday run.",
            "A collab with a local running store, like a gait analysis pop-up in the cafe, would be great.",
            "Partner with a neighborhood running shop so we can try new shoes on the 5K.",
        ],
        "where": [("interview", None), ("interview", None), ("survey", RUN_IDS)],
    },
}

POSITIVE_NEEDLES = {"halloween_costume_run", "finish_line_tonic", "cardamom_bun"}

FILLER = [
    "Overall a nice spot.",
    "Will be back.",
    "Came with two friends.",
    "Went on a weeknight.",
    "First time here.",
    "Glad this opened in the neighborhood.",
    "Nothing else to add really.",
    "It was fine.",
    "Pretty much what I expected.",
    "Took a few photos of the record wall for my story.",
]

# Same neighborhoods as the marketing database's contacts, roughly the same weights.
NEIGHBORHOODS = (["Williamsburg"] * 3 + ["East Village"] * 3 + ["Bushwick", "Greenpoint", "Lower East Side", "Park Slope",
                 "Upper West Side"] * 2 + ["Harlem", "Chelsea", "Greenwich Village", "Bedford-Stuyvesant", "Crown Heights",
                 "Fort Greene", "Prospect Heights", "Morningside Heights", "Upper East Side"])


def typo(text, p=0.0):
    """Swap two letters in a random word, with probability p."""
    if rng.random() >= p:
        return text
    words = text.split()
    i = rng.randrange(len(words))
    w = words[i]
    if len(w) > 4 and w.isalpha():
        j = rng.randrange(1, len(w) - 2)
        words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]
    return " ".join(words)


_used_in_doc = set()  # lines already used in the document being built, so a doc never repeats itself


def new_doc():
    _used_in_doc.clear()


def theme_line(theme, hosts):
    """hosts: {'leader': run leader, 'dj': DJ} for this document."""
    lines = [x for x in THEMES[theme]["lines"] if x not in _used_in_doc] or THEMES[theme]["lines"]
    line = rng.choice(lines)
    _used_in_doc.add(line)
    return line.replace("{leader}", hosts["leader"]).replace("{dj}", hosts["dj"])


def hosts_for(event_id):
    """The event's own host where it has one, a random run leader or DJ otherwise."""
    hosts = {"leader": rng.choice(RUN_LEADERS), "dj": rng.choice(DJS)}
    ev = EVENTS_BY_ID.get(event_id)
    if ev and ev["host_role"] == "run leader":
        hosts["leader"] = ev["host_name"]
    elif ev and ev["host_role"] == "DJ":
        hosts["dj"] = ev["host_name"]
    return hosts


def pick_themes(ctx, k):
    pool = [t for t, v in THEMES.items() if ctx in v["ctx"]]
    # The headline themes are heavy on purpose: they are the stories of the run club and the opening.
    weights = [HEAVY_THEMES.get(t, 1) for t in pool]
    chosen = []
    while len(chosen) < min(k, len(pool)):
        t = rng.choices(pool, weights)[0]
        if t not in chosen:
            chosen.append(t)
    return chosen


def rating_for(themes):
    tone = sum(THEMES[t]["tone"] for t in themes)
    return max(1, min(5, 4 + tone + rng.choice([-1, 0, 0, 1])))


# ---------------------------------------------------------------------------------------------
# Surveys: post-event open-ends, one per attendee response.
# ---------------------------------------------------------------------------------------------
SURVEY_COUNTS = {"popup": 6, "opening": 36, "run": 4, "dj": 5}
ENJOY_Q = "What did you enjoy most?"
IMPROVE_Q = "What should we improve?"
OTHER_Q = "Anything else you'd like to tell us?"


def make_surveys():
    docs = []
    n = 0
    for event_id, ev in EVENTS_BY_ID.items():
        ctx = context_of(event_id)
        for _ in range(SURVEY_COUNTS[ctx]):
            n += 1
            new_doc()
            themes = pick_themes(ctx, rng.choice([1, 2, 2, 3]))
            pos = [t for t in themes if THEMES[t]["tone"] >= 0] or ["cozy_vibe"]
            neg = [t for t in themes if THEMES[t]["tone"] < 0]
            hosts = hosts_for(event_id)
            enjoy = " ".join(theme_line(t, hosts) for t in pos)
            improve = " ".join(theme_line(t, hosts) for t in neg) or rng.choice(
                ["Nothing really.", "Keep doing what you're doing.", "Maybe more seating?", "n/a"])
            parts = [[ENJOY_Q, enjoy], [IMPROVE_Q, improve]]
            if rng.random() < 0.3:
                parts.append([OTHER_Q, rng.choice(FILLER)])
            d = ev["event_date"]
            submitted = min(date.fromisoformat(d) + timedelta(days=rng.choice([0, 1, 1, 2, 3])),
                            date.fromisoformat(LAST_DAY)).isoformat()
            rating = rating_for(themes)
            docs.append({
                "doc_id": f"SRV-{n:04d}",
                "doc_type": "survey",
                "date": submitted,
                "city": "New York",
                "neighborhood": rng.choice(NEIGHBORHOODS),
                "event_id": event_id,
                "campaign_id": ev["campaign_id"],
                "title": f"Post-event survey: {ev['name']}, {ev['event_date']}",
                "rating": rating,
                "_parts": parts,
                "_themes": list(themes),
            })
    return docs


def render_survey(doc):
    lines = [f"Q: {q}\nA: {a}" for q, a in doc["_parts"]]
    lines.append(f"Overall rating: {doc['rating']}/5")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------
# Reviews: public-review style (Yelp-like), for MarketMind Coffee. Typos and off-topic noise.
# ---------------------------------------------------------------------------------------------
REVIEW_TITLES_POS = ["Great coffee, great people", "New favorite spot", "Saturday ritual", "Run, then cortado",
                     "Worth the trip", "Love this place"]
REVIEW_TITLES_NEG = ["Good idea, rough execution", "Not for beginners", "Not sure about this one",
                     "Mixed feelings", "Needs work", "Overhyped?"]
REVIEW_TITLES_MID = ["Decent", "Solid but not perfect", "It's fine", "Pretty good", "Has potential"]
OFF_TOPIC = [
    "Got a parking ticket on the street outside. Not the cafe's fault but annoying. Didn't go in.",
    "Wrong place, I was looking for the laundromat next door. Staff were nice about it though.",
    "The bodega on the corner has cheaper coffee. Anyway, the street is getting crowded these days.",
    "Delivery driver left my order at the wrong building. Whole block is confusing to navigate.",
    "Leaving a review for my friend who works here. Hi Sam!",
    "Is this the place that used to be a hardware store? Miss that place.",
    "Five stars for the dog water bowl outside. Didn't order anything.",
    "Came by for the free wifi, used it for 10 min, left. No comment on the coffee.",
]
OPENING_DAY = "2026-07-10"
FIRST_DJ_NIGHT = min(EVENTS_BY_ID[i]["event_date"] for i in DJ_IDS)
DJ_THEMES = {"music_too_loud", "dj_praise", "sound_quality"}


def random_date(start, end):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    return s + timedelta(days=rng.randrange((e - s).days + 1))


def make_reviews(n_total=112):
    docs = []
    for n in range(1, n_total + 1):
        doc_id = f"REV-{n:04d}"
        new_doc()
        if n <= len(OFF_TOPIC):
            d = random_date(OPENING_DAY, LAST_DAY)
            docs.append({"doc_id": doc_id, "doc_type": "review", "date": d.isoformat(), "city": "New York",
                         "neighborhood": rng.choice(NEIGHBORHOODS), "event_id": None, "campaign_id": None,
                         "title": rng.choice(REVIEW_TITLES_MID), "rating": rng.choice([2, 3, 5]),
                         "_sentences": [OFF_TOPIC[n - 1]], "_themes": []})
            continue
        # About 40% of reviews are posted on or right after an event day and talk about it.
        r = rng.random()
        if r < 0.10:
            event_id = rng.choice(OPENING_IDS)
        elif r < 0.30:
            event_id = rng.choice(RUN_IDS)
        elif r < 0.40:
            event_id = rng.choice(DJ_IDS)
        else:
            event_id = None
        if event_id:
            ev = EVENTS_BY_ID[event_id]
            d = min(date.fromisoformat(ev["event_date"]) + timedelta(days=rng.choice([0, 1, 1, 2])), date.fromisoformat(LAST_DAY))
            campaign = ev["campaign_id"]
        else:
            d, campaign = None, None
        hosts = hosts_for(event_id)
        ctx = context_of(event_id)
        themes = pick_themes(ctx, rng.choice([2, 2, 3, 3, 4]))
        if d is None:  # reviews about the DJ nights come after the first one
            d = random_date(FIRST_DJ_NIGHT if set(themes) & DJ_THEMES else OPENING_DAY, LAST_DAY)
        sentences = [theme_line(t, hosts) for t in themes]
        if event_id:
            intro = {
                "opening": "Went to the grand opening party.",
                "run": "Joined the Saturday Run Club.",
                "dj": "Went to one of the Friday Night Sessions.",
            }[ctx]
            sentences.insert(0, intro)
        if rng.random() < 0.4:
            sentences.append(rng.choice(FILLER))
        rating = rating_for(themes)
        title = rng.choice(REVIEW_TITLES_POS if rating >= 4 else REVIEW_TITLES_NEG if rating <= 2 else REVIEW_TITLES_MID)
        docs.append({"doc_id": doc_id, "doc_type": "review", "date": d.isoformat(), "city": "New York",
                     "neighborhood": rng.choice(NEIGHBORHOODS), "event_id": event_id, "campaign_id": campaign,
                     "title": title, "rating": rating, "_sentences": sentences, "_themes": themes})
    return docs


def render_review(doc):
    return typo(" ".join(doc["_sentences"]), p=0.15) + f"\nRating: {doc['rating']}/5 stars"


# ---------------------------------------------------------------------------------------------
# Interviews: synthetic customer-discovery interviews, chunked later by speaker turn.
# ---------------------------------------------------------------------------------------------
PERSONAS = [
    ("remote worker", ["I work from home doing UX design, so I'm always hunting for a cafe to work from.",
                       "I'm a freelance copywriter, I basically live in coffee shops with my laptop.",
                       "I do customer support remotely, so I need somewhere with decent internet.",
                       "I'm a software engineer, fully remote since 2021."]),
    ("student", ["I'm a grad student at the college nearby, mostly studying.",
                 "I'm in my second year of undergrad, studying kinesiology actually.",
                 "I'm a nursing student, so I'm on a weird schedule and need caffeine at odd hours."]),
    ("neighbor", ["I've lived on this block for twelve years, two kids, I walk past every morning.",
                  "I'm a retired teacher, I live around the corner.",
                  "I live two streets over with my partner and our dog."]),
    ("runner", ["I'm training for my first half marathon, so Saturdays are long-run days.",
                "I just started running this year, a 5K is still a big deal for me.",
                "I've run for about ten years, mostly on my own until I found this club."]),
    ("music fan", ["I'm a big house music head, I go out most weekends.",
                   "I collect records, mostly Chicago and Detroit stuff, and I love a good sound system.",
                   "Honestly I came for the Friday nights, I follow a couple of the DJs who've played here."]),
    ("parent", ["I'm a stay-at-home dad with a three-year-old.",
                "I work part time and have a toddler, so mornings are my social time."]),
]
FIRST_NAMES = ["Priya", "Marcus", "Lena", "Diego", "Aisha", "Tom", "Yuki", "Sofia", "Kwame", "Hannah",
               "Ravi", "Noemi", "Jasper", "Imani", "Oscar", "Mei", "Andrea", "Fatima", "Luca", "Grace",
               "Sami", "Elif", "Jordan", "Camila", "Theo", "Zara", "Malik", "Ingrid", "Pablo", "Chloe",
               "Dev", "Rosa", "Kenji", "Amara", "Felix", "Nina", "Omar", "Bea", "Tariq", "Lucy",
               "Rafael", "Hana"]

Q_HEARD = ["How did you first hear about MarketMind Coffee?", "How did you find out about us?"]
A_HEARD = ["I saw a reel on Instagram from the opening party.", "A friend dragged me to one of the pop-ups.",
           "A coworker told me about the Saturday run club.", "Someone posted a TikTok of the run club and it looked fun.",
           "A flyer at the laundromat, honestly.", "Walked past during the build-out and saw the record wall through the window."]
TOPIC_QS = {
    "coffee": ["What do you think of the coffee and food?", "How's the coffee, in your opinion?"],
    "run": ["Have you joined the Saturday run club? How was it?", "What's the run club like for you?"],
    "events": ["Have you been to any of our other events? What was that like?", "Tell me about the events you've come to."],
    "return": ["What would make you come back more often?", "What would turn you into a regular?"],
    "fix": ["Anything that annoyed you or that we should fix?", "What's not working for you?"],
}
TOPIC_THEMES = {
    "coffee": ["great_espresso", "price_high", "pastries_sold_out"],
    "run": ["pace_too_fast", "run_community", "run_leader_praise", "more_run_times", "post_run_coffee_wait"],
    "events": ["long_line_opening", "dj_praise", "music_too_loud", "sound_quality"],
    "return": ["more_run_times", "seating_laptop", "friendly_staff", "cozy_vibe"],
    "fix": ["seating_laptop", "wifi_slow", "pace_too_fast", "music_too_loud", "price_high"],
}
PERSONA_BIAS = {
    "remote worker": ["seating_laptop", "wifi_slow", "great_espresso"],
    "student": ["price_high", "seating_laptop", "more_run_times"],
    "neighbor": ["music_too_loud", "friendly_staff", "run_community"],
    "runner": ["pace_too_fast", "run_community", "more_run_times", "post_run_coffee_wait"],
    "music fan": ["dj_praise", "sound_quality", "long_line_opening"],
    "parent": ["more_run_times", "cozy_vibe", "pace_too_fast"],
}
HEDGES = ["Hmm, ", "Honestly, ", "I mean, ", "So, ", "", "", "Yeah, ", "Good question. "]
EVENT_LEADS = {
    "opening": ["I went to the opening party.", "I was at the grand opening in July."],
    "dj": ["I've been to two of the Friday DJ nights.", "I went to one Friday Night Session."],
    "none": ["I haven't been to an event yet, just regular visits."],
}
RUN_LEADS = ["I run with the club most Saturdays.", "I've done a few of the Saturday runs.", "I went to my first run last month."]
RUN_NONE = "I haven't tried the run club yet."


def make_interviews(n_total=42):
    docs = []
    for n in range(1, n_total + 1):
        persona, intros = PERSONAS[(n - 1) % len(PERSONAS)]
        name = FIRST_NAMES[n - 1]
        new_doc()
        d = random_date(FIRST_DJ_NIGHT, "2026-12-04")  # after the first DJ night, so every lead fits
        hosts = hosts_for(None)
        turns = [["Interviewer", "Thanks for chatting with us. Tell me a bit about yourself and your coffee routine."],
                 [f"{name}", rng.choice(intros)],
                 ["Interviewer", rng.choice(Q_HEARD)], [f"{name}", rng.choice(A_HEARD)]]
        themes = []
        topics = rng.sample(list(TOPIC_QS), k=rng.choice([3, 4, 5]))
        if persona == "runner" and "run" not in topics:
            topics[0] = "run"
        for topic in topics:
            cands = TOPIC_THEMES[topic] + [t for t in PERSONA_BIAS[persona] if t in TOPIC_THEMES[topic]] * 2
            t = rng.choice(cands)
            pieces = []
            if topic == "run":
                if persona in ("runner", "parent") or rng.random() < 0.7:
                    pieces.append(rng.choice(RUN_LEADS))
                else:
                    pieces.append(RUN_NONE)
                    t = None
            if topic == "events":
                if t == "long_line_opening":
                    kind = "opening"
                else:  # DJ themes: mostly the Friday nights, sometimes the opening party's DJ
                    kind = rng.choice(["opening", "dj", "dj", "none"])
                pieces.append(rng.choice(EVENT_LEADS[kind]))
                if kind == "none":
                    t = None
            if t:
                pieces.append(theme_line(t, hosts))
                themes.append(t)
                if rng.random() < 0.4:
                    extras = [x for x in PERSONA_BIAS[persona] if x != t and "general" in THEMES[x]["ctx"]]
                    if extras:
                        extra = rng.choice(extras)
                        pieces.append(theme_line(extra, hosts))
                        themes.append(extra)
            body, hedge = " ".join(pieces), rng.choice(HEDGES)
            if hedge and body and not body.startswith(("I ", "I'")):
                body = body[0].lower() + body[1:]
            answer = hedge + body
            turns += [["Interviewer", rng.choice(TOPIC_QS[topic])], [name, answer.strip()]]
        turns += [["Interviewer", "Anything else you'd like to add?"], [name, rng.choice(FILLER + ["No, that's it. Thanks!"])]]
        docs.append({"doc_id": f"INT-{n:03d}", "doc_type": "interview", "date": d.isoformat(), "city": "New York",
                     "neighborhood": rng.choice(NEIGHBORHOODS), "event_id": None, "campaign_id": None,
                     "title": f"Customer interview: {name}, {persona}", "persona": persona, "rating": None,
                     "_turns": turns, "_themes": sorted(set(themes))})
    return docs


def render_interview(doc):
    return "\n".join(f"{who}: {what}" for who, what in doc["_turns"])


# ---------------------------------------------------------------------------------------------
# Plant needles into chosen documents.
# ---------------------------------------------------------------------------------------------
def plant_needles(docs):
    used = set()
    planted = {}
    for needle, spec in NEEDLES.items():
        lines = spec["lines"][:]
        planted[needle] = []
        for (doc_type, event_ids), line in zip(spec["where"], lines):
            cands = [d for d in docs if d["doc_type"] == doc_type and d["doc_id"] not in used
                     and (event_ids is None or d["event_id"] in event_ids)
                     and (doc_type != "review" or d["_themes"])]  # never inside an off-topic review
            if event_ids is None and doc_type == "review":
                cands = [d for d in cands if d["event_id"] is None] or cands
            doc = rng.choice(cands)
            used.add(doc["doc_id"])
            planted[needle].append(doc["doc_id"])
            if doc_type == "survey":
                slot = 0 if needle in POSITIVE_NEEDLES else 1
                doc["_parts"][slot][1] = line + " " + doc["_parts"][slot][1]
            elif doc_type == "review":
                pos = rng.randrange(1, len(doc["_sentences"]) + 1)
                doc["_sentences"].insert(pos, line)
            else:
                # Add as its own Q/A turn, so turn chunking keeps the fact in one chunk.
                q = rng.choice(["Is there anything specific you've noticed?", "Any other ideas or requests?",
                                "Anything else on your mind about the space?"])
                at = len(doc["_turns"]) - 2
                doc["_turns"][at:at] = [["Interviewer", q], [doc["_turns"][1][0], line]]
    return planted


def main():
    surveys = make_surveys()
    reviews = make_reviews()
    interviews = make_interviews()
    docs = interviews + surveys + reviews
    planted = plant_needles(docs)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    labels = {"themes": {}, "needles": planted, "doc_themes": {}}
    with open(OUT_DIR / "corpus.jsonl", "w") as f:
        for doc in docs:
            if doc["doc_type"] == "survey":
                text = render_survey(doc)
            elif doc["doc_type"] == "review":
                text = render_review(doc)
            else:
                text = render_interview(doc)
            labels["doc_themes"][doc["doc_id"]] = doc["_themes"]
            for t in doc["_themes"]:
                labels["themes"].setdefault(t, []).append(doc["doc_id"])
            out = {k: v for k, v in doc.items() if not k.startswith("_")}
            out["text"] = text
            f.write(json.dumps(out, ensure_ascii=False) + "\n")
    (OUT_DIR / "corpus_labels.json").write_text(json.dumps(labels, indent=1))
    by_type = {}
    for d in docs:
        by_type[d["doc_type"]] = by_type.get(d["doc_type"], 0) + 1
    print(f"Wrote {len(docs)} documents to data/research/corpus.jsonl: {by_type}")


if __name__ == "__main__":
    main()
