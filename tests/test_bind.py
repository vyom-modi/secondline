from secondline.bind import bind_challenge, bind_verdict
from secondline.models import ChallengeDraft, VerdictDraft
from secondline.policy import load_policy


def _draft(clause, quote):
    return ChallengeDraft(clause_id=clause, clause_quote=quote, finding="x", severity="low", evidence=[])


def test_verbatim_binds():
    p = load_policy()
    ch = bind_challenge(p, _draft("SAN-4.1", "takes effect only after a second reviewer, independent of the first"), 1)
    assert ch.status == "bound" and ch.bind_note is None and ch.clause_title == "Second reviewer for strong matches and high-risk customers"


def test_lowercase_id_and_whitespace_normalised():
    p = load_policy()
    ch = bind_challenge(p, _draft("san-4.1", "takes effect   only after a\nsecond reviewer, independent of the first"), 1)
    assert ch.status == "bound" and ch.clause_id == "SAN-4.1"


def test_quote_from_other_clause_is_unbound_and_named():
    p = load_policy()
    ch = bind_challenge(p, _draft("SAN-3.1", "takes effect only after a second reviewer, independent of the first"), 1)
    assert ch.status == "unbound"
    assert "SAN-4.1" in ch.bind_note


def test_unknown_clause_unbound():
    p = load_policy()
    ch = bind_challenge(p, _draft("SAN-9.9", "takes effect only after a second reviewer, independent of the first"), 1)
    assert ch.status == "unbound" and ch.bind_note.startswith("no clause SAN-9.9")


def test_short_quote_unbound():
    p = load_policy()
    ch = bind_challenge(p, _draft("SAN-4.1", "second reviewer independent"), 1)
    assert ch.status == "unbound" and "too short" in ch.bind_note


def test_near_verbatim_binds_with_note():
    p = load_policy()
    # one word changed inside a 15-word span of SAN-4.1
    q = "a disposition of false positive takes effect only after a 2nd reviewer, independent of the first, has reviewed"
    ch = bind_challenge(p, _draft("SAN-4.1", q), 1)
    assert ch.status == "bound" and ch.bind_note and ch.bind_note.startswith("near-verbatim")


def test_bind_verdict_numbers_challenges():
    p = load_policy()
    v = bind_verdict(p, VerdictDraft(agrees_with_disposition=False, challenges=[
        _draft("SAN-4.1", "takes effect only after a second reviewer, independent of the first"),
        _draft("NOPE-1.1", "takes effect only after a second reviewer, independent of the first"),
        _draft("OPS-1.2", "An alert closed after its window without a recorded extension is a timeliness breach"),
    ], confidence="high", summary="s"))
    assert [c.id for c in v.challenges] == ["CH1", "CH2", "CH3"]
    assert [c.status for c in v.challenges] == ["bound", "unbound", "bound"]
