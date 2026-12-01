#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Score tables for a finished LongMemEval run.

  ./report.py --run <run_id>

Table 1: judge accuracy per question type and overall, per k; abstention questions on
their own line too. Table 2: session-level retrieval of the memories (Hit@k, R@k, Full@k, MRR,
NDCG against answer_session_ids; R@k is the official recall definition, Full@k the all-or-nothing
one), plus whether an evidence turn reached the context through the conversation tier, and
gold-in-context.
"""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from context import conversation_turns
from tables import RULE, Table, kv_table

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"
TYPES = ["single-session-user", "single-session-assistant", "single-session-preference",
         "knowledge-update", "temporal-reasoning", "multi-session"]           # Lyzr's column order
SHORT = {"single-session-user": "SS-User", "single-session-assistant": "SS-Assistant",
         "single-session-preference": "SS-Pref", "knowledge-update": "KU", "temporal-reasoning": "Temporal",
         "multi-session": "Multi"}


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def pct(v):
    return "–" if v is None else f"{v * 100:.1f}"


def num(v):
    return "–" if v is None else f"{v:.2f}"


# ---------------------------------------------------------------- retrieval ----

def ranked_sessions(row):
    """Sessions in the order the memory hits first mention them."""
    seen, out = set(), []
    for h in row["hits"]:
        s = h.get("session_id")
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def retrieval(row):
    """Session-level Hit, Recall (share of evidence sessions retrieved), Full (every evidence session retrieved),
    MRR and NDCG for one row; None for abstention (no evidence)."""
    rel = set(row.get("evidence_sessions") or [])
    if row.get("abstention") or not rel:
        return None
    ranked = ranked_sessions(row)
    hits = [1 if s in rel else 0 for s in ranked]
    first = next((i for i, h in enumerate(hits) if h), None)
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    idcg = sum(1 / math.log2(i + 2) for i in range(min(len(rel), max(len(ranked), 1))))
    return {"hit": 1.0 if first is not None else 0.0, "recall": sum(hits) / len(rel),
            "full": 1.0 if rel <= set(ranked) else 0.0,   # every evidence session among the k memories (Loom's Recall@k)
            "mrr": 1 / (first + 1) if first is not None else 0.0, "ndcg": dcg / idcg if idcg else 0.0}


def turn_in_context(row):
    """Did a has_answer turn reach the model verbatim through the conversation tier?"""
    if row.get("abstention") or not row.get("evidence_turns"):
        return None
    turns = [t.get("content", "") for t in conversation_turns(row.get("conversation"))]
    return 1.0 if any(any(e[:80] in t for t in turns) for e in row["evidence_turns"]) else 0.0


def gold_in_context(row):
    if row.get("abstention"):
        return None
    words = [w for w in str(row["gold"]).lower().replace(",", " ").split() if len(w) > 3]
    if not words:
        return None
    text = " ".join(h.get("memory", "") for h in row["hits"]).lower() + " " + \
        " ".join(t.get("content", "") for t in conversation_turns(row.get("conversation"))).lower()
    return sum(1 for w in words if w in text) / len(words)


# ------------------------------------------------------------------- build ----

def build(run):
    ret = [json.loads(l) for l in (RUNS / run / "retrieval.jsonl").read_text().splitlines() if l]
    ans_path = RUNS / run / "answers.jsonl"
    ans = [json.loads(l) for l in ans_path.read_text().splitlines() if l] if ans_path.exists() else []
    state = json.loads((RUNS / run / "state.json").read_text())
    ks = sorted({r["k"] for r in ret})
    types = [t for t in TYPES if any(r["type"] == t for r in ret)]
    n_type = {t: len({r["qid"] for r in ret if r["type"] == t}) for t in types}
    n_abs = len({r["qid"] for r in ret if r.get("abstention")})
    tier = any(conversation_turns(r.get("conversation")) for r in ret)
    header = kv_table(f"Run {run}", [[
        ("benchmark", f"LongMemEval {state.get('variant')} (cleaned)"),
        ("questions", f"{len({r['qid'] for r in ret})} · " + ", ".join(f"{SHORT[t]} {n_type[t]}" for t in types)
         + (f" · {n_abs} abstention" if n_abs else "")),
        ("context", "k memories" + (" + conversation turns" if tier else " only")),
        ("retrieval depths", ", ".join(str(k) for k in ks)),
        ("judged rows", f"{len(ans)} of {len(ret)}"),
    ]])

    summary = {"run": run, "variant": state.get("variant"), "questions": {SHORT[t]: n_type[t] for t in types},
               "abstention_questions": n_abs, "by_k": {}}
    rows_a, rows_b = [], []
    for k in ks:
        rr = [r for r in ret if r["k"] == k]
        aa = {a["qid"]: a for a in ans if a["k"] == k}
        acc = {t: mean([aa[r["qid"]]["judge"] for r in rr if r["type"] == t and r["qid"] in aa]) for t in types}
        acc_all = mean([aa[r["qid"]]["judge"] for r in rr if r["qid"] in aa])
        acc_abs = mean([aa[r["qid"]]["judge"] for r in rr if r.get("abstention") and r["qid"] in aa])
        acc_non = mean([aa[r["qid"]]["judge"] for r in rr if not r.get("abstention") and r["qid"] in aa])
        rows_a.append([str(k)] + [pct(acc[t]) for t in types] + [pct(acc_all), pct(acc_abs), pct(acc_non)])
        summary["by_k"][str(k)] = {"accuracy": {SHORT[t]: acc[t] for t in types}, "accuracy_all": acc_all,
                                   "abstention_accuracy": acc_abs, "non_abstention_accuracy": acc_non, "retrieval": {}}
        groups = [(t, [r for r in rr if r["type"] == t]) for t in types] + [("all", rr)]
        for name, sub in groups:
            rs = [retrieval(r) for r in sub]
            cell = {m: mean([x[m] for x in rs if x]) for m in ("hit", "recall", "full", "mrr", "ndcg")}
            cell["turn_in_context"] = mean([turn_in_context(r) for r in sub])
            cell["gold_in_context"] = mean([gold_in_context(r) for r in sub])
            label = SHORT.get(name, "All")
            rows_b.append([str(k), label, str(len({r["qid"] for r in sub}))] + [num(cell[m]) for m in ("hit", "recall", "full", "mrr", "ndcg")]
                          + [pct(cell["turn_in_context"]), pct(cell["gold_in_context"])])
            summary["by_k"][str(k)]["retrieval"][label] = cell
        rows_b.append(RULE)
    rows_b = rows_b[:-1]

    table_a = Table("Judge accuracy (%) by question type, per retrieval depth",
                    ["k"] + [SHORT[t] for t in types] + ["All", "Abstention", "Non-abst."], rows_a)
    table_b = Table("Retrieval: session-level scores of the memories, and what reached the context",
                    ["k", "type", "n", "Hit@k", "R@k", "Full@k", "MRR", "NDCG", "turn in ctx %", "gold in ctx %"], rows_b)
    legend = Table("How to read", ["column", "meaning"], [
        ["accuracy", "share of answers the judge marked correct (official LongMemEval judge unless answer.json says otherwise)"],
        ["Abstention", "the _abs questions alone; they also count inside their type"],
        ["Hit@k · R@k · MRR · NDCG", "the k memories mapped to their sessions, scored against the question's evidence sessions"],
        ["", "(abstention excluded; on the oracle variant every session is evidence, so these read 1.00)"],
        ["Full@k", "share of questions whose every evidence session is among the k memories (the all-or-nothing recall Loom reports as Recall@k)"],
        ["turn in ctx %", "a has_answer turn reached the model verbatim through the conversation tier"],
        ["gold in ctx %", "share of the gold answer's words present anywhere in the context"],
    ])
    return header, [table_a, table_b, legend], summary


def main_for(run):
    header, tables, summary = build(run)
    print("\n" + header.boxed() + "\n\n" + "\n\n".join(t.boxed() for t in tables))
    md = "\n\n".join([header.markdown()] + [t.markdown() for t in tables])
    (RUNS / run / "report.md").write_text(md + "\n")
    (RUNS / run / "report.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    main_for(ap.parse_args().run)
