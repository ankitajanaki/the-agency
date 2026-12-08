"""Gemini calls for the Content Studio, through the Customer Researcher's Vertex AI client
(agency/research/vertex.py: one long-lived google-genai Client, gcloud ADC), with an on-disk
cache under data/content/cache and a retry on rate limits."""

import time

from agency.research import vertex

from . import config


class ContentCache(vertex.DiskCache):
    """The research DiskCache (thread-safe, atomic writes), stored under data/content/cache."""

    def __init__(self, name: str):
        import json
        import threading

        self.path = config.CACHE_DIR / f"{name}.json"
        self.lock = threading.Lock()
        try:
            self.data = json.loads(self.path.read_text()) if self.path.exists() else {}
        except (json.JSONDecodeError, OSError):
            self.data = {}


def generate_json(prompt: str, schema, system: str, *, cache_name: str, temperature: float = 0.0,
                  model: str | None = None, variant: str = ""):
    """Call Gemini with structured output and parse the reply into the pydantic `schema`.
    `variant` goes into the cache key only, so two calls with the same prompt can differ."""
    from google.genai import types

    model = model or config.LLM_MODEL
    cache = ContentCache.get_instance(f"content_{cache_name}") if config.USE_CACHE else None
    key = vertex.DiskCache.key(model, system, prompt, schema.__name__, temperature, variant)
    if cache and (hit := cache.get(key)):
        return schema.model_validate(hit)
    c = vertex.client(config.LLM_LOCATION)
    last = None
    for attempt in range(4):
        try:
            resp = c.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    temperature=temperature,
                    response_mime_type="application/json",
                    response_schema=schema,
                ),
            )
            parsed = resp.parsed if resp.parsed is not None else schema.model_validate_json(resp.text)
            break
        except Exception as e:  # 429 / 503 from Vertex: back off and retry
            last = e
            msg = str(e)
            if attempt == 3 or not any(s in msg for s in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "500")):
                raise
            time.sleep(2 * 2 ** attempt)
    else:
        raise last
    if cache:
        cache.put(key, parsed.model_dump())
    return parsed
