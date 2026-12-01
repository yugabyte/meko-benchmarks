#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27"]
# ///
"""Phase 1 — replay each question's haystack into its own Meko datapack.

  ./ingest.py --run <run_id> --variant oracle --per-type 10          balanced sample, 60 questions
  ./ingest.py --run <run_id> --variant s --sample multi-session=20,temporal-reasoning=10
  ./ingest.py --run <run_id> --variant s                             all 500 (124,342 pairs)
  ./ingest.py --run <run_id> --variant s --split-roles               user turn as input, assistant reply as output
  ./ingest.py --run <run_id> --dry-run                               plan only
  ./ingest.py --run <run_id> --delete                                drop this run's datapacks

Per question: datapack lme-<run_id>-<qid>, one Meko conversation per haystack session (date
order), one conversation_add_message per user+assistant pair with both roles named and the
session date first in the text and in metadata.session_date. Datapacks are created up front,
serially; pairs go in with --workers questions in flight, spread over MEKO_MCP_URLS if set. State in runs/longmemeval/<run_id>/state.json
after every pair; rerunning resumes. The question set is fixed on the first run.
"""

import argparse
import asyncio
import contextlib
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import data
from meko import AmbiguousWrite, ConversationGone, MekoError   # module level: ingest_one needs them too

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def select(qs, args):
    """Which questions this run covers. --questions > --sample > --per-type > everything."""
    if args.questions:
        want = set(args.questions.split(","))
        return [q for q in qs if q["question_id"] in want]
    per_type = {}
    if args.sample:
        per_type = {k: int(v) for k, v in (x.split("=") for x in args.sample.split(","))}
    elif args.per_type:
        per_type = {t: args.per_type for t in data.TYPES}
    if not per_type:
        return list(qs)
    pool = list(qs)
    if args.select == "random":
        random.Random(args.seed).shuffle(pool)
    out = []
    for t, n in per_type.items():
        picked = [q for q in pool if q["question_type"] == t][:n]
        if len(picked) < n:
            log(f"{t}: only {len(picked)} available, wanted {n}")
        out += picked
    return out


def save(path, state):
    path.write_text(json.dumps(state, indent=1))


async def settle(meko, dp, every=8, patience=2, max_wait=240):
    counts, started = [], time.time()
    while time.time() - started < max_wait:
        total, _ = await meko.memories(dp, meko.trace)
        counts.append(total)
        if len(counts) > patience and len(set(counts[-patience - 1:])) == 1:
            return total
        await asyncio.sleep(every)
    return counts[-1] if counts else 0


async def ingest_one(meko, q, rec, run, state_path, state, lock, split_roles=False):
    rec["status"] = "ingesting"
    sent = 0
    for sid, date_text, turns in data.sessions(q):
        iso = data.to_iso(date_text)
        pairs = data.pairs(turns)
        if sent + len(pairs) <= rec["sent"]:          # whole session already in
            sent += len(pairs)
            continue
        if sid not in rec["sessions"]:
            rec["sessions"][sid] = await meko.create_conversation(
                rec["datapack_id"], f"{q['question_id']} {sid}",
                {"source": "longmemeval", "run": run, "question_id": q["question_id"], "session_id": sid, "session_date": iso})
            async with lock:
                save(state_path, state)
        for i, pair in enumerate(pairs):
            if sent < rec["sent"]:                     # pair already in
                sent += 1
                continue
            text, output = data.pair_split(pair, date_text) if split_roles else (data.pair_text(pair, date_text), "")
            for attempt in range(4):
                try:
                    await meko.add_turn(rec["datapack_id"], rec["sessions"][sid], text, iso,
                                        f"lme:{run}:{q['question_id']}:{sid}:{i}", output=output)
                    break
                except AmbiguousWrite as e:
                    # The server may have stored this pair before the connection broke. Look before sending again:
                    # the session's conversation should now hold the pairs before this one, plus this one.
                    if await meko.landed(rec["datapack_id"], rec["sessions"][sid], i + 1):
                        log(f"{q['question_id']} {sid}: pair {i} landed despite {str(e)[:60]}; not resending")
                        break
                    if attempt == 3:
                        raise
                    log(f"{q['question_id']} {sid}: pair {i} not seen after {str(e)[:60]}; resending")
                except ConversationGone as e:
                    # Langfuse never stored this conversation; the turns already in it keep
                    # their own id, so remember it for the session mapping and open a new one.
                    if attempt == 3:
                        raise MekoError(f"session {sid}: {e}") from e
                    dead = rec.setdefault("dead_sessions", {})
                    dead[rec["sessions"].pop(sid)] = sid
                    log(f"{q['question_id']} {sid}: conversation lost, opening a new one ({e})")
                    rec["sessions"][sid] = await meko.create_conversation(
                        rec["datapack_id"], f"{q['question_id']} {sid}",
                        {"source": "longmemeval", "run": run, "question_id": q["question_id"],
                         "session_id": sid, "session_date": iso})
                    async with lock:
                        save(state_path, state)
            sent += 1
            rec["sent"] = sent
            async with lock:
                save(state_path, state)
    rec["memories"] = await settle(meko, rec["datapack_id"])
    rec["status"] = "done"
    if not rec["memories"]:
        log(f"{q['question_id']}: 0 memories after {rec['sent']} pairs — assistant-only content, or extraction is down")
    async with lock:
        save(state_path, state)


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--variant", default="oracle", choices=["oracle", "s"])
    ap.add_argument("--per-type", type=int, help="questions of each type")
    ap.add_argument("--sample", help="type=n,type=n")
    ap.add_argument("--questions", help="explicit question ids")
    ap.add_argument("--select", choices=["first", "random"], default="random")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--workers", type=int, default=4, help="questions in flight")
    ap.add_argument("--split-roles", action="store_true",
                    help="send the user turn as `input` and the assistant reply as `output` (the product path; the server "
                         "decides what to extract from the reply) instead of packing both speakers into `input`")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--delete", action="store_true")
    args = ap.parse_args()

    state_path = RUNS / args.run / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    qs = data.load(args.variant)
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.get("variant") != args.variant:
            sys.exit(f"run {args.run} was started on variant {state.get('variant')}")
        args.split_roles = state.get("roles") == "split"   # a resume keeps the shape it started with
        chosen = [q for q in qs if q["question_id"] in state["questions"]]
        for rec in state["questions"].values():
            if rec.get("status") == "ingesting":
                rec["status"] = "queued"
    else:
        chosen = select(qs, args)
        state = {"run": args.run, "variant": args.variant, "roles": "split" if args.split_roles else "packed", "questions": {
            q["question_id"]: {"type": q["question_type"], "abstention": data.is_abstention(q), "status": "queued",
                               "sent": 0, "total": sum(len(data.pairs(s)) for s in q["haystack_sessions"]),
                               "sessions": {}} for q in chosen}}
    by_id = {q["question_id"]: q for q in chosen}
    pairs_total = sum(r["total"] for r in state["questions"].values())
    log(f"run {args.run} · {args.variant} · {len(chosen)} questions · {pairs_total:,} pairs · "
        f"{'split roles (user as input, assistant as output)' if args.split_roles else 'both speakers packed in input'} · "
        f"{sum(1 for r in state['questions'].values() if r['status'] == 'done')} done")
    if args.dry_run:
        for t in data.TYPES:
            print(f"  {t:<28} {sum(1 for r in state['questions'].values() if r['type'] == t)}")
        return
    save(state_path, state)

    from auth import Auth, load_env
    from meko import Meko
    cfg = load_env()
    auth = Auth(cfg)
    async with contextlib.AsyncExitStack() as stack:
        # one client per MCP server replica; questions are dealt round-robin over them
        clients = [await stack.enter_async_context(Meko(u, auth, cfg["agent"])) for u in cfg["urls"]]
        meko = clients[0]
        if len(clients) > 1:
            log(f"{len(clients)} MCP servers: " + ", ".join(cfg["urls"]))
        if args.delete:
            for qid, rec in state["questions"].items():
                if rec.get("borrowed_from"):  # another run's datapack, reused read-only: never ours to drop
                    log(f"{qid}: datapack {rec.get('datapack_id')} belongs to {rec['borrowed_from']}; kept")
                    continue
                dp, _ = await meko._datapacks_named(f"lme-{args.run}-{qid}")
                if dp:
                    await meko.delete_datapack(dp)
                    log(f"deleted lme-{args.run}-{qid}")
                rec.update(status="queued", sent=0, sessions={}, memories=None)
                rec.pop("datapack_id", None)
            save(state_path, state)
            return

        todo = [qid for qid, r in state["questions"].items() if r["status"] != "done"]
        log(f"provisioning datapacks for {sum(1 for q in todo if 'datapack_id' not in state['questions'][q])} questions")
        for qid in todo:
            rec = state["questions"][qid]
            if "datapack_id" not in rec:
                try:
                    rec["datapack_id"] = await meko.create_datapack(f"lme-{args.run}-{qid}")
                except MekoError as e:
                    rec["status"], rec["error"] = "failed", str(e)[:200]
                    log(f"{qid}: datapack create FAILED — {str(e)[:120]}")
                save(state_path, state)
                await asyncio.sleep(1)  # datapack calls hit the API server's per-key rate limit
        todo = [qid for qid in todo if state["questions"][qid].get("datapack_id")]

        # Preflight: Meko keeps conversations as Langfuse traces, and Langfuse stores every
        # event in its blob store first. When that store is full it drops the event silently,
        # the conversation never exists, and every write to it answers not_found forever —
        # 336 questions died that way on 2026-09-28 before anyone noticed. One probe up front
        # turns a day of grinding into a message.
        probe_dp = state["questions"][todo[0]]["datapack_id"] if todo else None
        if probe_dp:
            cid = await meko.create_conversation(probe_dp, "preflight", {"source": "preflight", "run": args.run})
            for wait in (2, 3, 5, 10, 15, 30, 30):
                try:
                    await meko.call("conversation_get", read_only=True, conversation_id=cid,
                                    agent_id=cfg["agent"], datapack_id=probe_dp)
                    break
                except MekoError:
                    await asyncio.sleep(wait)
            else:
                sys.exit(f"preflight: conversation {cid} never became readable ~95 s after it was created.\n"
                         "Meko stores conversations as Langfuse traces; nothing can be ingested until that works.\n"
                         "Check the stack's disk (a full blob store drops the events silently), then rerun.")
            log("preflight ok: conversations are readable")

        lock = asyncio.Lock()
        gate = asyncio.Semaphore(args.workers)
        failed = 0

        async def one(qid, meko):
            nonlocal failed
            rec = state["questions"][qid]
            async with gate:
                try:
                    await ingest_one(meko, by_id[qid], rec, args.run, state_path, state, lock, args.split_roles)
                    log(f"{qid}: done · {rec['sent']} pairs · {rec['memories']} memories")
                except MekoError as e:
                    failed += 1
                    rec["status"] = "failed"
                    rec["error"] = str(e)[:200]
                    log(f"{qid}: FAILED at pair {rec['sent']} — {str(e)[:120]}")
                    async with lock:
                        save(state_path, state)

        started = time.time()
        await asyncio.gather(*(one(qid, clients[i % len(clients)]) for i, qid in enumerate(todo)))
        done = sum(1 for r in state["questions"].values() if r["status"] == "done")
        log(f"{done}/{len(state['questions'])} questions done · {failed} failed · {time.time() - started:.0f}s · {state_path}")
        sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
