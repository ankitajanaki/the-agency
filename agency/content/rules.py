"""Hard checks, in code, before the critic runs. A draft with any 'error' is never approved,
whatever its rubric score. 'warning's are style notes passed to the critic and the reviser.

    from agency.content.rules import check
    violations = check(text, brief)
"""

import re
import unicodedata
from datetime import date

from . import brand
from .schema import Brief, RuleViolation

EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿⌀-⏿]")
HASHTAG_RE = re.compile(r"(?<![\w#])#(\w+)")
URL_RE = re.compile(r"(https?://|www\.)\S+|\b[\w-]+\.(com|co|io|net|org|nyc|link|ly)\b(/\S*)?", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
PHONE_RE = re.compile(r"\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
PRICE_RE = re.compile(r"\$\s?\d|\b\d{1,3}\s?% off\b|\b\d{1,3}%|\bhalf[- ]off\b|\bdiscount\w*|\bbogo\b|"
                      r"\bfor free\b|\bfree (coffee|drinks?|entry|admission|cortados?|espresso|pastr\w+|refills?)\b", re.I)
QUOTE_RE = re.compile(r"[\"“]([^\"“”]{12,}?)[\"”]")
TIME_RE = re.compile(r"\b\d{1,2}(:\d{2})?\s?(am|pm)\b|\b\d{1,2}:\d{2}\b|\bnoon\b", re.I)
CAPS_OK = {"DJ", "DJS", "RSVP", "MPH", "PR", "PRS", "NYC", "ID", "BK", "LP", "LPS", "EP", "UK", "USA", "BYO", "AM", "PM", "TBA", "FAQ",
           "DM", "DMS", "Q&A", "OK", "BPM", "HQ", "ASAP", "NY", "RSVPS"}


def _phrase_in(phrase: str, text_norm: str) -> bool:
    """Whole-word match for word phrases; plain substring for things like '#1' or '21+'."""
    if re.match(r"^[\w' -]+$", phrase):
        return re.search(r"(?<![\w'])" + re.escape(phrase) + r"(?![\w'])", text_norm) is not None
    return phrase in text_norm


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _date_mentioned(text: str, d: date) -> bool:
    t = text.lower()
    month_short, month_long = d.strftime("%b").lower(), d.strftime("%B").lower()
    pats = [rf"\b({month_short}|{month_long})\.?\s+{d.day}(st|nd|rd|th)?\b", rf"\b{d.day}(st|nd|rd|th)?\s+({month_short}|{month_long})\b",
            rf"\b{d.month}/{d.day}\b"]
    return any(re.search(p, t) for p in pats)


_STOP = {"the", "a", "an", "and", "or", "of", "on", "at", "to", "for", "in", "is", "are", "by", "with", "there", "now",
         "our", "we", "every", "from", "this", "that"}


def _overlap(key_point: str, text: str) -> bool:
    """Does the post carry this key point? At least half of its content words appear in the post."""
    words = {w for w in re.findall(r"[a-z0-9']+", key_point.lower()) if w not in _STOP and len(w) > 2}
    t = set(re.findall(r"[a-z0-9']+", text.lower()))
    return bool(words) and len(words & t) >= max(1, len(words) // 2)


NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _carried(key_point: str, text: str) -> bool:
    """Is this key point in the post? One with numbers needs one of them, written as digits;
    one without needs half its content words (see _overlap)."""
    numbers = set(NUMBER_RE.findall(key_point.replace(",", "")))
    if numbers:
        return bool(numbers & set(NUMBER_RE.findall(text.replace(",", ""))))
    return _overlap(key_point, text)


def research_quotes(brief: Brief) -> list[str]:
    return [brand.norm(q.quote) for t in brief.research_themes for q in t.quotes]


def check(text: str, brief: Brief, alt_text: str | None = None) -> list[RuleViolation]:
    out: list[RuleViolation] = []

    def err(rule, msg):
        out.append(RuleViolation(rule=rule, severity="error", message=msg))

    def warn(rule, msg):
        out.append(RuleViolation(rule=rule, severity="warning", message=msg))

    spec = brand.PLATFORMS[brief.platform]
    n = len(text)
    tn = brand.norm(text)
    t_plain = _strip_accents(tn)
    body = HASHTAG_RE.sub("", text)

    # --- length ---
    if n > spec.hard_limit:
        err("char_limit", f"{n} characters; {spec.name} allows {spec.hard_limit}. Cut it to under {spec.target[1]}.")
    elif not (spec.target[0] <= n <= spec.target[1]):
        warn("target_length", f"{n} characters; aim for {spec.target[0]} to {spec.target[1]} on {spec.name}.")
    if not text.strip():
        err("empty", "The draft is empty.")

    # --- compliance rule 1 and the voice guide's avoid list ---
    for p in brand.BANNED_PHRASES:
        if _phrase_in(p, tn):
            err("banned_phrase", f'"{p}" is an unverifiable claim (compliance rule 1). Remove it; say "our favorite" or describe the thing.')
    for w, instead in brand.AVOID_WORDS.items():
        if _phrase_in(w, tn) and not any(_phrase_in(w, p) for p in brand.BANNED_PHRASES if _phrase_in(p, tn)):
            err("avoid_word", f'"{w}" is on the brand voice avoid list; {instead}.')

    # --- compliance rule 2: competitors ---
    for c in brand.competitors():
        cn = _strip_accents(brand.norm(c))
        if re.search(r"(?<![\w])" + re.escape(cn) + r"(?![\w])", t_plain):
            err("competitor", f'Names another venue ("{c}") (compliance rule 2). Remove it; don\'t compare.')
    if re.search(r"\b(better|cheaper|nicer|faster) than (any|other|every|the) (caf[eé]s?|coffee shops?|spots?|places?)\b", t_plain):
        err("competitor", "Compares MarketMind Coffee to other cafés (compliance rule 2). Remove the comparison.")

    # --- compliance rule 3 + platform rules: event posts ---
    facts = brand.event_facts(brief.event_id)
    if facts:
        host, role = facts["host_name"], facts["host_role"]
        if host and _strip_accents(host.lower()) not in t_plain:
            err("host_credit", f'Event post must credit the {role} by name, spelled exactly "{host}" (compliance rule 3).')
        elif host and host not in text:
            err("host_credit", f'Spell the {role}\'s name exactly "{host}" (compliance rule 3).')
        as_of = date.fromisoformat(brief.as_of) if brief.as_of else date.today()
        ev_date = date.fromisoformat(facts["date"])
        if ev_date >= as_of:  # promoting an upcoming event
            if not _date_mentioned(text, ev_date):
                err("event_date", f'Upcoming event post must give the date, e.g. "{facts["date_display"]}".')
            if facts["start"] and not TIME_RE.search(text):
                err("event_time", f'Upcoming event post must give the start time, e.g. "{facts["date_display"]}, {facts["start"]}".')
        others = [d for d in brand.host_names() if d != host and _strip_accents(d.lower()) in t_plain
                  and not any(d.lower() in k.lower() for k in brief.key_points)]
        for d in others:
            warn("other_host", f'Mentions {d}, who is not hosting this event; check that is intended.')

    # --- compliance rule 4: alcohol ---
    if not brief.serves_alcohol:
        for w in brand.ALCOHOL_WORDS:
            if _phrase_in(w, tn):
                err("alcohol", f'"{w}": this event serves no alcohol, so don\'t imply it does (compliance rule 4).')
    elif "21+ with id" not in tn:
        err("alcohol", 'This event serves alcohol, so the post must say "21+ with ID" (compliance rule 4).')

    # --- compliance rule 5: quotes only from the research, verbatim ---
    allowed = research_quotes(brief)
    for m in QUOTE_RE.finditer(text):
        q = brand.norm(m.group(1)).strip(" .,!")
        if len(q.split()) >= 3 and not any(q in a for a in allowed):
            err("unsourced_quote", f'"{m.group(1)}" reads as a guest quote but is not verbatim in the research. Use an exact research quote or drop the quote marks.')

    # --- compliance rule 6: privacy ---
    if EMAIL_RE.search(text) or PHONE_RE.search(text):
        err("privacy", "Contains an email address or phone number (compliance rule 6). Remove it.")

    # --- compliance rule 7: no prices, discounts or promotions not in the brief ---
    kp = " ".join(brief.key_points).lower()
    for m in PRICE_RE.finditer(text):
        if m.group(0).lower().strip() not in kp:
            err("unbriefed_offer", f'"{m.group(0)}" announces a price or offer that is not in the brief (compliance rule 7). Remove it.')

    # --- compliance rule 7: changes the brief doesn't back ("we turned it down a notch") ---
    if not brief.key_points or not any(_overlap(kp, text) for kp in brief.key_points):
        for m in re.finditer(brand.CHANGE_CLAIM_RE, tn):
            err("unbacked_change", f'"{m.group(0)}" claims a change the brief doesn\'t list (compliance rule 7). '
                                   "Acknowledge the feedback without saying what changed, or drop it.")
            break
    else:
        for m in re.finditer(brand.CHANGE_CLAIM_RE, tn):
            warn("check_change", f'"{m.group(0)}": make sure this matches the brief\'s key points exactly.')
            break

    # --- key points: the brief says the post must carry them ---
    for kp in brief.key_points:
        if not _carried(kp, text):
            warn("key_point", f'The brief\'s key point "{kp}" is not in the post. Use it, with its numbers '
                              "as digits, exactly as given.")

    # --- compliance rule 8: late-night / loud framing ---
    for p in brand.LATE_NIGHT_PHRASES:
        if _phrase_in(p, tn):
            end = facts["end"] if facts and facts["end"] else "11pm"
            err("late_night", f'"{p}" promotes loud or all-night framing (compliance rule 8). Events end by {end}; say so instead.')

    # --- platform rules ---
    tags = HASHTAG_RE.findall(text)
    lo, hi = spec.hashtags
    if not (lo <= len(tags) <= hi):
        err("hashtag_count", f"{len(tags)} hashtags; {spec.name} posts use {lo} to {hi}.")
    if brief.platform in ("instagram", "tiktok") and "marketmindcoffee" not in [t.lower() for t in tags]:
        err("brand_hashtag", f"{spec.name} posts must include #MarketMindCoffee.")
    if brief.platform == "instagram" and tags:
        first_tag = text.find("#" + tags[0])
        if first_tag != -1 and HASHTAG_RE.sub("", text[first_tag:]).strip(" \n.·|"):
            warn("hashtag_position", "On Instagram, put the hashtags together at the end.")
    emoji = EMOJI_RE.findall(text)
    if len(emoji) > spec.max_emoji:
        err("emoji_count", f"{len(emoji)} emoji; {spec.name} allows at most {spec.max_emoji}.")
    if brief.platform == "instagram" and URL_RE.search(body):
        err("link_in_body", 'Instagram links in the body are not clickable. Say "link in bio" instead.')

    # --- voice: laid-back ---
    if text.count("!") > 1:
        err("exclamation", f'{text.count("!")} exclamation marks; the brand allows one per post at most.')
    caps = [w for w in re.findall(r"\b[A-Z][A-Z&']{2,}\b", body) if w not in CAPS_OK]
    if caps:
        err("all_caps", f"No all-caps words ({', '.join(sorted(set(caps)))}); the voice is laid-back.")

    # --- alt text ---
    if alt_text is not None and brief.platform in ("instagram", "tiktok", "x", "linkedin") and not alt_text.strip():
        warn("alt_text", "Add alt text for the image.")
    return out


def errors(violations: list[RuleViolation]) -> list[RuleViolation]:
    return [v for v in violations if v.severity == "error"]
