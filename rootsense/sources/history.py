"""Past-incident retrieval over markdown postmortems using BM25 (Phase 2 adds embeddings + reranking)."""

from __future__ import annotations

from pathlib import Path

from rootsense.analysis.bm25 import BM25, tokenize


class LocalHistorySource:
    def __init__(self, postmortems_dir: Path) -> None:
        self.docs: list[tuple[str, str, str]] = []  # (doc_id, title, text)
        for path in sorted(Path(postmortems_dir).glob("*.md")):
            text = path.read_text(encoding="utf-8")
            title = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.startswith("# ")), path.stem)
            self.docs.append((path.stem, title, text))
        self.index = BM25([tokenize(t) for _, _, t in self.docs])

    def search(self, query: str, k: int = 3) -> list[tuple[str, str, float, str]]:
        scores = self.index.scores(tokenize(query))
        ranked = sorted(zip(self.docs, scores, strict=True), key=lambda x: x[1], reverse=True)
        return [(d[0], d[1], round(s, 3), _snippet(d[2])) for d, s in ranked[:k] if s > 0]


def _snippet(text: str, n: int = 400) -> str:
    """The 'Root cause' section is the most useful part for the RCA agent."""
    lower = text.lower()
    i = lower.find("## root cause")
    body = text[i:] if i >= 0 else text
    return " ".join(body.split())[:n]
