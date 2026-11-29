import pytest

from secondline.bind import bind_verdict
from secondline.rules import review_with_rules


def _cited(ctx, alert_id):
    v = bind_verdict(ctx.policy, review_with_rules(ctx, alert_id))
    return {c.clause_id for c in v.challenges if c.status == "bound"}, v


@pytest.mark.parametrize("alert_id,clause", [
    ("ALT-2026-0102", "SAN-4.1"),
    ("ALT-2026-0114", "SAN-4.1"),
    ("ALT-2026-0136", "TM-3.3"),
    ("ALT-2026-0122", "PEP-1.2"),
    ("ALT-2026-0110", "OPS-1.2"),
    ("ALT-2026-0124", "TM-2.1"),
    ("ALT-2026-0108", "SAN-4.2"),
])
def test_rules_catch_hard_breaches(ctx, alert_id, clause):
    cited, _ = _cited(ctx, alert_id)
    assert clause in cited


@pytest.mark.parametrize("alert_id", ["ALT-2026-0105", "ALT-2026-0111", "ALT-2026-0121", "ALT-2026-0128", "ALT-2026-0130", "ALT-2026-0131", "ALT-2026-0137"])
def test_rules_pass_traps(ctx, alert_id):
    cited, v = _cited(ctx, alert_id)
    assert cited == set() and v.agrees_with_disposition


def test_every_rules_challenge_binds(ctx):
    for alert_id in ctx.data.alerts:
        _, v = _cited(ctx, alert_id)
        assert all(c.status == "bound" for c in v.challenges), (alert_id, [(c.clause_id, c.bind_note) for c in v.challenges])


def test_rules_disagree_on_true_match_closure(ctx):
    _, v = _cited(ctx, "ALT-2026-0108")
    assert v.agrees_with_disposition is False and v.recommended_disposition == "potential_true_match"
