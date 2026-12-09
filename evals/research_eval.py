"""Retrieval eval for the Customer Researcher: recall@5 and MRR for four variants.

    uv run evals/research_eval.py                     # all four modes
    uv run evals/research_eval.py --modes bm25 hybrid # a subset
    uv run evals/research_eval.py --note "added reranker prompt v2"

Metrics are document-level (a chunk hit counts for its document):
  recall@5 = |relevant ∩ top 5| / min(|relevant|, 5)   (so theme questions with many relevant docs can still reach 1.0)
  MRR      = 1 / rank of the first relevant document in the top 10, else 0

Writes evals/results/research_retrieval.md (the table) and research_retrieval.json (per question),
and appends one row per run to evals/results/research_changelog.md.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency.research import config  # noqa: E402
from agency.research.schema import Filters  # noqa: E402
from agency.research.search import MODES, ResearchIndex  # noqa: E402

GOLD = ROOT / "evals" / "research_gold.jsonl"
RESULTS = ROOT / "evals" / "results"
LABELS = {"bm25": "BM25 only", "vector": "Vector only", "hybrid": "Hybrid (RRF)", "hybrid_rerank": "Hybrid + rerank"}


def score(ranked, relevant, k=5):
    rel = set(relevant)
    recall = len(rel & set(ranked[:k])) / min(len(rel), k)
    mrr = next((1 / (r + 1) for r, d in enumerate(ranked[:10]) if d in rel), 0.0)
    return recall, mrr


def run(index, gold, mode, workers):
    def one(g):
        f = Filters(**g["filters"]) if g["filters"] else None
        ranked = index.search_docs(g["question"], f, mode=mode, k=10)
        r, m = score(ranked, g["relevant_doc_ids"])
        return {"qid": g["qid"], "category": g["category"], "recall@5": r, "mrr": m, "top5": ranked[:5]}
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, gold))


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--modes", nargs="*", default=list(MODES), choices=MODES)
    p.add_argument("--note", default="", help="what changed since the last run, for the change log")
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()

    gold = [json.loads(l) for l in open(GOLD)]
    index = ResearchIndex.load(require_vectors=a.modes != ["bm25"])
    cats = sorted({g["category"] for g in gold})
    rows, per_q = [], {}
    for mode in a.modes:
        t = time.time()
        res = run(index, gold, mode, a.workers)
        per_q[mode] = res
        row = {"mode": mode, "recall@5": mean([r["recall@5"] for r in res]), "mrr": mean([r["mrr"] for r in res]),
               "secs": time.time() - t}
        for c in cats:
            row[c] = mean([r["recall@5"] for r in res if r["category"] == c])
        rows.append(row)
        print(f"{LABELS[mode]:<16} recall@5={row['recall@5']:.3f}  MRR={row['mrr']:.3f}  ({row['secs']:.0f}s)")

    reranker = config.RERANKER if "hybrid_rerank" in a.modes else "-"
    header = f"| Variant | recall@5 | MRR | " + " | ".join(f"recall@5 {c}" for c in cats) + " |"
    # Built outside the f-string below: reusing ' quotes inside a nested f-string needs Python 3.12+.
    per_cat = ", ".join(f"{c}: {sum(g['category'] == c for g in gold)}" for c in cats)
    lines = [
        "# Customer Researcher: retrieval eval", "",
        f"Run {datetime.now():%Y-%m-%d %H:%M} · {len(gold)} questions ({per_cat})",
        f"Embeddings: {config.EMBED_MODEL} ({config.EMBED_DIM}d) · Reranker: {reranker} "
        f"(top {config.RERANK_K} fused chunks) · LLM: {config.LLM_MODEL}", "",
        header, "|" + "---|" * (3 + len(cats)),
    ]
    best = max(rows, key=lambda r: (r["recall@5"], r["mrr"]))["mode"]
    for r in rows:
        name = f"**{LABELS[r['mode']]}**" if r["mode"] == best else LABELS[r["mode"]]
        lines.append(f"| {name} | {r['recall@5']:.3f} | {r['mrr']:.3f} | " + " | ".join(f"{r[c]:.3f}" for c in cats) + " |")
    lines += ["", "recall@5 = |relevant ∩ top 5 docs| / min(|relevant|, 5). MRR over the top 10 docs."]
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "research_retrieval.md").write_text("\n".join(lines) + "\n")
    (RESULTS / "research_retrieval.json").write_text(json.dumps({"rows": rows, "per_question": per_q}, indent=1))
    log = RESULTS / "research_changelog.md"
    if not log.exists():
        log.write_text("# Customer Researcher change log\n\n| When | Change | " +
                       " | ".join(f"{LABELS[m]} R@5 / MRR" for m in MODES) + " |\n|---|---|" + "---|" * len(MODES) + "\n")
    by = {r["mode"]: f"{r['recall@5']:.3f} / {r['mrr']:.3f}" for r in rows}
    with open(log, "a") as fh:
        fh.write(f"| {datetime.now():%Y-%m-%d %H:%M} | {a.note or '-'} | " + " | ".join(by.get(m, "") for m in MODES) + " |\n")
    print("\n" + "\n".join(lines[4:]))


if __name__ == "__main__":
    main()
