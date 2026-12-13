"""Vertex AI calls (embeddings, Gemini, Ranking API) through Application Default Credentials,
with a small on-disk cache so eval reruns don't pay for the same call twice."""

import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from . import config

_cache_lock = threading.Lock()


class DiskCache:
    """A JSON dict on disk, keyed by a hash of the request. Thread-safe: one shared instance per
    name (use DiskCache.get_instance), writes are atomic (temp file, then rename), and an
    unreadable cache file is treated as empty instead of crashing."""

    cache_dir = config.CACHE_DIR
    _instances: dict = {}

    def __init__(self, name: str):
        self.path = self.cache_dir / f"{name}.json"
        self.lock = threading.Lock()
        try:
            self.data = json.loads(self.path.read_text()) if self.path.exists() else {}
        except (json.JSONDecodeError, OSError):
            self.data = {}  # half-written or corrupt: start fresh, it's only a cache

    @classmethod
    def get_instance(cls, name: str) -> "DiskCache":
        with _cache_lock:
            if name not in cls._instances:
                cls._instances[name] = cls(name)
            return cls._instances[name]

    @staticmethod
    def key(*parts) -> str:
        return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:24]

    def get(self, key):
        with self.lock:
            return self.data.get(key)

    def put(self, key, value):
        with self.lock:
            self.data[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(self.data))
            os.replace(tmp, self.path)


@lru_cache(maxsize=1)
def project() -> str:
    if config.PROJECT:
        return config.PROJECT
    import google.auth

    _, proj = google.auth.default()
    if not proj:
        raise RuntimeError("No Google Cloud project. Set GOOGLE_CLOUD_PROJECT or run `gcloud config set project <id>`.")
    return proj


_clients = {}
_client_lock = threading.Lock()


def client(location: str):
    """One long-lived genai Client per location. Created under a lock and kept in a module-level
    dict: a Client that gets garbage-collected closes its HTTP connection, and any request still
    using it fails with "Cannot send a request, as the client has been closed"."""
    from google import genai

    with _client_lock:
        if location not in _clients:
            _clients[location] = genai.Client(vertexai=True, project=project(), location=location)
        return _clients[location]


# --- Embeddings ---

def embed(texts: list[str], task_type: str, batch_size: int = 50) -> list[list[float]]:
    """Embed texts with the Vertex embedding model. task_type: RETRIEVAL_DOCUMENT or RETRIEVAL_QUERY."""
    from google.genai import types

    cache = DiskCache.get_instance("query_embeddings")
    use_cache = task_type == "RETRIEVAL_QUERY"  # documents are cached in the index itself
    out: list[list[float] | None] = [None] * len(texts)
    todo = []
    for i, t in enumerate(texts):
        hit = cache.get(DiskCache.key(config.EMBED_MODEL, config.EMBED_DIM, task_type, t)) if use_cache else None
        if hit:
            out[i] = hit
        else:
            todo.append(i)
    # gemini-embedding-* models take one text per request on Vertex; text-embedding-* take batches.
    if config.EMBED_MODEL.startswith("gemini-embedding"):
        batch_size = 1
    batches = [todo[s:s + batch_size] for s in range(0, len(todo), batch_size)]

    c = client(config.EMBED_LOCATION)  # create once, before the threads start, and hold a reference

    def run(idx):
        resp = c.models.embed_content(
            model=config.EMBED_MODEL,
            contents=[texts[i] for i in idx],
            config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=config.EMBED_DIM),
        )
        return idx, [list(e.values) for e in resp.embeddings]

    with ThreadPoolExecutor(max_workers=8) as ex:
        for idx, vecs in ex.map(run, batches):
            for i, v in zip(idx, vecs):
                out[i] = v
                if use_cache:
                    cache.put(DiskCache.key(config.EMBED_MODEL, config.EMBED_DIM, task_type, texts[i]), v)
    return out


# --- Gemini, structured output ---

def call_json(prompt: str, schema, system: str | None, *, model: str, location: str, temperature: float = 0.0):
    """One Gemini call with structured output, parsed into the pydantic `schema`."""
    from google.genai import types

    resp = client(location).models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=schema,
        ),
    )
    return resp.parsed if resp.parsed is not None else schema.model_validate_json(resp.text)


def generate_json(prompt: str, schema, system: str | None = None, cache_name: str | None = None):
    """call_json with the researcher's model, cached on disk when given a cache_name."""
    cache = DiskCache.get_instance(cache_name) if cache_name else None
    key = DiskCache.key(config.LLM_MODEL, system, prompt, schema.__name__)
    if cache and (hit := cache.get(key)):
        return schema.model_validate(hit)
    parsed = call_json(prompt, schema, system, model=config.LLM_MODEL, location=config.LLM_LOCATION)
    if cache:
        cache.put(key, parsed.model_dump())
    return parsed


# --- Vertex AI Ranking API (hosted cross-encoder) ---

def vertex_rank(query: str, records: list[dict], top_n: int) -> dict[str, float]:
    """records: [{'id': ..., 'content': ...}]. Returns {id: score}."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    cache = DiskCache.get_instance("vertex_rank")
    key = DiskCache.key(config.VERTEX_RANK_MODEL, query, records, top_n)
    if hit := cache.get(key):
        return hit
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    session = AuthorizedSession(creds)
    url = (f"https://discoveryengine.googleapis.com/v1/projects/{project()}/locations/global/"
           "rankingConfigs/default_ranking_config:rank")
    resp = session.post(url, headers={"X-Goog-User-Project": project()}, json={
        "model": config.VERTEX_RANK_MODEL, "query": query, "records": records,
        "topN": top_n, "ignoreRecordDetailsInResponse": True,
    }, timeout=60)
    resp.raise_for_status()
    scores = {r["id"]: float(r.get("score", 0.0)) for r in resp.json().get("records", [])}
    cache.put(key, scores)
    return scores
