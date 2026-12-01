#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27"]
# ///
"""Wait until the server has indexed every ingested turn, so retrieval does not start early.

  ./wait_index.py --run cloud1
  ./wait_index.py --run cloud1 --interval 120 --max-wait 120

Meko embeds conversation turns in background workers, after conversation_add_message returns. A search
that starts before they finish runs over a partial index and the conversation tier misses the evidence
(see benchmarks/locomo/wait_index.py for the measurement). Nothing in the API reports the queue, so this
probes it directly.

Probe: the last pair of the last ingested session of every question (one per datapack, 500 on the full S
run), searched by its own text. An embedded pair comes back as the closest hit at distance ~0, well inside
any gate; one that is not embedded does not come back at all.

Not every probe is found even on a finished index: a few percent of turns are not returned by their own
exact text, with the same turn found on one pass and not on another. So the test is not "all found". The
index counts as complete when at least 90% of probes are found AND the set of missing probes is the same
on two passes in a row: a filling index keeps changing between passes, a finished one does not. The final
missing count is recorded in wait_index.json.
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

RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def probes(state):
    """(question_id, datapack_id, session_id, text): the last pair of the last ingested session of each question,
    in the shape the ingest sent it (both speakers packed into the input, or the user turn alone with --split-roles)."""
    split = state.get("roles") == "split"
    qs = {q["question_id"]: q for q in data.load(state["variant"]) if q["question_id"] in state["questions"]}
    out = []
    for qid, rec in state["questions"].items():
        if not rec.get("datapack_id") or not rec.get("sessions") or qid not in qs:
            continue
        for sid, date_text, turns in reversed(data.sessions(qs[qid])):
            if sid in rec["sessions"] and turns:
                pair = data.pairs(turns)[-1]
                text = data.pair_split(pair, date_text)[0] if split else data.pair_text(pair, date_text)
                out.append((qid, rec["datapack_id"], sid, text))
                break
    return out


async def one_pass(meko, agent, plan, workers=8):
    gate, missing = asyncio.Semaphore(workers), []

    async def probe(qid, dp, session, text):
        async with gate:
            r = await meko.call("context_search", read_only=True, query=text[:1500], conversation_id=uuid.uuid4().hex,
                                datapack_id=dp, agent_id=agent, limit=10, force_source="conversation")
            hits = ((r.get("results") or {}).get("conversation") or {}).get("hits") or []
            needle = text[:80]
            if not any(needle in (h.get("content") or "") for h in hits):
                missing.append((qid, session))

    await asyncio.gather(*(probe(*p) for p in plan))
    return missing


async def wait(run, interval=120, max_wait=120, need=2, floor=0.9):
    """Returns (complete, passes, seconds, missing). Importable by run_all.py."""
    from auth import Auth, load_env
    from meko import Meko
    state = json.loads((RUNS / run / "state.json").read_text())
    plan = probes(state)
    if not plan:
        return False, 0, 0.0, 0
    cfg, started, streak, passes, prev = load_env(), time.time(), 0, 0, None
    log(f"probing {len(plan)} questions (the last pair of each one's last session, searched by its own text)")
    async with Meko(cfg["url"], Auth(cfg), cfg["agent"]) as meko:
        while True:
            missing = await one_pass(meko, cfg["agent"], plan)
            passes += 1
            now = frozenset(missing)
            level = (len(plan) - len(now)) / len(plan)
            streak = streak + 1 if (prev is not None and now == prev and level >= floor) else (1 if level >= floor and prev is None else 0)
            prev = now
            log(f"pass {passes}: {len(plan) - len(missing)}/{len(plan)} found"
                + (f" · missing {sorted(q for q, _ in missing)[:12]}{'…' if len(missing) > 12 else ''}" if missing else "")
                + f" · stable passes in a row {streak}/{need}")
            if streak >= need:
                return True, passes, time.time() - started, len(missing)
            if time.time() - started + interval > max_wait * 60:
                return False, passes, time.time() - started, len(missing)
            await asyncio.sleep(interval)


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--interval", type=int, default=120, help="seconds between passes")
    ap.add_argument("--max-wait", type=int, default=120, help="give up after this many minutes")
    args = ap.parse_args()
    done, passes, secs, missing = await wait(args.run, args.interval, args.max_wait)
    log(("index complete" if done else "index NOT complete") + f" after {passes} passes, {secs:.0f}s")
    (RUNS / args.run / "wait_index.json").write_text(json.dumps(
        {"finished": time.strftime("%Y-%m-%d %H:%M"), "complete": done, "passes": passes, "seconds": round(secs), "probes_missing": missing}, indent=1))
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
