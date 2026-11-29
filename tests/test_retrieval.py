from secondline.policy import load_policy
from secondline.retrieval import HashEmbedder, PolicyIndex, make_client


def _index():
    return PolicyIndex(load_policy(), HashEmbedder(), make_client(in_memory=True)).ensure()


def test_hybrid_finds_second_reviewer_clause():
    idx = _index()
    assert "SAN-4.1" in [h.clause_id for h in idx.search("second reviewer strong match", k=3)]


def test_clause_id_query_returns_results():
    idx = _index()
    hits = idx.search("TM-3.2", k=3, mode="hybrid")
    assert hits and hits[0].rank == 1
    assert "TM-3.2" in [h.clause_id for h in hits]


def test_ensure_idempotent():
    idx = _index()
    idx.ensure()
    assert idx.client.count(idx.collection).count == 36
    idx.ensure(force=True)
    assert idx.client.count(idx.collection).count == 36


def test_sparse_all_stopwords_returns_empty():
    idx = _index()
    assert idx.search("the and of", k=3, mode="sparse") == []
    assert idx.search("the and of", k=3, mode="hybrid")  # dense still answers


def test_modes_disagree_but_overlap():
    idx = _index()
    d = {h.clause_id for h in idx.search("payment to correspondent account exemption", k=5, mode="dense")}
    s = {h.clause_id for h in idx.search("payment to correspondent account exemption", k=5, mode="sparse")}
    assert "TM-3.3" in d & s
