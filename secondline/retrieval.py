"""The policy as a hybrid-search index in Qdrant: dense (bge-small) + sparse (BM25) fused with reciprocal rank.

Why hybrid: clause ids and defined terms ("second reviewer", "CORR-GA-02", "TM-3.2") are exact tokens that dense
embeddings blur, while "the analyst only compared the year of birth" needs semantics. The retrieval eval
(`evals/run_retrieval_eval.py`) measures each mode against the planted violations' gold clauses.

Embedders: `fastembed` (real models, downloaded once into models_cache/) or `hash` (deterministic hashed
n-grams, no download; used by the tests and as a fallback). Qdrant: a server at QDRANT_URL, or embedded on disk.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, Fusion, FusionQuery, Modifier, PointStruct, Prefetch, SparseIndexParams, SparseVector, SparseVectorParams, VectorParams,
)

from .config import ROOT, settings
from .policy import Policy

_TOKEN = re.compile(r"[a-z0-9][a-z0-9.\-]*")
_STOP = set("the a an of to and or in on for is are be by with as at that this it its from not no any may must when where which who".split())


@dataclass
class Sparse:
    indices: list[int]
    values: list[float]


class Embedder(Protocol):
    name: str
    dim: int

    def dense(self, texts: list[str]) -> list[list[float]]: ...
    def sparse(self, texts: list[str]) -> list[Sparse]: ...
    def dense_query(self, text: str) -> list[float]: ...
    def sparse_query(self, text: str) -> Sparse: ...


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class HashEmbedder:
    """No model download: dense = hashed word and character trigram counts (L2-normalised); sparse = hashed term counts."""

    name = "hash"
    dim = 512

    def _dense_one(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        toks = _tokens(text)
        feats = list(toks) + [w[i : i + 3] for w in toks for i in range(max(1, len(w) - 2))]
        for f in feats:
            h = int(hashlib.blake2b(f.encode(), digest_size=4).hexdigest(), 16)
            v[h % self.dim] += 1.0 if len(f) > 3 else 0.5
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def _sparse_one(self, text: str) -> Sparse:
        counts: dict[int, float] = {}
        for t in _tokens(text):
            idx = int(hashlib.blake2b(t.encode(), digest_size=4).hexdigest(), 16) % (1 << 31)
            counts[idx] = counts.get(idx, 0.0) + 1.0
        items = sorted(counts.items())
        return Sparse(indices=[i for i, _ in items], values=[v for _, v in items])

    def dense(self, texts: list[str]) -> list[list[float]]:
        return [self._dense_one(t) for t in texts]

    def sparse(self, texts: list[str]) -> list[Sparse]:
        return [self._sparse_one(t) for t in texts]

    def dense_query(self, text: str) -> list[float]:
        return self._dense_one(text)

    def sparse_query(self, text: str) -> Sparse:
        return self._sparse_one(text)


class FastEmbedder:
    """BAAI/bge-small-en-v1.5 (384-d) for dense, Qdrant/bm25 for sparse, both via fastembed (ONNX, CPU)."""

    name = "bge-small+bm25"
    dim = 384

    def __init__(self, cache_dir: Path | None = None):
        from fastembed import SparseTextEmbedding, TextEmbedding

        cache = str(cache_dir or ROOT / "models_cache")
        self._dense = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=cache)
        self._sparse = SparseTextEmbedding("Qdrant/bm25", cache_dir=cache)

    def dense(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._dense.embed(texts)]

    def sparse(self, texts: list[str]) -> list[Sparse]:
        return [Sparse(indices=s.indices.tolist(), values=s.values.tolist()) for s in self._sparse.embed(texts)]

    def dense_query(self, text: str) -> list[float]:
        return next(iter(self._dense.query_embed(text))).tolist()

    def sparse_query(self, text: str) -> Sparse:
        s = next(iter(self._sparse.query_embed(text)))
        return Sparse(indices=s.indices.tolist(), values=s.values.tolist())


def make_embedder(kind: str | None = None) -> Embedder:
    kind = (kind or settings.embedder).lower()
    if kind == "hash":
        return HashEmbedder()
    try:
        return FastEmbedder()
    except Exception as e:  # offline, or the model could not be downloaded
        print(f"[retrieval] fastembed unavailable ({e.__class__.__name__}: {str(e)[:80]}); falling back to the hash embedder")
        return HashEmbedder()


@dataclass
class Hit:
    clause_id: str
    title: str
    section: str
    text: str
    score: float
    rank: int


class PolicyIndex:
    def __init__(self, policy: Policy, embedder: Embedder, client: QdrantClient):
        self.policy = policy
        self.embedder = embedder
        self.client = client
        safe = re.sub(r"[^a-z0-9]+", "_", f"{embedder.name}_{policy.version}".lower())
        self.collection = f"policy_{safe}"

    def ensure(self, force: bool = False) -> "PolicyIndex":
        exists = self.client.collection_exists(self.collection)
        if exists and not force:
            if self.client.count(self.collection).count == len(self.policy.clauses):
                return self
            self.client.delete_collection(self.collection)
        elif exists:
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection,
            vectors_config={"dense": VectorParams(size=self.embedder.dim, distance=Distance.COSINE)},
            sparse_vectors_config={"sparse": SparseVectorParams(index=SparseIndexParams(on_disk=False), modifier=Modifier.IDF)},
        )
        docs = [self.policy.clause_doc(c) for c in self.policy.clauses]
        dense, sparse = self.embedder.dense(docs), self.embedder.sparse(docs)
        points = [
            PointStruct(
                id=i,
                vector={"dense": dense[i], "sparse": SparseVector(indices=sparse[i].indices, values=sparse[i].values)},
                payload={"clause_id": c.id, "title": c.title, "section": c.section, "text": c.text},
            )
            for i, c in enumerate(self.policy.clauses)
        ]
        self.client.upsert(self.collection, points=points)
        return self

    def search(self, query: str, k: int = 5, mode: str = "hybrid") -> list[Hit]:
        dq = self.embedder.dense_query(query)
        sq = self.embedder.sparse_query(query)
        sparse_q = SparseVector(indices=sq.indices, values=sq.values)
        if mode == "dense":
            res = self.client.query_points(self.collection, query=dq, using="dense", limit=k, with_payload=True)
        elif mode == "sparse":
            if not sq.indices:
                return []
            res = self.client.query_points(self.collection, query=sparse_q, using="sparse", limit=k, with_payload=True)
        else:
            prefetch = [Prefetch(query=dq, using="dense", limit=max(10, 2 * k))]
            if sq.indices:
                prefetch.append(Prefetch(query=sparse_q, using="sparse", limit=max(10, 2 * k)))
            res = self.client.query_points(self.collection, prefetch=prefetch, query=FusionQuery(fusion=Fusion.RRF), limit=k, with_payload=True)
        return [
            Hit(clause_id=p.payload["clause_id"], title=p.payload["title"], section=p.payload["section"], text=p.payload["text"], score=float(p.score), rank=i + 1)
            for i, p in enumerate(res.points)
        ]


def make_client(in_memory: bool = False) -> QdrantClient:
    if in_memory:
        return QdrantClient(":memory:")
    if settings.qdrant_url:
        return QdrantClient(url=settings.qdrant_url)
    settings.qdrant_path.mkdir(parents=True, exist_ok=True)
    try:
        return QdrantClient(path=str(settings.qdrant_path))
    except RuntimeError as e:  # another process (the MCP server, a test) holds the embedded store
        print(f"[retrieval] embedded Qdrant at {settings.qdrant_path} is busy ({str(e)[:60]}); using an in-memory index")
        return QdrantClient(":memory:")


_index: PolicyIndex | None = None


def get_index(in_memory: bool = False) -> PolicyIndex:
    global _index
    if _index is None:
        from .policy import load_policy

        _index = PolicyIndex(load_policy(), make_embedder(), make_client(in_memory)).ensure()
    return _index
