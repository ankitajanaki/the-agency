"""Gemini calls for the Content Studio, through the Customer Researcher's Vertex AI client
(agency/research/vertex.py: one long-lived google-genai Client, gcloud ADC), with an on-disk
cache under data/content/cache and a retry on rate limits."""

import time

from agency.research import vertex

from . import config


class ContentCache(vertex.DiskCache):
    """The research DiskCache (thread-safe, atomic writes), stored under data/content/cache."""

    cache_dir = config.CACHE_DIR


def generate_json(prompt: str, schema, system: str, *, cache_name: str, temperature: float = 0.0,
                  model: str | None = None, variant: str = ""):
    """Call Gemini with structured output and parse the reply into the pydantic `schema`.
    `variant` goes into the cache key only, so two calls with the same prompt can differ."""
    model = model or config.LLM_MODEL
    cache = ContentCache.get_instance(f"content_{cache_name}") if config.USE_CACHE else None
    key = vertex.DiskCache.key(model, system, prompt, schema.__name__, temperature, variant)
    if cache and (hit := cache.get(key)):
        return schema.model_validate(hit)
    for attempt in range(4):
        try:
            parsed = vertex.call_json(prompt, schema, system, model=model, location=config.LLM_LOCATION,
                                      temperature=temperature)
            break
        except Exception as e:  # 429 / 503 from Vertex: back off and retry
            if attempt == 3 or not any(s in str(e) for s in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "500")):
                raise
            time.sleep(2 * 2 ** attempt)
    if cache:
        cache.put(key, parsed.model_dump())
    return parsed
