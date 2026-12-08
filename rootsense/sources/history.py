"""Past-incident retrieval over markdown postmortems: hybrid BM25 + embeddings, fused with RRF.

Why hybrid: BM25 nails exact error tokens ("Errno 28", "QueuePool"); embeddings catch paraphrases
("connections held by stuck transactions" vs "pool limit reached"). Reciprocal Rank Fusion combines the two
rankings without having to calibrate their very different score scales. If the embedding model is not
available (Ollama down, model not pulled) we log once and fall back to BM25, so retrieval never blocks an
investigation.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

from langchain_core.embeddings import Embeddings

from rootsense.analysis.bm25 import BM25, tokenize

log = logging.getLogger(__name__)
RRF_K = 60  # standard constant from the RRF paper; dampens the weight of top ranks


class LocalHistorySource:
    def __init__(self, postmortems_dir: Path, embeddings: Embeddings | None = None) -> None:
        self.docs: list[tuple[str, str, str]] = []  # (doc_id, title, text)
        for path in sorted(Path(postmortems_dir).glob("*.md")):
            text = path.read_text(encoding="utf-8")
            title = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.startswith("# ")), path.stem)
            self.docs.append((path.stem, title, text))
        self.index = BM25([tokenize(t) for _, _, t in self.docs])
        self.embeddings = embeddings
        self._doc_vectors: list[list[float]] | None = None  # embedded lazily on first search

    def search(self, query: str, k: int = 3) -> list[tuple[str, str, float, str]]:
        bm25 = self.index.scores(tokenize(query))
        dense = self._dense_scores(query)
        # A retriever only votes for docs it actually matched (no BM25 term hit / cosine below 0.3 = no vote).
        rankings = [_rank(bm25, 0.0)] + ([_rank(dense, 0.3)] if dense is not None else [])
        fused = [sum(1 / (RRF_K + r[i]) for r in rankings if r[i]) for i in range(len(self.docs))]
        order = sorted(range(len(self.docs)), key=lambda i: fused[i], reverse=True)
        hits = [i for i in order if fused[i] > 0]
        return [(self.docs[i][0], self.docs[i][1], round(fused[i], 4), _snippet(self.docs[i][2])) for i in hits[:k]]

    def _dense_scores(self, query: str) -> list[float] | None:
        if self.embeddings is None or not self.docs:
            return None
        try:
            if self._doc_vectors is None:
                self._doc_vectors = self.embeddings.embed_documents([t for _, _, t in self.docs])
            q = self.embeddings.embed_query(query)
        except Exception as e:  # any provider failure -> BM25 only for the rest of the run
            log.warning("embedding retrieval unavailable (%s); falling back to BM25", e)
            self.embeddings = None
            return None
        return [_cosine(q, d) for d in self._doc_vectors]


def _rank(scores: list[float], min_score: float) -> list[int]:
    """1-based rank of each doc (index-aligned); 0 = not matched (score <= min_score)."""
    order = sorted((i for i in range(len(scores)) if scores[i] > min_score), key=lambda i: scores[i], reverse=True)
    ranks = [0] * len(scores)
    for r, i in enumerate(order, start=1):
        ranks[i] = r
    return ranks


def _cosine(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb) if na and nb else 0.0


def _snippet(text: str, n: int = 400) -> str:
    """The 'Root cause' section is the most useful part for the RCA agent."""
    lower = text.lower()
    i = lower.find("## root cause")
    body = text[i:] if i >= 0 else text
    return " ".join(body.split())[:n]
