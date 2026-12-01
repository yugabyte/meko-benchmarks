#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27"]
# ///
"""Phase 2 — retrieve for every ingested question: memories at each k, conversation turns once.

  ./retrieve.py --run <run_id>                    k = 10, 25, 50
  ./retrieve.py --run <run_id> --ks 10,50,200
  ./retrieve.py --run <run_id> --no-conversation  memories only
  ./retrieve.py --run <run_id> --ks 25 --conversation-hit-distance 2.0   the published runs' conversation gate

Each hit is tagged with its LongMemEval session id (memory hits carry the Meko conversation
id as run_id; turns carry conversation_id), which is what session-level recall is scored on.
Writes runs/longmemeval/<run_id>/retrieval.jsonl, one line per (question, k); resumable.
"""

import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import data

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def slim(hit, session_of):
    return {"id": hit.get("id"), "memory": hit.get("memory"), "created_at": hit.get("created_at"),
            "score": hit.get("score"), "session_id": session_of.get(str(hit.get("run_id") or "").replace("-", ""))}


def slim_turn(t, session_of):
    return {"content": t.get("content"), "session_date": t.get("session_date"), "message_id": t.get("message_id"),
            "distance": t.get("distance"), "session_id": session_of.get(str(t.get("conversation_id") or "").replace("-", ""))}


def ctx_summary(res):
    c = (res.get("results") or {}).get("conversation") or {}
    hits, thread = c.get("hits") or [], c.get("thread") or []
    d = [h.get("distance") for h in hits if h.get("distance") is not None]
    return {"chunk_hits": len(hits), "thread_turns": len(thread), "closest_distance": min(d) if d else None}


def mem_summary(res):
    hits = res.get("results") or []
    sc = [h.get("score") for h in hits if h.get("score") is not None]
    return {"memories": len(hits), "top_score": max(sc) if sc else None, "low_score": min(sc) if sc else None,
            "ids": [h.get("id") for h in hits]}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--ks", default="10,25,50")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--no-conversation", action="store_true")
    ap.add_argument("--reference-date", action="store_true",
                    help="pass each question's question_date to memory_search as reference_date, so the temporal "
                         "stage resolves 'recently' / 'last year' against the question's date, not today (experiment servers only)")
    ap.add_argument("--reuse-conversation", metavar="RUN",
                    help="take the context_search tier from RUN's retrieval.jsonl instead of calling it again; "
                         "it does not depend on memory search settings, so arms of an ablation share it")
    ap.add_argument("--conversation-hit-distance", type=float, metavar="D",
                    help="per-call cosine-distance gate for context_search's conversation tier (0-2; the server's "
                         "default is 0.35). Sent only when set; 2.0 is what the published runs used, which admitted every "
                         "candidate. Needs a server that has the conversation_hit_distance argument")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.conversation_hit_distance is not None and (args.no_conversation or args.reuse_conversation):
        sys.exit("--conversation-hit-distance applies to context_search's conversation tier: not with "
                 "--no-conversation or --reuse-conversation")
    gate_args = {} if args.conversation_hit_distance is None else {"conversation_hit_distance": args.conversation_hit_distance}

    ks = [int(k) for k in args.ks.split(",")]
    state_path = RUNS / args.run / "state.json"
    if not state_path.exists():
        sys.exit(f"no {state_path} — run ingest.py first")
    state = json.loads(state_path.read_text())
    done = {qid: r for qid, r in state["questions"].items() if r.get("status") == "done"}
    qs = {q["question_id"]: q for q in data.load(state["variant"]) if q["question_id"] in done}
    out_path = RUNS / args.run / "retrieval.jsonl"
    have = {(r["qid"], r["k"]) for r in map(json.loads, out_path.read_text().splitlines())} if out_path.exists() else set()
    todo = [(qid, [k for k in ks if (qid, k) not in have]) for qid in done]
    todo = [t for t in todo if t[1]]
    reuse = {}
    if args.reuse_conversation:
        src = RUNS / args.reuse_conversation / "retrieval.jsonl"
        reuse = {r["qid"]: r["conversation"] for r in map(json.loads, src.read_text().splitlines()) if r and r.get("conversation") is not None}
        log(f"context_search tier reused from {args.reuse_conversation}: {len(reuse)} questions")
    log(f"run {args.run} · {len(done)} ingested questions · ks {ks} · {len(todo)} questions to search")
    if args.dry_run or not todo:
        return

    from auth import Auth, load_env
    from meko import Meko, MekoError
    from spans import Spans
    cfg = load_env()
    spans = Spans(RUNS / args.run, "retrieve")
    gate, lock, failed = asyncio.Semaphore(args.workers), asyncio.Lock(), 0
    out = out_path.open("a")

    async with Meko(cfg["url"], Auth(cfg), cfg["agent"]) as meko:
        async def one(qid, want_ks):
            nonlocal failed
            q, rec = qs[qid], done[qid]
            session_of = {str(cid).replace("-", ""): sid for sid, cid in rec["sessions"].items()}
            # conversations Langfuse lost mid-ingest: their turns are still in the database
            session_of.update({str(cid).replace("-", ""): sid for cid, sid in rec.get("dead_sessions", {}).items()})
            base = {"qid": qid, "type": q["question_type"], "question": q["question"], "gold": q["answer"],
                    "question_date": data.to_iso(q["question_date"]), "abstention": data.is_abstention(q),
                    "evidence_sessions": q.get("answer_session_ids", []),
                    "evidence_turns": [t["content"][:300] for s in q["haystack_sessions"] for t in s if t.get("has_answer")]}
            # conversation_id is only the Langfuse trace: one per question (spans/<qid>.jsonl records it)
            qtrace = uuid.uuid4().hex
            common = dict(read_only=True, query=q["question"], conversation_id=qtrace,
                          datapack_id=rec["datapack_id"], agent_id=cfg["agent"])
            rows = []
            async with gate:
                try:
                    conversation = None
                    if not args.no_conversation and qid in reuse:
                        conversation = reuse[qid]
                    elif not args.no_conversation:
                        cs = await spans.mcp(qid, meko, "context_search", summary=ctx_summary, limit=max(want_ks), force_source="conversation", **gate_args, **common)
                        c = (cs.get("results") or {}).get("conversation") or {}
                        conversation = {"hits": [slim_turn(t, session_of) for t in c.get("hits") or []],
                                        "thread": [slim_turn(t, session_of) for t in c.get("thread") or []]}
                    for k in want_ks:
                        extra = {"reference_date": base["question_date"][:10]} if args.reference_date else {}
                        hits = await spans.mcp(qid, meko, "memory_search", k=k, summary=mem_summary, limit=k, **common, **extra)
                        rows.append({**base, "k": k, "hits": [slim(h, session_of) for h in hits.get("results", [])],
                                     "conversation": conversation, "trace": qtrace})
                except MekoError as e:
                    failed += len(want_ks)
                    log(f"{qid} FAILED — {str(e)[:120]}")
                    return
            async with lock:
                for row in rows:
                    out.write(json.dumps(row) + "\n")
                out.flush()

        started = time.time()
        await asyncio.gather(*(one(*t) for t in todo))

    rows = [json.loads(l) for l in out_path.read_text().splitlines() if l]
    for k in ks:
        sub = [r for r in rows if r["k"] == k]
        if sub:
            log(f"k={k:<4} {len(sub)} questions · avg {sum(len(r['hits']) for r in sub) / len(sub):.1f} memories · "
                f"{sum(1 for r in sub if not r['hits'])} with none")
    if not args.no_conversation and rows:
        import prompts
        from context import conversation_turns
        turns = [len(conversation_turns(r.get("conversation"))) for r in rows if r["k"] == ks[0]]
        log(f"conversation tier: avg {sum(turns) / max(len(turns), 1):.1f} turns per question · {sum(1 for t in turns if not t)} with none")
    total = sum(len(t[1]) for t in todo)
    log(f"{total - failed}/{total} rows done in {time.time() - started:.0f}s · {failed} failed · {out_path}")
    (RUNS / args.run / "retrieve.json").write_text(json.dumps({
        "finished": time.strftime("%Y-%m-%d %H:%M"), "mcp_url": cfg["url"], "agent_id": cfg["agent"], "trace": meko.trace, "trace_per_question": True, "ks": ks,
        "conversation_tier": not args.no_conversation, "conversation_hit_distance": args.conversation_hit_distance,
        "questions": len(done), "rows": len(rows), "failed": failed}, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
