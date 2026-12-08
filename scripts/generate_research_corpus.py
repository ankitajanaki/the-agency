"""Generate the mock customer research corpus for Bassline Café.

Writes, deterministically (fixed seed):
  data/research/corpus.jsonl        one document per line: interviews, survey open-ends, reviews
  data/research/corpus_labels.json  the planted themes and "needles" per document (ground truth;
                                    never indexed, used only to build and check the gold set)

Run:  uv run scripts/generate_research_corpus.py

Event and campaign ids come from data/events.json, the list shared with the marketing database.

How the corpus is built
- Recurring THEMES (music too loud to talk, great espresso, long line at the opening, want more
  daytime sets, ...) are planted on purpose in many documents with varied wording, so the agent
  has real patterns to find.
- NEEDLES are specific facts planted in only 2 to 4 documents each (oat milk ran out at the block
  party, the card reader went down on opening night, ...). Retrieval gold questions mostly target
  needles, so "did the right documents come back?" has a precise answer.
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

EVENTS_BY_ID = {e["event_id"]: e for e in EVENTS["events"]}
OPENING_IDS = ["EVT-003", "EVT-004", "EVT-005"]
POPUP_IDS = ["EVT-001", "EVT-002"]
# Friday Night Sessions that have already happened (EVT-015 is next Friday, so it has no feedback yet).
FRIDAY_IDS = [f"EVT-{i:03d}" for i in range(6, 15)]
VINYL_IDS = ["EVT-016", "EVT-017", "EVT-018"]


def context_of(event_id):
    if event_id is None:
        return "general"
    if event_id in POPUP_IDS:
        return "popup"
    if event_id in OPENING_IDS:
        return "opening"
    if event_id in FRIDAY_IDS:
        return "friday"
    return "vinyl"


# ---------------------------------------------------------------------------------------------
# Themes: recurring patterns. "ctx" = contexts where the theme can appear. "tone" feeds ratings.
# {dj} is replaced with the event's DJ (or a random one).
# ---------------------------------------------------------------------------------------------
ALL = {"popup", "opening", "friday", "vinyl", "general"}
THEMES = {
    "music_too_loud": {
        "ctx": {"opening", "friday", "general"}, "tone": -1,
        "lines": [
            "The music was so loud we couldn't hear each other talk.",
            "Honestly the volume was a bit much, I had to shout my order at the barista.",
            "Love the vibe but it's way too loud to have a conversation after 8.",
            "We left early because we literally could not hear ourselves think.",
            "Turn it down a notch, the bass was rattling my cup.",
            "Great tunes, but my date and I were yelling across a tiny table.",
            "It was hard to chat with friends over the speakers.",
            "The sound level made it impossible to catch up with anyone.",
            "My ears were ringing on the walk home, which is not what I expect from a coffee shop.",
            "Couldn't really talk, it felt more like a club than a cafe.",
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
            "I came for the music and stayed for the coffee, it's that good.",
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
    "more_daytime_sets": {
        "ctx": ALL, "tone": 0,
        "lines": [
            "I'd love some daytime DJ sets on weekends, not everyone can stay out late.",
            "Please do afternoon sessions! Friday nights don't work for me.",
            "A Saturday afternoon set would be perfect, coffee plus records in the daylight.",
            "Wish there were music events earlier in the day.",
            "Can you do a lunchtime or weekend daytime thing? I'm asleep by ten.",
            "More daytime sets please, the evening events are hard with work.",
            "A Sunday afternoon DJ would be my dream weekend plan.",
            "I'd come every week if there were sets before 6pm.",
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
    "dj_praise": {
        "ctx": {"popup", "opening", "friday", "vinyl"}, "tone": 1,
        "lines": [
            "{dj} absolutely killed it, the set was deep and groovy all night.",
            "Huge props to {dj}, the track selection was perfect.",
            "{dj} read the room so well, everyone was dancing by the end.",
            "Came specifically to see {dj} and was not disappointed.",
            "The DJ, {dj}, kept the energy warm without going too hard.",
            "{dj}'s set was the highlight of my week.",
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
    "sound_quality": {
        "ctx": {"opening", "friday", "vinyl", "general"}, "tone": 1,
        "lines": [
            "The sound system is incredible, warm and clear even at low volume.",
            "Hearing records on those speakers was a treat, so much detail.",
            "Audio setup is clearly high end, the low end is clean not muddy.",
            "Vinyl sounds amazing in there, really warm.",
            "Whoever tuned the room did a great job, it sounds beautiful.",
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
}

# ---------------------------------------------------------------------------------------------
# Needles: specific facts planted in a few documents. "where" lists placement slots as
# (doc_type, allowed event_ids or None for no constraint). Each slot gets one distinct line.
# ---------------------------------------------------------------------------------------------
NEEDLES = {
    "oat_milk_ran_out": {
        "lines": [
            "They ran out of oat milk halfway through the block party so I had to get my latte with whole milk.",
            "No oat milk left by mid-afternoon, which is rough when you're lactose intolerant.",
            "By 3pm the plant-based milk was gone and they could only offer dairy.",
        ],
        "where": [("survey", ["EVT-004"]), ("survey", ["EVT-004"]), ("review", ["EVT-004"])],
    },
    "card_reader_down": {
        "lines": [
            "The card machine went down at the launch party and it was cash only for like twenty minutes.",
            "Their payment terminal crashed so nobody could tap to pay for a while.",
            "POS system died during the opening night rush, people were running to the ATM.",
        ],
        "where": [("survey", ["EVT-003"]), ("survey", ["EVT-003"]), ("review", ["EVT-003"])],
    },
    "nadia_all_vinyl": {
        "lines": [
            "Nadia Sol played an all-vinyl set, no laptop, and you could feel the difference.",
            "Loved that the Halloween DJ only spun records the whole night, real wax only.",
            "Seeing someone mix purely from vinyl crates was special.",
        ],
        "where": [("survey", ["EVT-009"]), ("survey", ["EVT-009"]), ("review", ["EVT-009"])],
    },
    "one_restroom": {
        "lines": [
            "There's only one bathroom, and the line for it during events is ridiculous.",
            "A single restroom for a packed DJ night is not enough.",
            "Waited fifteen minutes for the toilet on Friday.",
            "They need a second loo, one restroom can't handle a crowd.",
        ],
        "where": [("survey", FRIDAY_IDS), ("survey", FRIDAY_IDS), ("review", None), ("interview", None)],
    },
    "basslines_tonic": {
        "lines": [
            "The Bassline Tonic, cold brew with tonic and orange zest, is my new favorite drink.",
            "That espresso tonic with the orange peel is so refreshing, I order it every time.",
            "Their signature cold brew and tonic thing with citrus is incredible.",
        ],
        "where": [("review", None), ("survey", FRIDAY_IDS), ("interview", None)],
    },
    "neighbor_noise": {
        "lines": [
            "I live upstairs on the block and the bass from Friday nights goes until past 11, which keeps my kid awake.",
            "As a neighbor, the late noise and the crowd smoking outside after midnight is a problem.",
            "People spilling onto the sidewalk after the DJ set are loud late at night, we hear it through our windows.",
        ],
        "where": [("interview", None), ("review", None), ("interview", None)],
    },
    "kids_family_set": {
        "lines": [
            "Would you ever do a family-friendly early set? My toddler loves dancing to house music.",
            "A kids' dance party on a Saturday morning would be amazing for parents in the area.",
            "Something parents can bring little ones to, like a 10am mini rave, would be a hit.",
        ],
        "where": [("interview", None), ("survey", VINYL_IDS), ("review", None)],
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
        "where": [("review", None), ("survey", ["EVT-004", "EVT-005"]), ("interview", None)],
    },
    "cardamom_bun": {
        "lines": [
            "The cardamom bun is unreal, sticky and fragrant, get one before they're gone.",
            "That Scandinavian-style spiced knot pastry is the best thing on the counter.",
            "I dream about their cardamom buns.",
        ],
        "where": [("review", None), ("review", None), ("survey", VINYL_IDS)],
    },
    "too_dark_menu": {
        "lines": [
            "It's so dim on Friday nights that I couldn't read the menu board.",
            "Lighting is really low during the DJ sets, had to use my phone flashlight to see the drinks list.",
            "Too dark at night to see what you're ordering.",
        ],
        "where": [("survey", FRIDAY_IDS), ("survey", FRIDAY_IDS), ("review", None)],
    },
    "earplugs_quiet_room": {
        "lines": [
            "Maybe hand out earplugs at the door on DJ nights like some venues do.",
            "A quieter back room or patio where you can step away from the speakers would help.",
            "Offering free foam earplugs would be a thoughtful touch.",
        ],
        "where": [("survey", FRIDAY_IDS), ("survey", OPENING_IDS), ("interview", None)],
    },
    "loyalty_points_missing": {
        "lines": [
            "I signed up for the rewards program but my points never showed up in the app.",
            "The loyalty app says zero stamps even though I've bought like six coffees.",
            "Joined the loyalty thing at the register and my account still has no points.",
        ],
        "where": [("survey", VINYL_IDS), ("review", None), ("interview", None)],
    },
    "bring_your_own_record": {
        "lines": [
            "You should do a bring-your-own-record night where guests get to play one track each.",
            "I'd love to share a record from my collection at one of the listening sessions.",
            "Open decks or BYO vinyl Sunday would be such a fun community thing.",
        ],
        "where": [("survey", VINYL_IDS), ("survey", VINYL_IDS), ("interview", None)],
    },
    "popup_rain_tent": {
        "lines": [
            "It poured at the market pop-up and the tent started leaking right over the coffee station.",
            "Rain soaked the second pop-up, the canopy dripped on everyone in line.",
            "The weather ruined the market stall a bit, the tent couldn't keep the rain out.",
        ],
        "where": [("survey", ["EVT-002"]), ("survey", ["EVT-002"]), ("survey", ["EVT-002"])],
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
            "More caffeine-free drinks for the evening events please, I can't have espresso at 10pm.",
            "Decaf choices are limited, which matters when the party is at night.",
        ],
        "where": [("survey", FRIDAY_IDS), ("survey", FRIDAY_IDS), ("review", None)],
    },
    "matcha_too_sweet": {
        "lines": [
            "The matcha latte was way too sweet, tasted like syrup.",
            "Green tea latte had so much sugar I couldn't finish it.",
            "Their matcha drink is overly sugary, please make an unsweetened version.",
        ],
        "where": [("review", None), ("review", None), ("survey", OPENING_IDS)],
    },
    "record_store_collab": {
        "lines": [
            "You should team up with the record shop down the street for a crate-digging day.",
            "A collab with a local vinyl store, like a pop-up record sale in the cafe, would be great.",
            "Partner with neighborhood record sellers so we can buy what the DJ plays.",
        ],
        "where": [("interview", None), ("interview", None), ("survey", VINYL_IDS)],
    },
}

POSITIVE_NEEDLES = {"nadia_all_vinyl", "basslines_tonic", "cardamom_bun"}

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

DJS = ["Mara Vos", "Kofi Lane", "Selector Rue", "Nadia Sol", "Tomás Ibarra", "Jules Okafor"]
NEIGHBORHOODS = ["Bushwick", "Bushwick", "Bushwick", "Ridgewood", "Williamsburg", "Bed-Stuy", "East Williamsburg"]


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


def theme_line(theme, dj):
    lines = [x for x in THEMES[theme]["lines"] if x not in _used_in_doc] or THEMES[theme]["lines"]
    line = rng.choice(lines)
    _used_in_doc.add(line)
    return line.replace("{dj}", dj)


def pick_themes(ctx, k):
    pool = [t for t, v in THEMES.items() if ctx in v["ctx"]]
    # music_too_loud and long_line are heavy on purpose: they are the stories of the opening.
    weights = [3 if t in ("music_too_loud", "long_line_opening", "great_espresso") else 1 for t in pool]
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
SURVEY_COUNTS = {"popup": 9, "opening": 16, "friday": 8, "vinyl": 7}
ENJOY_Q = "What did you enjoy most?"
IMPROVE_Q = "What should we improve?"
OTHER_Q = "Anything else you'd like to tell us?"


def make_surveys():
    docs = []
    n = 0
    for event_id, ev in EVENTS_BY_ID.items():
        ctx = context_of(event_id)
        if event_id == "EVT-015":
            continue  # hasn't happened yet
        for _ in range(SURVEY_COUNTS[ctx]):
            n += 1
            new_doc()
            themes = pick_themes(ctx, rng.choice([1, 2, 2, 3]))
            pos = [t for t in themes if THEMES[t]["tone"] >= 0] or ["cozy_vibe"]
            neg = [t for t in themes if THEMES[t]["tone"] < 0]
            dj = ev["dj_name"]
            enjoy = " ".join(theme_line(t, dj) for t in pos)
            improve = " ".join(theme_line(t, dj) for t in neg) or rng.choice(
                ["Nothing really.", "Keep doing what you're doing.", "Maybe more seating?", "n/a"])
            parts = [[ENJOY_Q, enjoy], [IMPROVE_Q, improve]]
            if rng.random() < 0.3:
                parts.append([OTHER_Q, rng.choice(FILLER)])
            d = ev["event_date"]
            submitted = (date.fromisoformat(d) + timedelta(days=rng.choice([0, 1, 1, 2, 3]))).isoformat()
            rating = rating_for(themes)
            docs.append({
                "doc_id": f"SRV-{n:04d}",
                "doc_type": "survey",
                "date": submitted,
                "city": "Brooklyn",
                "neighborhood": rng.choice(NEIGHBORHOODS),
                "event_id": event_id,
                "campaign_id": ev["campaign_id"],
                "title": f"Post-event survey: {ev['name']}",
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
# Reviews: public-review style (Yelp-like), renamed to Bassline Café. Typos and off-topic noise.
# ---------------------------------------------------------------------------------------------
REVIEW_TITLES_POS = ["Great coffee, great records", "New favorite spot", "Finally a cafe with taste",
                     "Coffee + house music = yes", "Worth the trip", "Love this place"]
REVIEW_TITLES_NEG = ["Good idea, rough execution", "Too loud for me", "Not sure about this one",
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


def random_date(start, end):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    return s + timedelta(days=rng.randrange((e - s).days + 1))


def make_reviews(n_total=112):
    docs = []
    for n in range(1, n_total + 1):
        doc_id = f"REV-{n:04d}"
        new_doc()
        if n <= len(OFF_TOPIC):
            d = random_date("2026-10-05", "2026-12-06")
            docs.append({"doc_id": doc_id, "doc_type": "review", "date": d.isoformat(), "city": "Brooklyn",
                         "neighborhood": rng.choice(NEIGHBORHOODS), "event_id": None, "campaign_id": None,
                         "title": rng.choice(REVIEW_TITLES_MID), "rating": rng.choice([2, 3, 5]),
                         "_sentences": [OFF_TOPIC[n - 1]], "_themes": []})
            continue
        # About a third of reviews are posted on or right after an event day and talk about it.
        r = rng.random()
        if r < 0.15:
            event_id = rng.choice(OPENING_IDS)
        elif r < 0.33:
            event_id = rng.choice(FRIDAY_IDS)
        elif r < 0.38:
            event_id = rng.choice(VINYL_IDS)
        else:
            event_id = None
        if event_id:
            ev = EVENTS_BY_ID[event_id]
            d = date.fromisoformat(ev["event_date"]) + timedelta(days=rng.choice([0, 1, 1, 2]))
            dj, campaign = ev["dj_name"], ev["campaign_id"]
        else:
            d = random_date("2026-10-05", "2026-12-06")
            dj, campaign = rng.choice(DJS), None
        ctx = context_of(event_id)
        themes = pick_themes(ctx, rng.choice([2, 2, 3, 3, 4]))
        sentences = [theme_line(t, dj) for t in themes]
        if event_id:
            intro = {
                "opening": f"Went to the {EVENTS_BY_ID[event_id]['name'].replace('Grand Opening ', 'grand opening ').lower()}.",
                "friday": "Went to one of the Friday Night Sessions.",
                "vinyl": "Went to the Sunday vinyl listening session.",
            }[ctx]
            sentences.insert(0, intro)
        if rng.random() < 0.4:
            sentences.append(rng.choice(FILLER))
        rating = rating_for(themes)
        title = rng.choice(REVIEW_TITLES_POS if rating >= 4 else REVIEW_TITLES_NEG if rating <= 2 else REVIEW_TITLES_MID)
        docs.append({"doc_id": doc_id, "doc_type": "review", "date": d.isoformat(), "city": "Brooklyn",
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
                 "I'm in my second year of undergrad, studying audio engineering actually.",
                 "I'm a nursing student, so I'm on a weird schedule and need caffeine at odd hours."]),
    ("neighbor", ["I've lived on this block for twelve years, two kids, I walk past every morning.",
                  "I'm a retired teacher, I live around the corner.",
                  "I live two streets over with my partner and our dog."]),
    ("local DJ", ["I DJ around Brooklyn, mostly deep house and disco, a few residencies.",
                  "I play records at a couple of bars nearby and run a small label.",
                  "I'm a DJ and producer, I've been playing house for about fifteen years."]),
    ("house music fan", ["I'm a big house music head, I go out most weekends.",
                         "I collect records, mostly Chicago and Detroit stuff, and I love a good sound system.",
                         "Honestly I came for the music, I follow a lot of the DJs who've played here."]),
    ("parent", ["I'm a stay-at-home dad with a three-year-old.",
                "I work part time and have a toddler, so mornings are my social time."]),
]
FIRST_NAMES = ["Priya", "Marcus", "Lena", "Diego", "Aisha", "Tom", "Yuki", "Sofia", "Kwame", "Hannah",
               "Ravi", "Noemi", "Jasper", "Imani", "Oscar", "Mei", "Andre", "Fatima", "Luca", "Grace",
               "Sam", "Elif", "Jordan", "Camila", "Theo", "Zara", "Malik", "Ingrid", "Pablo", "Chloe",
               "Dev", "Rosa", "Kenji", "Amara", "Felix", "Nina", "Omar", "Bea", "Tariq", "Lucy",
               "Rafael", "Hana"]

Q_HEARD = ["How did you first hear about Bassline Café?", "How did you find out about us?"]
A_HEARD = ["I saw a reel on Instagram from the opening party.", "A friend dragged me to the pop-up in the park.",
           "Walked past during the build-out and saw the record wall through the window.",
           "Someone posted a TikTok of a Friday night and it looked fun.", "A flyer at the laundromat, honestly.",
           "The DJ I follow posted that they were playing here."]
TOPIC_QS = {
    "coffee": ["What do you think of the coffee and food?", "How's the coffee, in your opinion?"],
    "music": ["How do you feel about the music in the space?", "What about the music and the events?"],
    "events": ["Have you been to any of our events? What was that like?", "Tell me about the events you've come to."],
    "return": ["What would make you come back more often?", "What would turn you into a regular?"],
    "fix": ["Anything that annoyed you or that we should fix?", "What's not working for you?"],
}
TOPIC_THEMES = {
    "coffee": ["great_espresso", "price_high", "pastries_sold_out"],
    "music": ["music_too_loud", "sound_quality", "dj_praise", "more_daytime_sets"],
    "events": ["long_line_opening", "dj_praise", "music_too_loud"],
    "return": ["more_daytime_sets", "seating_laptop", "friendly_staff", "cozy_vibe"],
    "fix": ["seating_laptop", "wifi_slow", "music_too_loud", "price_high"],
}
PERSONA_BIAS = {
    "remote worker": ["seating_laptop", "wifi_slow", "great_espresso"],
    "student": ["price_high", "seating_laptop", "more_daytime_sets"],
    "neighbor": ["music_too_loud", "more_daytime_sets", "friendly_staff"],
    "local DJ": ["sound_quality", "dj_praise", "music_too_loud"],
    "house music fan": ["dj_praise", "sound_quality", "long_line_opening"],
    "parent": ["more_daytime_sets", "cozy_vibe", "music_too_loud"],
}
HEDGES = ["Hmm, ", "Honestly, ", "I mean, ", "So, ", "", "", "Yeah, ", "Good question. "]
EVENT_LEADS = ["I went to the opening weekend.", "I've been to two of the Friday nights.",
               "I went to the opening and one Friday.", "Just the Sunday vinyl thing so far.",
               "I haven't been to an event yet, just regular visits."]


def make_interviews(n_total=42):
    docs = []
    for n in range(1, n_total + 1):
        persona, intros = PERSONAS[(n - 1) % len(PERSONAS)]
        name = FIRST_NAMES[n - 1]
        new_doc()
        d = random_date("2026-10-06", "2026-12-04")
        dj = rng.choice(DJS)
        turns = [["Interviewer", "Thanks for chatting with us. Tell me a bit about yourself and your coffee routine."],
                 [f"{name}", rng.choice(intros)],
                 ["Interviewer", rng.choice(Q_HEARD)], [f"{name}", rng.choice(A_HEARD)]]
        themes = []
        topics = rng.sample(list(TOPIC_QS), k=rng.choice([3, 4, 5]))
        for topic in topics:
            cands = TOPIC_THEMES[topic] + [t for t in PERSONA_BIAS[persona] if t in TOPIC_THEMES[topic]] * 2
            t = rng.choice(cands)
            pieces = []
            if topic == "events":
                lead = rng.choice(EVENT_LEADS)
                if "haven't" in lead:
                    t = None
                elif t == "long_line_opening" and "opening" not in lead:
                    lead = "I went to the opening weekend."
                pieces.append(lead)
            if t:
                pieces.append(theme_line(t, dj))
                themes.append(t)
                if rng.random() < 0.4:
                    extras = [x for x in PERSONA_BIAS[persona] if x != t and "general" in THEMES[x]["ctx"]]
                    if extras:
                        extra = rng.choice(extras)
                        pieces.append(theme_line(extra, dj))
                        themes.append(extra)
            body, hedge = " ".join(pieces), rng.choice(HEDGES)
            if hedge and body and not body.startswith(("I ", "I'")):
                body = body[0].lower() + body[1:]
            answer = hedge + body
            turns += [["Interviewer", rng.choice(TOPIC_QS[topic])], [name, answer.strip()]]
        turns += [["Interviewer", "Anything else you'd like to add?"], [name, rng.choice(FILLER + ["No, that's it. Thanks!"])]]
        docs.append({"doc_id": f"INT-{n:03d}", "doc_type": "interview", "date": d.isoformat(), "city": "Brooklyn",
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
