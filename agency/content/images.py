"""The picture that goes with a draft, made for that draft.

    make(run, draft, photo=None, note="") -> (jpeg bytes, alt text)

1. Art direction: Gemini reads the brand docs, the client's look (data/ui.json "brand"), the
   request and the finished post, and writes a scene, a short headline and alt text.
2. Picture: the image model draws the scene. If the person picked a photo, it is the base instead:
   the model keeps the people and the place and only plays with the styling around them.
3. Type: the headline, date, host and logo are set here in code, not by the model, so a date or a
   name can't come out misspelled. They are the ones the request gives, or else the listed event's
   (agency/content/details.py).

With a photo, a failed image call still gives a picture: the type goes on the original photo.
"""

import io
import json
import threading
import time
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from . import brand, config, details, llm, rules
from .schema import ContentResponse, Draft

ASPECT = {"instagram": "1:1", "tiktok": "9:16", "x": "16:9", "linkedin": "16:9"}
SIZE = {"1:1": (1080, 1080), "9:16": (1080, 1920), "16:9": (1600, 900)}
_slots = threading.Semaphore(1)
LAYOUTS = ("fade", "card", "banner")   # how the type sits on the picture; drafts take turns


class _Art(BaseModel):
    scene: str = Field(description="What the picture shows, two to four sentences: subject, setting, light, mood, "
                                   "medium (photo, illustration, collage...). With a photo, what styling to add to it")
    headline: str = Field(description="Two to five words to set in large type on the picture")
    alt_text: str = Field(description="Alt text for the finished picture, at most 120 characters")


@lru_cache(maxsize=1)
def look() -> dict:
    ui = json.loads((config.DATA_DIR / "ui.json").read_text())
    return {"client": ui.get("client", ""), "tagline": ui.get("tagline", ""), **ui.get("brand", {})}


def _color(name: str, default: str) -> str:
    return look().get("colors", {}).get(name, default)


# --- 1. art direction ---

ART_SYSTEM = """You are the art director for {client} ({tagline}). Plan one picture for a social post.
Follow the brand documents below; their tone and their rules apply to pictures too (for example no
alcohol unless the event serves it, no crowd-shaming, no loud or all-night scenes, no competitors).

{docs}

- Show what this post and this request are about, not a generic stock scene. Do what the request
  says about how the picture should look.
- Every draft in a set needs a clearly different picture: follow this draft's angle.
- Brand colors to build the palette around: {colors}.
- Don't show a real, named person's face: hosts are credited in type, not drawn.
- The headline follows the brand voice: sentence case, no hype, no exclamation mark, no hashtag, no
  emoji, and no date, time or price (the date is added separately).
- Never put words, signs or logos in the scene; type is added afterwards."""


def _art(run: ContentResponse, draft: Draft, text: str, photo_note: str | None, note: str) -> _Art:
    f = brand.event_facts(run.brief.event_id)
    parts = [f"Original request: {run.brief.request or run.brief.goal}",
             f"Platform: {run.brief.platform}, picture shape {ASPECT[run.brief.platform]}",
             f"Draft {draft.draft_id} of {len(run.drafts)}. Angle: {draft.angle}",
             f"The post:\n{text}"]
    others = [f"- {d.angle}" for d in run.drafts if d.draft_id != draft.draft_id]
    if others:
        parts.append("The other drafts' angles (don't picture these):\n" + "\n".join(others))
    if f:
        parts.append(f"Event: {f['name']} ({f['series']}), {f['date_display']}, {f['start']} to {f['end']}. "
                     f"{f['host_role']}: {f['host_name']}. "
                     + ("Serves alcohol." if run.brief.serves_alcohol else "No alcohol."))
    if photo_note is not None:
        parts.append("The person supplied a photo, attached to the post. It stays the picture: the people, place and "
                     f"objects don't change. For the scene, don't describe a setting or a new picture: list only two or "
                     f"three small doodles to add around it, fitting this draft's angle. Photo: {photo_note or 'no description'}")
    if note:
        parts.append(f"The person asked for this change to the picture: {note}")
    colors = ", ".join(f"{k} {v}" for k, v in look().get("colors", {}).items())
    art = llm.generate_json("\n\n".join(parts), _Art,
                            ART_SYSTEM.format(client=look()["client"], tagline=look()["tagline"],
                                              docs=brand.brand_docs_text(), colors=colors),
                            cache_name="art", temperature=0.9, variant=str(time.time_ns()))
    h = art.headline.strip().rstrip(".!")
    low = brand.norm(h)
    banned = [*brand.BANNED_PHRASES, *brand.AVOID_WORDS, *brand.LATE_NIGHT_PHRASES, *map(str.lower, brand.competitors())]
    if not run.brief.serves_alcohol:
        banned += brand.ALCOHOL_WORDS
    # PRICE_RE reads any "free ..." and "%" as an offer, which a headline may not make up.
    if not h or len(h) > 40 or rules.PRICE_RE.search(h) or any(rules._phrase_in(b, low) for b in banned):
        h = f["series"] if f and f["series"] else look()["client"]
    art.headline = h[:1].upper() + h[1:]
    return art


# --- 2. the picture ---

def _draw(run: ContentResponse, art: _Art, layout: str, photo, note: str):
    """The image model's picture as a PIL image. `photo` is a PIL image, or None."""
    from google.genai import types
    from PIL import Image

    from agency.research import vertex

    aspect = ASPECT[run.brief.platform]
    calm = "lower third" if layout != "banner" else "upper third"
    colors = ", ".join(look().get("colors", {}).values())
    rules_txt = (f"No text, letters, numbers, signs, captions, camera settings, watermarks or logos anywhere. The scene fills the whole "
                 f"frame, edge to edge: no bands, borders, boxes, panels, cards or blank areas. In the {calm} show only quiet "
                 f"background that belongs to the scene (a tabletop, pavement, a soft-focus wall), because type goes over it. No real brands, artists, celebrities, "
                 f"album covers or artworks: sleeves and packaging are plain. Keep faces and the main subject out of it. Brand palette: {colors}.")
    if photo is not None:
        prompt = (f"Edit the attached picture into shape {aspect}. Its main subject stays the main subject, large, in "
                  f"the same style, and looks exactly the same, as do any people, faces and objects; extend the "
                  f"background naturally if the shape needs it. Never replace it with another scene or another style. "
                  f"Only add a few playful touches around it, such as hand-drawn line doodles, not abstract shapes. "
                  f"Ideas for those touches (leave out anything that would change the picture itself): {art.scene}\n{rules_txt}")
    else:
        prompt = f"A picture, shape {aspect}. {art.scene}\n{rules_txt}"
    if note:
        prompt += f"\nThe client asked for: {note}"
    contents = [prompt]
    if photo is not None:
        buf = io.BytesIO()
        photo.save(buf, "JPEG", quality=92)
        contents.insert(0, types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"))
    c = vertex.client(config.IMAGE_LOCATION)
    tries = 6
    for attempt in range(tries):
        # The image quota is small: one at a time, and every other try goes to the fallback model.
        model = config.IMAGE_FALLBACK_MODEL if attempt % 2 else config.IMAGE_MODEL
        try:
            with _slots:
                resp = c.models.generate_content(
                    model=model, contents=contents,
                    config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"],
                                                       image_config=types.ImageConfig(aspect_ratio=aspect)))
            for cand in resp.candidates or []:
                for p in (cand.content.parts if cand.content else None) or []:
                    if p.inline_data and p.inline_data.data:
                        return Image.open(io.BytesIO(p.inline_data.data)).convert("RGB")
            reason = resp.candidates[0].finish_reason if resp.candidates else "blocked"
            raise RuntimeError(f"The image model returned no picture ({reason}).")
        except Exception as e:
            if attempt == tries - 1 or not any(s in str(e) for s in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE")):
                raise
            time.sleep(8 + 6 * attempt)


# --- 3. type and logo ---

# (file, face index for bold, face index for regular); the first one on this machine is used.
_FONTS = [("/System/Library/Fonts/Avenir Next.ttc", 0, 5), ("/System/Library/Fonts/HelveticaNeue.ttc", 1, 0)]
_FONT_FILES = [("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
               ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/segoeui.ttf")]


def _font(size: int, bold: bool = True):
    from PIL import ImageFont

    for path, b, r in _FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, size, index=b if bold else r)
    for b, r in _FONT_FILES:
        if Path(b if bold else r).exists():
            return ImageFont.truetype(b if bold else r, size)
    return ImageFont.load_default(size)


def _wrap(text: str, font, width: int) -> list[str]:
    lines = [""]
    for w in text.split():
        trial = f"{lines[-1]} {w}".strip()
        if font.getlength(trial) <= width or not lines[-1]:
            lines[-1] = trial
        else:
            lines.append(w)
    return lines


def _fit(text: str, width: int, size: int, max_lines: int = 2):
    """The largest bold type, from `size` down, that sets the text in max_lines."""
    while True:
        font = _font(size)
        lines = _wrap(text, font, width)
        if size < 24 or (len(lines) <= max_lines and all(font.getlength(x) <= width for x in lines)):
            return font, lines
        size = int(size * 0.92)


def _logo(height: int):
    """The client's logo: the file named by "logo" in data/ui.json's brand block (relative to data/),
    or the client's name set on a pill with a drawn cup for a coffee client."""
    from PIL import Image, ImageDraw

    name = look().get("logo")
    if name and (config.DATA_DIR / name).exists():
        im = Image.open(config.DATA_DIR / name).convert("RGBA")
        return im.resize((round(im.width * height / im.height), height), Image.LANCZOS)
    s = 3   # drawn large, then scaled down, for smooth edges
    h, font = height * s, _font(int(height * s * 0.42))
    text = look()["client"]
    coffee = look().get("industry") == "coffee"
    left = int(h * (0.95 if coffee else 0.45))
    w = left + int(font.getlength(text)) + int(h * 0.45)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=_color("cream", "#f6ece1"))
    if coffee:
        p, k = _color("primary", "#7b4a2d"), _color("dark", "#3b2418")
        d.ellipse((h * .12, h * .12, h * .88, h * .88), fill=p)
        c = _color("cream", "#f6ece1")
        d.rounded_rectangle((h * .30, h * .44, h * .60, h * .68), h // 14, fill=c)
        d.ellipse((h * .55, h * .47, h * .71, h * .62), outline=c, width=max(2, h // 28))
        for x in (.38, .50):
            d.line((h * x, h * .28, h * x, h * .38), fill=c, width=max(2, h // 26))
        d.text((left, h / 2), text, font=font, fill=k, anchor="lm")
    else:
        d.text((left, h / 2), text, font=font, fill=_color("dark", "#16182b"), anchor="lm")
    return im.resize((w // s, height), Image.LANCZOS)


def _compose(im, run: ContentResponse, headline: str, layout: str) -> bytes:
    """Set the headline, the event's date and host, and the logo on the picture."""
    from PIL import Image, ImageDraw, ImageOps

    W, H = size = SIZE[ASPECT[run.brief.platform]]
    tall, unit = H > W, 1080
    im = ImageOps.fit(im, size, Image.LANCZOS).convert("RGBA")
    # When, where and who, wrapped between items below. A recap shows its date without a start time.
    e = run.brief.details
    info = []
    if e:
        when = ", ".join(x for x in (e.date_display, "" if e.past else e.time) if x)
        info = [x for x in (when, e.place, f"with {e.host}" if e.host else "") if x]
    cream, dark, primary, accent = (_color("cream", "#f6ece1"), _color("dark", "#3b2418"),
                                    _color("primary", "#7b4a2d"), _color("accent", "#d9a066"))
    m = int(unit * 0.065)
    # TikTok lays its buttons and caption over the bottom half, so a tall picture has its type on top.
    foot, top = m, int(H * 0.08) if tall else m
    inner = int(m * 0.8)
    width = W - 2 * m - (2 * inner if layout == "card" else 0)
    head, lines = _fit(headline, width, int(unit * 0.092))
    sub = _font(int(unit * (0.056 if tall else 0.044)))
    rows = []
    for x in info:   # share a row where two items fit
        joined = f"{rows[-1]}  ·  {x}" if rows else ""
        if joined and sub.getlength(joined) <= width:
            rows[-1] = joined
        else:
            rows += _wrap(x, sub, width)
    info = rows
    lh, sh = int(head.size * 1.12), int(sub.size * 1.4)
    block = lh * len(lines) + sh * len(info)
    logo = _logo(int(unit * 0.09))

    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rgb = tuple(int(dark.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))

    def shade(y0, y1, fade, up):   # the dark brand color behind the type, fading into the picture
        for y in range(H):
            away = max(0, y0 - y if up else y - y1) / fade   # 0 behind the type, 1 where the fade ends
            if away < 1:
                d.line((0, y, W, y), fill=(*rgb, int(185 * (1 - away) ** 1.3)))

    if layout == "card":
        ch = block + 2 * inner
        y = H - m - ch
        d.rounded_rectangle((m, y, W - m, y + ch), int(m * 0.45), fill=cream)
        d.rounded_rectangle((m, y, m + int(m * 0.22), y + ch), int(m * 0.11), fill=primary)
        x, y, ink, ink2, logo_at = m + inner, y + inner, dark, primary, (m, m)
    elif layout == "banner":
        y = top + logo.height + int(m * 0.6)
        shade(0, y + block, int(H * (0.12 if tall else 0.2)), up=False)
        x, ink, ink2, logo_at = m, cream, accent, (m, top)
    else:
        y = H - foot - block
        shade(y, H, int(H * 0.2), up=True)
        x, ink, ink2, logo_at = m, cream, accent, (m, top)
    for line in lines:
        d.text((x, y + lh / 2), line, font=head, fill=ink, anchor="lm")
        y += lh
    for line in info:
        d.text((x, y + sh / 2), line, font=sub, fill=ink2, anchor="lm")
        y += sh
    im.alpha_composite(layer)
    im.alpha_composite(logo, logo_at)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


# --- the whole thing ---

def make(run: ContentResponse, draft: Draft, *, text: str | None = None, photo: dict | None = None,
         note: str = "") -> tuple[bytes, str]:
    """photo: {"path": Path, "description": str}, the inspiration picture, if any. note: what the
    person wants changed when they ask for another version. Returns the JPEG and its alt text."""
    from PIL import Image, ImageOps

    base = None
    if photo:
        base = ImageOps.exif_transpose(Image.open(photo["path"])).convert("RGB")
        base.thumbnail((2048, 2048))
    if ASPECT[run.brief.platform] == "9:16":
        layouts = ("banner",)            # TikTok puts the caption over the bottom of the picture
    elif base:
        layouts = ("fade",)              # a banner falls on faces and a card hides too much of a photo
    elif ASPECT[run.brief.platform] == "16:9":
        layouts = ("fade", "banner")     # a card fills half of a wide picture
    else:
        layouts = LAYOUTS
    layout = layouts[(draft.draft_id - 1) % len(layouts)]
    if note or run.brief.details is None:
        # An older run, or a change that may name a time or place ("say it's at 9am").
        b = run.brief
        d, _, _ = details.resolve(f"{b.request or b.goal}\n{note}", b)
        run = run.model_copy(update={"brief": b.model_copy(update={"details": d or b.details})})
    art = _art(run, draft, text or draft.text, photo.get("description", "") if photo else None, note)
    try:
        im = _draw(run, art, layout, base, note)
    except Exception:
        if base is None:
            raise
        im = base
    return _compose(im, run, art.headline, layout), art.alt_text.strip()


_lock = threading.Lock()


def save(run_id: str, draft_id: int, data: bytes, alt: str) -> tuple[str, str]:
    """Store the picture and note it on the draft in the run file. Returns (file name, alt text)."""
    import os
    import uuid

    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{run_id}-{draft_id}-{uuid.uuid4().hex[:6]}.jpg"
    (config.IMAGES_DIR / name).write_bytes(data)
    path = config.RUNS_DIR / f"{run_id}.json"
    with _lock:   # a run's drafts get their pictures at the same time
        run = ContentResponse.model_validate_json(path.read_text())
        d = next(d for d in run.drafts if d.draft_id == draft_id)
        d.image, d.alt_text = name, alt or d.alt_text
        tmp = path.with_suffix(".tmp")
        tmp.write_text(run.model_dump_json(indent=2))
        os.replace(tmp, path)
        return name, d.alt_text
