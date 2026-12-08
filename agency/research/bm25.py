"""A small Okapi BM25 keyword index (same scoring as rank_bm25's BM25Okapi), no dependencies."""

import math
import re
from collections import Counter

STOPWORDS = set("""a an and are as at be been but by for from had has have he her his i i'm im if in into is it
it's its just me my of on or our so that the their them there they this to too was we were what when where which
who will with you your us do did does not no can could would should about like really very all any some""".split())


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9#]+(?:'[a-z]+)?", text.lower())
    out = []
    for t in tokens:
        if t in STOPWORDS:
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]  # crude plural folding: sets -> set, buns -> bun
        out.append(t)
    return out


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(t)) for t in texts]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avgdl = sum(self.lengths) / max(1, len(self.lengths))
        df = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log((n - f + 0.5) / (f + 0.5) + 1) for t, f in df.items()}

    def scores(self, query: str, allowed: list[int] | None = None) -> dict[int, float]:
        q = tokenize(query)
        ids = allowed if allowed is not None else range(len(self.docs))
        out = {}
        for i in ids:
            d, dl, s = self.docs[i], self.lengths[i], 0.0
            for t in q:
                tf = d.get(t)
                if tf:
                    s += self.idf[t] * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                out[i] = s
        return out
