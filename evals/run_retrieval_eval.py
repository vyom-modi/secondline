"""Does retrieval find the clause a planted violation needs? Measured apart from the model.

    .venv/bin/python evals/run_retrieval_eval.py --embedder both

For every planted violation, three queries built from the alert record only (never the truth note):
  narrative  the analyst's narrative verbatim
  short      first 300 characters of the narrative plus the alert kind
  fields     a templated question from structured fields (score, reviewer present, risk, rule pattern, EDD, media age)
Gold = the violation's clause id or any accepted alternate. Recall@k per mode (dense, sparse, hybrid). Plus a clause-id
lookup: is the bare id ranked first? Appends to evals/scoreboard-retrieval.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KIND_WORDS = {
    "sanctions": "sanctions name screening false positive discounting match",
    "tm_structuring": "transaction monitoring cash deposits structuring",
    "tm_jurisdiction": "transaction monitoring payment high-risk jurisdiction correspondent",
    "tm_passthrough": "transaction monitoring rapid movement pass-through funds",
    "pep": "politically exposed person enhanced due diligence",
    "adverse_media": "adverse media source age identity",
}


def field_query(alert, customer) -> str:
    k = alert.kind
    if k == "sanctions":
        rev = "present" if alert.second_reviewer_id else "absent"
        return (f"false positive closure with match score {alert.match_score}, second reviewer {rev}, customer risk "
                f"{customer.risk_rating}, discriminators date of birth nationality identifier, closed in business days")
    if k.startswith("tm_"):
        return f"{alert.rule_name}: {alert.rule_pattern}; closed as {alert.disposition.replace('_', ' ')} without EDD" if not alert.edd_ref else f"{alert.rule_name}: {alert.rule_pattern}"
    if k == "pep":
        edd = "present" if alert.edd_ref else "absent"
        former = "former PEP left office" if customer.pep_left_office else "serving PEP"
        return f"PEP customer alert closed, EDD {edd}, {former}, de-classification approval"
    if k == "adverse_media":
        m = alert.media[0] if alert.media else None
        age = round((alert.raised_at.date() - m.published).days / 365.25, 1) if m else "?"
        alleg = m.allegation.replace("_", " ") if m else "?"
        src = "unnamed source" if m and m.source == "online search" else "named source"
        return f"adverse media {alleg} {age} years old {alert.disposition.replace('_', ' ')} {src} identity confirmed by identifier"
    return k


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--embedder", default="both", choices=["fastembed", "hash", "both"])
    args = ap.parse_args()

    from secondline.data import load_data
    from secondline.policy import load_policy
    from secondline.retrieval import FastEmbedder, HashEmbedder, PolicyIndex, make_client

    policy = load_policy()
    data = load_data()
    truth = json.loads((ROOT / "demo" / "truth.json").read_text())

    cases = []
    for t in truth:
        a = data.alerts[t["alert_id"]]
        c = data.customers[a.customer_id]
        queries = {
            "narrative": a.narrative,
            "short": a.narrative[:300] + " " + KIND_WORDS[a.kind],
            "fields": field_query(a, c),
        }
        for v in t["violations"]:
            cases.append({"alert_id": a.id, "gold": [v["clause_id"], *v["also_accept"]], "primary": v["clause_id"], "kind": v["kind"], "queries": queries})

    embedders = []
    want = ["fastembed", "hash"] if args.embedder == "both" else [args.embedder]
    for name in want:
        if name == "hash":
            embedders.append(HashEmbedder())
        else:
            try:
                t0 = time.time()
                embedders.append(FastEmbedder())
                print(f"fastembed loaded in {time.time() - t0:.1f}s")
            except Exception as e:
                print(f"fastembed unavailable ({e.__class__.__name__}: {str(e)[:100]}); running hash only")

    modes = ["dense", "sparse", "hybrid"]
    forms = ["narrative", "short", "fields"]
    ks = (3, 5, 10)
    board = ROOT / "evals" / "scoreboard-retrieval.md"
    if not board.exists():
        board.write_text("# Retrieval scoreboard\n\nRecall@k of the gold clause for each planted violation (query built from the alert record only), per embedder and mode. `id-lookup top1` = share of the 36 clause ids that rank first when queried by their bare id.\n\n"
                         "| date | embedder | mode | query form | R@3 | R@5 | R@10 | id-lookup top1 |\n|---|---|---|---|---|---|---|---|\n")
    results = {}
    for emb in embedders:
        idx = PolicyIndex(policy, emb, make_client(in_memory=True)).ensure()
        per_mode = {}
        for mode in modes:
            # clause-id lookup
            top1 = 0
            for c in policy.clauses:
                hits = idx.search(c.id, k=1, mode=mode)
                top1 += int(bool(hits) and hits[0].clause_id == c.id)
            id_top1 = round(top1 / len(policy.clauses), 3)
            per_form = {}
            for form in forms:
                rec = {k: 0 for k in ks}
                misses = []
                for case in cases:
                    hits = idx.search(case["queries"][form], k=10, mode=mode)
                    ranks = [h.clause_id for h in hits]
                    first = next((i for i, cid in enumerate(ranks) if cid in case["gold"]), None)
                    for k in ks:
                        if first is not None and first < k:
                            rec[k] += 1
                    if first is None:
                        misses.append(f"{case['alert_id']}:{case['primary']}")
                per_form[form] = {f"R@{k}": round(rec[k] / len(cases), 3) for k in ks} | {"misses@10": misses}
                with board.open("a") as f:
                    f.write(f"| {date.today().isoformat()} | {emb.name} | {mode} | {form} | {per_form[form]['R@3']} | {per_form[form]['R@5']} | {per_form[form]['R@10']} | {id_top1} |\n")
            per_mode[mode] = {"id_lookup_top1": id_top1, "forms": per_form}
            print(f"{emb.name:16} {mode:7} id-top1={id_top1:<6} " + "  ".join(f"{form}: R@5={per_form[form]['R@5']} R@10={per_form[form]['R@10']}" for form in forms))
        results[emb.name] = per_mode
        out = ROOT / "evals" / "runs" / f"retrieval__{emb.name.replace('+', '_')}__{date.today().isoformat()}.json"
        out.write_text(json.dumps({"embedder": emb.name, "cases": len(cases), "results": per_mode}, indent=1))
        print(f"saved {out.relative_to(ROOT)}")

    # hard cases: gold not in any mode's top 10 for the best embedder, any query form
    for name, per_mode in results.items():
        never = None
        for mode in modes:
            for form in forms:
                s = set(per_mode[mode]["forms"][form]["misses@10"])
                never = s if never is None else never & s
        print(f"{name}: planted violations missed @10 by every mode and query form: {sorted(never or [])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
