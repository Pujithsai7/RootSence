from __future__ import annotations

import math
import re
from collections import Counter

_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "was", "at", "by", "with", "it"}


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z][a-z0-9_]+", text.lower()) if t not in _STOP]


class BM25:
    """Okapi BM25. ~20 lines beats a dependency for a 6-document corpus."""

    def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tfs = [Counter(doc) for doc in corpus]
        self.lens = [len(doc) for doc in corpus]
        self.avg = sum(self.lens) / len(corpus) if corpus else 0.0
        df = Counter(t for doc in corpus for t in set(doc))
        n = len(corpus)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, length in zip(self.tfs, self.lens, strict=True):
            s = 0.0
            for t in query:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self.avg))
            out.append(s)
        return out
