"""Hybrid search over the research corpus: BM25 + vectors, fused with reciprocal rank fusion,
then reranked. Metadata filters are applied before retrieval, so every mode respects them.

Modes (the four eval variants):
    bm25           keyword only
    vector         embeddings only
    hybrid         BM25 + vector, merged with RRF
    hybrid_rerank  hybrid, then the top RERANK_K reranked, keep the best

The vector index is exact (brute-force cosine) over a few hundred chunks, stored as a flat
float32 file. At this size that's faster and simpler than a vector database; swapping in Chroma
or LanceDB only means replacing `_vector_scores`.
"""

import hashlib
import json
import math
from array import array
from dataclasses import dataclass, field
from operator import mul

from pydantic import BaseModel

from . import config, vertex
from .bm25 import BM25
from .corpus import Chunk, chunk_documents, load_documents
from .schema import Filters

MODES = ("bm25", "vector", "hybrid", "hybrid_rerank")


@dataclass
class Hit:
    chunk: Chunk
    score: float
    ranks: dict = field(default_factory=dict)  # e.g. {"bm25": 3, "vector": 1, "rerank": 0}


class _Score(BaseModel):
    id: str
    score: float


class _RerankOut(BaseModel):
    scores: list[_Score]


RERANK_SYSTEM = """You are a search relevance judge for a coffee shop's customer research.
Given a question and numbered passages from interviews, surveys and reviews, rate how well each
passage helps answer the question, from 0 (unrelated) to 10 (directly answers it). A passage that
only shares words with the question but is about something else scores low. Rate every passage."""


def _corpus_hash(chunks: list[Chunk]) -> str:
    h = hashlib.sha256()
    for c in chunks:
        h.update(c.chunk_id.encode() + b"\0" + c.index_text.encode())
    return h.hexdigest()[:16]


class ResearchIndex:
    def __init__(self, chunks: list[Chunk], vectors: list[list[float]] | None):
        self.chunks = chunks
        self.bm25 = BM25([c.index_text for c in chunks])
        self.vectors = None
        if vectors is not None:
            self.vectors = [self._normalize(v) for v in vectors]

    # --- building and loading ---

    @staticmethod
    def _normalize(v):
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return array("f", (x / n for x in v))

    @classmethod
    def build(cls, embed_fn=None) -> "ResearchIndex":
        """Chunk the corpus, embed every chunk, and save the vectors to INDEX_DIR."""
        embed_fn = embed_fn or (lambda texts: vertex.embed(texts, "RETRIEVAL_DOCUMENT"))
        chunks = chunk_documents(load_documents())
        vectors = embed_fn([c.index_text for c in chunks])
        config.INDEX_DIR.mkdir(parents=True, exist_ok=True)
        flat = array("f")
        for v in vectors:
            flat.extend(v)
        (config.INDEX_DIR / "vectors.f32").write_bytes(flat.tobytes())
        (config.INDEX_DIR / "meta.json").write_text(json.dumps({
            "corpus_hash": _corpus_hash(chunks), "model": config.EMBED_MODEL, "dim": len(vectors[0]),
            "chunk_ids": [c.chunk_id for c in chunks],
        }))
        return cls(chunks, vectors)

    @classmethod
    def load(cls, require_vectors: bool = True) -> "ResearchIndex":
        chunks = chunk_documents(load_documents())
        meta_path = config.INDEX_DIR / "meta.json"
        if not meta_path.exists():
            if require_vectors:
                raise FileNotFoundError("No research index. Run `uv run scripts/build_research_index.py` first.")
            return cls(chunks, None)
        meta = json.loads(meta_path.read_text())
        if meta["corpus_hash"] != _corpus_hash(chunks) or meta["model"] != config.EMBED_MODEL:
            raise RuntimeError("The research index is stale (corpus or embedding model changed). "
                               "Rerun `uv run scripts/build_research_index.py`.")
        flat = array("f")
        flat.frombytes((config.INDEX_DIR / "vectors.f32").read_bytes())
        dim = meta["dim"]
        vectors = [flat[i * dim:(i + 1) * dim] for i in range(len(chunks))]
        return cls(chunks, vectors)

    # --- filters ---

    def allowed(self, filters: Filters | None) -> list[int] | None:
        if filters is None:
            return None
        f = filters
        out = []
        for i, c in enumerate(self.chunks):
            m = c.meta
            if f.event_id and m["event_id"] not in f.event_id:
                continue
            if f.campaign_id and m["campaign_id"] not in f.campaign_id:
                continue
            if f.doc_type and m["doc_type"] not in f.doc_type:
                continue
            if f.date_from and m["date"] < f.date_from:
                continue
            if f.date_to and m["date"] > f.date_to:
                continue
            if f.min_rating is not None and (m["rating"] is None or m["rating"] < f.min_rating):
                continue
            if f.max_rating is not None and (m["rating"] is None or m["rating"] > f.max_rating):
                continue
            out.append(i)
        return out

    # --- retrievers ---

    def _bm25_ranked(self, query, allowed, k):
        scores = self.bm25.scores(query, allowed)
        return sorted(scores.items(), key=lambda kv: -kv[1])[:k]

    def _vector_scores(self, query, allowed, k):
        if self.vectors is None:
            raise RuntimeError("Vector search needs the index. Run `uv run scripts/build_research_index.py`.")
        q = self._normalize(vertex.embed([query], "RETRIEVAL_QUERY")[0])
        ids = allowed if allowed is not None else range(len(self.chunks))
        scored = [(i, sum(map(mul, q, self.vectors[i]))) for i in ids]
        return sorted(scored, key=lambda kv: -kv[1])[:k]

    def _rrf(self, ranked_lists: dict[str, list[tuple[int, float]]]) -> list[tuple[int, float, dict]]:
        fused, ranks = {}, {}
        for name, ranked in ranked_lists.items():
            for r, (i, _) in enumerate(ranked):
                fused[i] = fused.get(i, 0.0) + 1.0 / (config.RRF_K + r + 1)
                ranks.setdefault(i, {})[name] = r
        return sorted(((i, s, ranks[i]) for i, s in fused.items()), key=lambda x: -x[1])

    def _rerank(self, query, candidates: list[tuple[int, float, dict]]) -> list[tuple[int, float, dict]]:
        cands = candidates[:config.RERANK_K]
        if not cands or config.RERANKER == "none":
            return candidates
        if config.RERANKER == "vertex":
            records = [{"id": str(i), "content": self.chunks[i].index_text[:2000]} for i, _, _ in cands]
            scores = {int(k): v for k, v in vertex.vertex_rank(query, records, top_n=len(records)).items()}
        else:
            passages = "\n\n".join(f"[p{n}] {self.chunks[i].index_text[:700]}" for n, (i, _, _) in enumerate(cands))
            prompt = f"Question: {query}\n\nPassages:\n{passages}\n\nReturn a score for every passage id (p0, p1, ...)."
            out = vertex.generate_json(prompt, _RerankOut, system=RERANK_SYSTEM, cache_name="llm_rerank")
            by_pid = {s.id.strip("[] ").lower(): s.score for s in out.scores}
            scores = {i: by_pid.get(f"p{n}", 0.0) for n, (i, _, _) in enumerate(cands)}
        # Sort by reranker score; the fused score only breaks ties.
        reranked = sorted(cands, key=lambda x: (-scores.get(x[0], 0.0), -x[1]))
        out = []
        for r, (i, s, ranks) in enumerate(reranked):
            out.append((i, scores.get(i, 0.0), {**ranks, "rerank": r}))
        return out

    # --- public ---

    def search(self, query: str, filters: Filters | None = None, mode: str = "hybrid_rerank", k: int = 8) -> list[Hit]:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        allowed = self.allowed(filters)
        if allowed == []:
            return []
        n = config.RETRIEVE_K
        if mode == "bm25":
            res = [(i, s, {"bm25": r}) for r, (i, s) in enumerate(self._bm25_ranked(query, allowed, n))]
        elif mode == "vector":
            res = [(i, s, {"vector": r}) for r, (i, s) in enumerate(self._vector_scores(query, allowed, n))]
        else:
            res = self._rrf({"bm25": self._bm25_ranked(query, allowed, n),
                             "vector": self._vector_scores(query, allowed, n)})
            if mode == "hybrid_rerank":
                res = self._rerank(query, res)
        return [Hit(self.chunks[i], s, ranks) for i, s, ranks in res[:k]]

    def search_docs(self, query: str, filters: Filters | None = None, mode: str = "hybrid_rerank", k: int = 5) -> list[str]:
        """Doc ids in rank order (best chunk per doc), for document-level evaluation."""
        hits = self.search(query, filters, mode, k=max(config.RERANK_K, 50))
        seen = []
        for h in hits:
            if h.chunk.doc_id not in seen:
                seen.append(h.chunk.doc_id)
            if len(seen) == k:
                break
        return seen
