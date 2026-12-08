"""Hybrid retrieval with a deterministic fake embedder (no Ollama)."""

from langchain_core.embeddings import Embeddings

from rootsense.config import ROOT
from rootsense.sources.history import LocalHistorySource

DIR = ROOT / "data" / "postmortems"
CONCEPTS = ["storage", "memory", "cache", "database", "payment", "config"]


class ConceptEmbeddings(Embeddings):
    """Maps text onto hand-picked concept axes, so a paraphrase with no shared words still lands nearby."""

    SYNONYMS = {
        "storage": ["disk", "volume", "space", "receipts", "saved"],
        "memory": ["memory", "rss", "gc"],
        "cache": ["redis", "cache"],
        "database": ["queuepool", "sqlalchemy", "connection"],
        "payment": ["payment", "charges"],
        "config": ["settings", "release", "config"],
    }

    def _vec(self, text: str) -> list[float]:
        t = text.lower()
        return [float(sum(w in t for w in self.SYNONYMS[c])) for c in CONCEPTS]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class BrokenEmbeddings(ConceptEmbeddings):
    def embed_documents(self, texts):
        raise ConnectionError("ollama not running")


QUERY = "couldn't get saved"  # no word shared with the disk postmortem


def test_bm25_alone_misses_paraphrase():
    hits = LocalHistorySource(DIR).search(QUERY)
    assert not hits or hits[0][0] != "2026-01-17-receipts-volume-full"


def test_hybrid_finds_paraphrase():
    hits = LocalHistorySource(DIR, ConceptEmbeddings()).search(QUERY)
    assert hits[0][0] == "2026-01-17-receipts-volume-full"


def test_hybrid_keeps_exact_token_matches():
    hits = LocalHistorySource(DIR, ConceptEmbeddings()).search("OSError Errno 28 No space left on device")
    assert hits[0][0] == "2026-01-17-receipts-volume-full"


def test_falls_back_to_bm25_when_embeddings_fail(caplog):
    src = LocalHistorySource(DIR, BrokenEmbeddings())
    assert src.search("QueuePool limit reached")[0][0] == "2025-03-14-checkout-connection-starvation"
    assert src.embeddings is None and "falling back to BM25" in caplog.text
