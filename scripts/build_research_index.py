"""Build the Customer Researcher's search index: chunk the corpus and embed every chunk with
Vertex AI. Run once after cloning, and again whenever the corpus changes.

    gcloud auth application-default login
    uv run scripts/generate_research_corpus.py   # only if data/research/corpus.jsonl is missing
    uv run scripts/build_research_index.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agency.research import config  # noqa: E402
from agency.research.search import ResearchIndex  # noqa: E402

if __name__ == "__main__":
    t = time.time()
    index = ResearchIndex.build()
    print(f"Indexed {len(index.chunks)} chunks with {config.EMBED_MODEL} in {time.time() - t:.1f}s "
          f"-> {config.INDEX_DIR.relative_to(config.ROOT)}")
