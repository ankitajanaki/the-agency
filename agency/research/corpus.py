"""Load the research corpus and split it into chunks.

Interviews are chunked by speaker turn: each interviewer question plus the answer that follows
is one chunk, so a quote stays next to the question that prompted it. Surveys and reviews are
short, so each is one chunk. Every chunk keeps its document's metadata.
"""

import json
import re
from dataclasses import dataclass, field

from .config import CORPUS_PATH, UPLOADS_PATH

META_FIELDS = ("doc_id", "doc_type", "date", "city", "neighborhood", "event_id", "campaign_id", "title", "rating")


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    meta: dict = field(default_factory=dict)

    @property
    def index_text(self) -> str:
        """What gets indexed: a short header (type, title, date) then the text."""
        m = self.meta
        return f"[{m['doc_type']} | {m['title']} | {m['date']}]\n{self.text}"


def load_documents(path=CORPUS_PATH) -> list[dict]:
    """The corpus, followed by any documents uploaded from the web console (only for the default
    path, so evals that pass their own corpus path aren't affected)."""
    paths = [path] + ([UPLOADS_PATH] if path == CORPUS_PATH and UPLOADS_PATH.exists() else [])
    docs = []
    for p in paths:
        with open(p) as f:
            docs += [json.loads(line) for line in f if line.strip()]
    return docs


def split_interview(text: str) -> list[str]:
    """Split on each 'Interviewer:' line; each piece is one question plus its answer."""
    pieces = re.split(r"\n(?=Interviewer:)", text)
    return [p.strip() for p in pieces if p.strip()]


def chunk_documents(docs: list[dict]) -> list[Chunk]:
    chunks = []
    for doc in docs:
        meta = {k: doc.get(k) for k in META_FIELDS}
        if doc["doc_type"] == "interview":
            for i, piece in enumerate(split_interview(doc["text"])):
                chunks.append(Chunk(f"{doc['doc_id']}#{i}", doc["doc_id"], piece, meta))
        else:
            chunks.append(Chunk(f"{doc['doc_id']}#0", doc["doc_id"], doc["text"], meta))
    return chunks
