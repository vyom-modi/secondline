"""Score the reviewer against the planted ground truth.

    .venv/bin/python evals/run_eval.py --provider mock --label rules-baseline__2026-11-29
    .venv/bin/python evals/run_eval.py --provider openai_compat --alerts planted --oracle --label nemotron-oracle

The ground truth (demo/truth.json) is loaded HERE and nowhere else: the reviewer's tools never see it.
Writes evals/runs/<label>.json, appends a row to evals/scoreboard.md, prints a per-alert table.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# clauses whose breach means the alert should not have been closed as it was -> reviewer expected to disagree
FLIP_CLAUSES = {"SAN-4.2", "PEP-1.1", "TM-2.1", "TM-3.2", "ADM-1.2"}


def load_truth() -> dict[str, dict]:
    return {t["alert_id"]: t for t in json.loads((ROOT / "demo" / "truth.json").read_text())}


def expected_disagree(t: dict) -> bool:
    for v in t["violations"]:
        if v["clause_id"] in FLIP_CLAUSES:
            return True
        if v["clause_id"] == "SAN-3.1" and ("no discriminator" in v["note"] or "none" in v["note"]):
            return True
    return False


def bind_reason(note: str | None) -> str:
    n = (note or "").lower()
    if n.startswith("no clause"):
        return "missing clause"
    if "too short" in n:
        return "too short"
    if "not in" in n:
        return "quote not in clause"
    return "other"


def score_review(review, t: dict) -> dict:
    v = review.verdict
    bound = [c for c in (v.challenges if v else []) if c.status == "bound"]
    unbound = [c for c in (v.challenges if v else []) if c.status != "bound"]
    cited = {c.clause_id for c in bound}
    accepted_all: set[str] = set()
    hits = []
    for pv in t["violations"]:
        ok_ids = {pv["clause_id"], *pv["also_accept"]}
        accepted_all |= ok_ids
        hits.append({"clause_id": pv["clause_id"], "kind": pv["kind"], "hit": bool(ok_ids & cited)})
    false_alarms = sorted(cited - accepted_all)
    traps_tripped = sorted(set(t["traps"]) & cited)
    exp_dis = expected_disagree(t)
    clean = not t["violations"]
    agrees = v.agrees_with_disposition if v else None
    return {
        "alert_id": review.alert_id,
        "scenario": t["scenario"],
        "gold": [pv["clause_id"] for pv in t["violations"]],
        "cited_bound": sorted(cited),
        "hits": hits,
        "false_alarms": false_alarms,
        "traps": t["traps"],
        "traps_tripped": traps_tripped,
        "unbound": [{"clause_id": c.clause_id, "note": c.bind_note, "reason": bind_reason(c.bind_note)} for c in unbound],
        "verbatim": sum(1 for c in bound if not c.bind_note),
        "clean": clean,
        "expected_disagree": exp_dis,
        "agrees": agrees,
        "rounds": review.rounds,
        "tool_calls": len(review.trace),
        "input_tokens": review.input_tokens,
        "output_tokens": review.output_tokens,
        "cost_usd": review.cost_usd,
        "latency_ms": review.latency_ms,
        "forced_submit": review.forced_submit,
        "protocol": review.tool_protocol,
        "error": review.error,
    }


def totals(scores: list[dict]) -> dict:
    planted = sum(len(s["hits"]) for s in scores)
    hits = sum(1 for s in scores for h in s["hits"] if h["hit"])
    by_kind = {k: {"planted": 0, "hits": 0} for k in ("hard", "soft")}
    for s in scores:
        for h in s["hits"]:
            by_kind[h["kind"]]["planted"] += 1
            by_kind[h["kind"]]["hits"] += int(h["hit"])
    fa = sum(len(s["false_alarms"]) for s in scores)
    n_bound = sum(len(s["cited_bound"]) for s in scores)  # distinct per alert
    bound_total = sum(len(s["cited_bound"]) for s in scores)
    unbound_total = sum(len(s["unbound"]) for s in scores)
    all_ch = bound_total + unbound_total
    verbatim = sum(s["verbatim"] for s in scores)
    trap_alerts = [s for s in scores if s["traps"]]
    traps_passed = sum(1 for s in trap_alerts if not s["traps_tripped"])
    clean = [s for s in scores if s["clean"] and s["agrees"] is not None]
    flip = [s for s in scores if s["expected_disagree"] and s["agrees"] is not None]
    done = [s for s in scores if not s["error"]]
    reasons = Counter(u["reason"] for s in scores for u in s["unbound"])
    return {
        "alerts": len(scores),
        "planted": planted,
        "hits": hits,
        "recall": round(hits / planted, 3) if planted else None,
        "recall_hard": round(by_kind["hard"]["hits"] / by_kind["hard"]["planted"], 3) if by_kind["hard"]["planted"] else None,
        "recall_soft": round(by_kind["soft"]["hits"] / by_kind["soft"]["planted"], 3) if by_kind["soft"]["planted"] else None,
        "false_alarms": fa,
        "precision": round(hits / (hits + fa), 3) if (hits + fa) else None,
        "trap_alerts": len(trap_alerts),
        "traps_passed": traps_passed,
        "challenges_bound": bound_total,
        "challenges_unbound": unbound_total,
        "unbound_rate": round(unbound_total / all_ch, 3) if all_ch else 0.0,
        "unbound_reasons": dict(reasons),
        "verbatim_rate": round(verbatim / bound_total, 3) if bound_total else None,
        "agree_on_clean": round(sum(1 for s in clean if s["agrees"]) / len(clean), 3) if clean else None,
        "disagree_when_expected": round(sum(1 for s in flip if s["agrees"] is False) / len(flip), 3) if flip else None,
        "mean_tool_calls": round(sum(s["tool_calls"] for s in done) / len(done), 1) if done else None,
        "mean_rounds": round(sum(s["rounds"] for s in done) / len(done), 1) if done else None,
        "mean_latency_s": round(sum(s["latency_ms"] for s in done) / len(done) / 1000, 1) if done else None,
        "input_tokens": sum(s["input_tokens"] for s in scores),
        "output_tokens": sum(s["output_tokens"] for s in scores),
        "cost_usd": round(sum(s["cost_usd"] for s in scores), 4),
        "forced_submits": sum(1 for s in scores if s["forced_submit"]),
        "errors": sum(1 for s in scores if s["error"]),
    }


def append_scoreboard(label: str, provider_model: str, t: dict, oracle: bool) -> None:
    path = ROOT / "evals" / "scoreboard.md"
    header = ("| date | label | provider/model | alerts | recall (hard/soft) | precision | false alarms | traps passed | unbound rate | mean tool calls | mean latency s | tokens in/out | cost USD | errors |\n"
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    if not path.exists():
        path.write_text("# Reviewer scoreboard\n\nEach row is one `evals/run_eval.py` run against `demo/truth.json`. Recall = planted violations cited by a bound challenge (clause id or an accepted alternate). Oracle rows had the gold clauses injected into the prompt (retrieval ablation).\n\n" + header)
    row = (f"| {date.today().isoformat()} | {label}{' (oracle)' if oracle else ''} | {provider_model} | {t['alerts']} | "
           f"{t['recall']} ({t['recall_hard']}/{t['recall_soft']}) | {t['precision']} | {t['false_alarms']} | {t['traps_passed']}/{t['trap_alerts']} | "
           f"{t['unbound_rate']} | {t['mean_tool_calls']} | {t['mean_latency_s']} | {t['input_tokens']}/{t['output_tokens']} | {t['cost_usd']} | {t['errors']} |\n")
    with path.open("a") as f:
        f.write(row)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default=None)
    ap.add_argument("--model", default=None)
    ap.add_argument("--alerts", default="all", help="all | planted | clean | id,id,...")
    ap.add_argument("--oracle", action="store_true", help="inject gold clauses (traps for clean alerts) into the prompt")
    ap.add_argument("--label", default=None)
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--max-calls", type=int, default=None)
    ap.add_argument("--embedder", default=None, help="override SECONDLINE_EMBEDDER (e.g. hash)")
    ap.add_argument("--from-run", default=None, help="score the reviews of a stored app run (run id) instead of reviewing again")
    args = ap.parse_args()
    if args.embedder:
        os.environ["SECONDLINE_EMBEDDER"] = args.embedder

    from secondline.agent import review_alert
    from secondline.config import settings
    from secondline.tools import default_context

    stored_run = None
    if args.from_run:
        from secondline.store import get_store

        stored_run = get_store().get_run(args.from_run)
        if not stored_run:
            print("no run", args.from_run)
            return 2
        args.provider, args.model = stored_run.provider, stored_run.model
        args.alerts = ",".join(stored_run.reviews)
        args.label = args.label or f"run-{stored_run.id}__{stored_run.model.split('/')[-1]}__{date.today().isoformat()}"
    provider = (args.provider or settings.llm_provider).lower()
    model = args.model or settings.model
    pm = "rules-baseline" if provider == "mock" else f"{provider}:{model}"
    label = args.label or f"{'rules-baseline' if provider == 'mock' else model.split('/')[-1]}__{date.today().isoformat()}"

    truth = load_truth()
    ctx = default_context(in_memory_index=True)
    ids = list(ctx.data.alerts)
    if args.alerts == "planted":
        ids = [i for i in ids if truth[i]["violations"]]
    elif args.alerts == "clean":
        ids = [i for i in ids if not truth[i]["violations"]]
    elif args.alerts != "all":
        ids = [i.strip() for i in args.alerts.split(",") if i.strip()]
    missing = [i for i in ids if i not in truth]
    if missing:
        print("unknown alert ids:", missing)
        return 2

    def oracle_for(aid: str) -> list[str] | None:
        if not args.oracle:
            return None
        t = truth[aid]
        if t["violations"]:
            out = []
            for v in t["violations"]:
                for c in [v["clause_id"], *v["also_accept"]]:
                    if c not in out:
                        out.append(c)
            return out
        return list(t["traps"]) or None

    def one(aid: str):
        t0 = time.time()
        r = review_alert(ctx, aid, provider=provider, model=model, oracle_clauses=oracle_for(aid), max_calls=args.max_calls)
        print(f"  {aid} {'ERR ' + r.error[:60] if r.error else 'ok'} {round(time.time() - t0, 1)}s calls={len(r.trace)}", flush=True)
        return r

    print(f"{pm} on {len(ids)} alerts{' (oracle)' if args.oracle else ''}, concurrency {args.concurrency}")
    t_start = time.time()
    if stored_run is not None:
        reviews = [stored_run.reviews[aid] for aid in ids]
    elif args.concurrency > 1:
        with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
            reviews = list(ex.map(one, ids))
    else:
        reviews = [one(aid) for aid in ids]
    wall = round(time.time() - t_start, 1)

    scores = [score_review(r, truth[r.alert_id]) for r in reviews]
    tot = totals(scores)
    tot["wall_s"] = wall

    print()
    print(f"{'alert':14} {'scenario':46} {'gold':24} {'bound cited':24} {'FA':10} {'unb':4} {'agr':5} {'calls':5} {'s':>6}")
    for s in scores:
        print(f"{s['alert_id']:14} {s['scenario'][:46]:46} {','.join(s['gold'])[:24]:24} {','.join(s['cited_bound'])[:24]:24} "
              f"{','.join(s['false_alarms'])[:10]:10} {len(s['unbound']):<4} {str(s['agrees'])[:5]:5} {s['tool_calls']:<5} {s['latency_ms'] / 1000:6.1f}"
              + (f"  ERROR {s['error'][:50]}" if s["error"] else ""))
    print()
    print(json.dumps(tot, indent=1))

    out = ROOT / "evals" / "runs" / f"{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "label": label, "provider": provider, "model": model, "oracle": args.oracle, "date": date.today().isoformat(),
        "totals": tot, "scores": scores, "reviews": [r.model_dump(mode="json") for r in reviews],
    }, indent=1))
    append_scoreboard(label, pm, tot, args.oracle)
    print(f"\nsaved {out.relative_to(ROOT)}; appended to evals/scoreboard.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
