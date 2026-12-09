"""Settings for the Customer Researcher, all overridable with environment variables.

Vertex AI authenticates with Application Default Credentials:
    gcloud auth application-default login
    gcloud config set project <your-project>      (or set GOOGLE_CLOUD_PROJECT)
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CORPUS_PATH = DATA_DIR / "research" / "corpus.jsonl"
# Documents people add from the web console (app.py), git-ignored. Searched with the corpus.
UPLOADS_PATH = DATA_DIR / "research" / "uploads.jsonl"
EVENTS_PATH = DATA_DIR / "events.json"
INDEX_DIR = DATA_DIR / "research" / "index"  # built by scripts/build_research_index.py, git-ignored
CACHE_DIR = DATA_DIR / "research" / "cache"  # model-call cache (query embeddings, rerank scores)

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT")  # falls back to the gcloud ADC project
LLM_MODEL = os.getenv("RESEARCH_LLM_MODEL", "gemini-3.5-flash-lite")
LLM_LOCATION = os.getenv("RESEARCH_LLM_LOCATION", "global")
EMBED_MODEL = os.getenv("RESEARCH_EMBED_MODEL", "gemini-embedding-001")  # or text-embedding-005
EMBED_LOCATION = os.getenv("RESEARCH_EMBED_LOCATION", "us-central1")
EMBED_DIM = int(os.getenv("RESEARCH_EMBED_DIM", "768"))

# Reranker: "llm" (Gemini scores each candidate), "vertex" (Vertex AI Ranking API, a hosted
# cross-encoder: needs `gcloud services enable discoveryengine.googleapis.com`), or "none".
RERANKER = os.getenv("RESEARCH_RERANKER", "llm")
VERTEX_RANK_MODEL = os.getenv("RESEARCH_VERTEX_RANK_MODEL", "semantic-ranker-default@latest")

RETRIEVE_K = int(os.getenv("RESEARCH_RETRIEVE_K", "50"))  # per retriever, before fusion
RERANK_K = int(os.getenv("RESEARCH_RERANK_K", "30"))      # fused candidates sent to the reranker
FINAL_K = int(os.getenv("RESEARCH_FINAL_K", "10"))         # chunks the answer is written from
RRF_K = 60
