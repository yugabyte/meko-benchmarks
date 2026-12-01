#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=1.40", "httpx>=0.27"]
# ///
"""The exact calls one (question, k) row made, reconstructed from the run's files (see benchmarks/locomo/calls.py).

  ./calls.py --run s-tm2 --qid 86b68151 --k 25
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import prompts
from context import human_date

RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"


def reasoning_model(model):
    return model.startswith(("gpt-5", "o1", "o3", "o4")) or "terra" in model


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", required=True)
    ap.add_argument("--qid", required=True)
    ap.add_argument("--k", type=int, required=True)
    a = ap.parse_args()
    d = RUNS / a.run
    row = None
    needle = json.dumps(a.qid)
    for line in (d / "retrieval.jsonl").open():
        if needle in line:
            r = json.loads(line)
            if r.get("qid") == a.qid and r.get("k") == a.k:
                row = r
                break
    if not row:
        sys.exit(f"no retrieval row for {a.qid} at k={a.k}")
    answers = [json.loads(l) for l in (d / "answers.jsonl").open() if l.strip()] if (d / "answers.jsonl").exists() else []
    arow = next((x for x in answers if x["qid"] == a.qid and x["k"] == a.k), None)
    cfg = json.loads((d / "run.json").read_text()) if (d / "run.json").exists() else {}
    ainfo = json.loads((d / "answer.json").read_text()) if (d / "answer.json").exists() else {}
    state = json.loads((d / "state.json").read_text()) if (d / "state.json").exists() else {}
    rec = state.get("questions", {}).get(a.qid, {})
    ret = json.loads((d / "retrieve.json").read_text()) if (d / "retrieve.json").exists() else {}
    ks = sorted({int(x) for x in str(cfg.get("ks", "10,25,50")).split(",")})
    judge = ainfo.get("judge") or cfg.get("judge") or "official"
    common = {"query": row["question"], "datapack_id": rec.get("datapack_id", "?"), "agent_id": ret.get("agent_id", "meko"),
              "conversation_id": ret.get("trace", "<the client run's trace id: a uuid per retrieve.py process>"), "read_only": True}
    conv = row.get("conversation") or {}
    hits = row.get("hits") or []
    model, judge_model = ainfo.get("answer_model") or cfg.get("answer_model") or "?", ainfo.get("judge_model") or cfg.get("judge_model") or "?"
    calls = [
        {"phase": "retrieve", "kind": "mcp", "tool": "context_search", "args": {**common, "limit": max(ks), "force_source": "conversation"},
         "result": f"{len(conv.get('hits') or [])} chunk hits · thread of {len(conv.get('thread') or [])} turns", "note": "one call per question, shared by every k"},
        {"phase": "retrieve", "kind": "mcp", "tool": "memory_search", "args": {**common, "limit": a.k}, "result": f"{len(hits)} memories",
         "hits": [{"memory": h.get("memory"), "created_at": h.get("created_at"), "score": h.get("score"), "raw_similarity_score": h.get("raw_similarity_score")} for h in hits],
         "note": "one call per (question, k)"},
        {"phase": "answer", "kind": "openai", "tool": f"chat.completions · {model}", "args": {"max_completion_tokens": 2000 if reasoning_model(model) else 500, "temperature": None if reasoning_model(model) else 0, "prompt": "ANSWER_PROMPT"},
         "prompt_text": prompts.answer_prompt(row, human_date(row["question_date"])), "reply": (arow or {}).get("answer"), "note": "today's date in the prompt is the question's date"},
    ]
    if arow and arow.get("judge") is not None:
        calls.append({"phase": "judge", "kind": "openai", "tool": f"chat.completions · {judge_model} · {judge} judge", "args": {"max_completion_tokens": prompts.judge_max_tokens(judge, reasoning_model(judge_model))},
                      "prompt_text": prompts.judge_prompt(judge, row, arow["answer"]), "reply": f"{'yes' if arow['judge'] else 'no'} · {arow.get('judge_raw', '')}".strip(),
                      "note": "the official template of the question's type" if judge == "official" else judge})
    print(json.dumps({"qid": a.qid, "k": a.k, "datapack_id": rec.get("datapack_id"), "sessions": rec.get("sessions", {}), "calls": calls}, ensure_ascii=False))


if __name__ == "__main__":
    main()
