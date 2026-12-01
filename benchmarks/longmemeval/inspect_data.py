#!/usr/bin/env python3
"""Phase 0: what is in a LongMemEval variant, in numbers that size the run.

  ./inspect_data.py --variant oracle
  ./inspect_data.py --variant s
"""

import argparse
from collections import Counter, defaultdict
from statistics import mean

import data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="oracle", choices=list(data.VARIANTS))
    a = ap.parse_args()
    qs = data.load(a.variant)

    by_type = Counter(q["question_type"] for q in qs)
    abstain = sum(1 for q in qs if data.is_abstention(q))
    sessions_per_q = [len(q["haystack_sessions"]) for q in qs]
    turns_per_s = [len(s) for q in qs for s in q["haystack_sessions"]]
    pairs_total = sum(len(data.pairs(s)) for q in qs for s in q["haystack_sessions"])
    longest_assistant = max(len(t["content"]) for q in qs for s in q["haystack_sessions"] for t in s if t["role"] == "assistant")
    longest_user = max(len(t["content"]) for q in qs for s in q["haystack_sessions"] for t in s if t["role"] == "user")
    has_answer = sum(1 for q in qs for s in q["haystack_sessions"] for t in s if t.get("has_answer"))
    dup_dates = sum(1 for q in qs if len(set(q["haystack_dates"])) != len(q["haystack_dates"]))
    reuse = defaultdict(set)
    for q in qs:
        for sid in q["haystack_session_ids"]:
            reuse[sid].add(q["question_id"])
    unique_sessions = len(reuse)
    shared = sum(1 for v in reuse.values() if len(v) > 1)
    evidence_per_q = [len(q["answer_session_ids"]) for q in qs if not data.is_abstention(q)]
    bad_dates = 0
    for q in qs:
        for d in q["haystack_dates"] + [q["question_date"]]:
            try:
                data.to_iso(d)
            except ValueError:
                bad_dates += 1

    print(f"variant {a.variant} · {len(qs)} questions · {abstain} abstention")
    for t in data.TYPES:
        print(f"  {t:<28} {by_type.get(t, 0)}")
    print(f"sessions per question   min {min(sessions_per_q)} · mean {mean(sessions_per_q):.1f} · max {max(sessions_per_q)}")
    print(f"turns per session       min {min(turns_per_s)} · mean {mean(turns_per_s):.1f} · max {max(turns_per_s)}")
    print(f"user+assistant pairs    {pairs_total:,} total · {pairs_total / len(qs):,.0f} per question")
    print(f"evidence sessions       mean {mean(evidence_per_q):.2f} per non-abstention question · {has_answer} turns flagged has_answer")
    print(f"longest turn            user {longest_user:,} chars · assistant {longest_assistant:,} chars")
    print(f"session reuse           {unique_sessions:,} unique session ids · {shared:,} appear in more than one question")
    print(f"dates                   {bad_dates} unparseable · {dup_dates} questions with a repeated session date")
    q = next(q for q in qs if q["question_type"] == "single-session-assistant")
    print(f"example dates           question_date {q['question_date']!r} · haystack {q['haystack_dates'][0]!r}")


if __name__ == "__main__":
    main()
