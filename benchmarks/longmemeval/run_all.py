#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27"]
# ///
"""Run the whole LongMemEval benchmark against Meko, stopping at the first gate that fails.

  ./run_all.py --run cloud1                                all 500 questions of the S variant
  ./run_all.py --run cloud1                                run again after a stop: finished stages are skipped
  ./run_all.py --run trial --per-type 10                   a balanced 60-question sample (its own run id)
  ./run_all.py --run ssa --sample single-session-assistant=56 --split-roles
  ./run_all.py --run cloud1 --from retrieve                start at a stage (earlier ones are assumed done)
  ./run_all.py --run cloud1 --only report                  one stage
  ./run_all.py --list                                      the stages

Needs a filled-in .env (see .env.example) and the dataset (datasets/longmemeval/fetch.sh). The variant, the
question set and the ingest shape are fixed when a run is created; a rerun of the same --run keeps them.
Writes runs/longmemeval/<run>/ (pipeline.json = stage status, result.json = the outcome). Run it with nohup
if your shell can be interrupted: it is resumable, so a rerun picks up where it stopped.

Stages and their gates (a stage that fails stops the run, and says why):
  preflight       .env keys, dataset, models, Meko, no leftover datapacks, and whether the server accepts the
                  benchmark's conversation gate
  ingest          every haystack session of every question sent, one datapack per question; reruns itself
                  after a crash (resumes from state.json). The full S variant is 124,342 pairs
  verify-ingest   every question done with every pair sent and memories extracted; the server holds the
                  dataset's pair count in each question's last session
  index           the stored turns are embedded: with MEKO_DB_URL set, embed them here (a self-hosted stack
                  whose database has no worker for it); otherwise wait until the server has (wait_index.py)
  retrieve        k=25 memories and conversation turns for every question
  verify-retrieve no failed searches, one row per question, 25 memories per question, the conversation tier
                  reaching nearly every question when the gate override is on
  answer          answer with gpt-5.6-terra, judge with the paper's per-type templates on gpt-4.1-2025-04-14.
                  This is the paid stage
  report          report.md, the comparison table, and result.json (five-type accuracy against the target, and
                  recall@k: the share of questions whose every evidence session is among the k memories)
"""

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))
RUNS = HERE.parents[1] / "runs" / "longmemeval"
LOCOMO = HERE.parent / "locomo"   # embed_turns.py lives there and takes any run's state.json

STAGES = ["preflight", "ingest", "verify-ingest", "index", "retrieve", "verify-retrieve", "answer", "report"]
K = 25
ANSWER_MODEL, JUDGE_MODEL = "gpt-5.6-terra", "gpt-4.1-2025-04-14"
# docs/replication-longmemeval.md: accuracy over the five types measured with the shipped prompt (444 questions,
# S variant, k=25) and its 95% sampling interval. SS-Assistant is reported beside it, never pooled into it.
TARGET_ACC, TARGET_BAND = 88.3, 3.0
FIVE = ["SS-User", "SS-Pref", "KU", "Temporal", "Multi"]


class GateFailed(RuntimeError):
    pass


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def sh(script, *args, check=True, cwd=None):
    log("$ " + " ".join([script, *args]))
    r = subprocess.run([str((cwd or HERE) / script), *args])
    if check and r.returncode:
        raise GateFailed(f"{script} exited with {r.returncode}")
    return r.returncode


class Pipeline:
    def __init__(self, run, a):
        self.run, self.dir, self.a = run, RUNS / run, a
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "pipeline.json"
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {"stages": {}}
        cfg = self.dir / "run.json"
        if not cfg.exists():  # what this run was asked for, for status.py / calls.py / merge.py
            sample = (a.questions and f"questions {a.questions}") or a.sample or (a.per_type and f"{a.per_type} per type") or "all 500"
            cfg.write_text(json.dumps({"started": time.strftime("%Y-%m-%d %H:%M"), "variant": a.variant, "sample": sample,
                                       "ks": str(K), "context": "memories+turns", "answer_model": ANSWER_MODEL,
                                       "judge": "official", "judge_model": JUDGE_MODEL,
                                       "roles": "split" if a.split_roles else "packed", "driver": "run_all.py"}, indent=1))

    def done(self, stage):
        return self.state["stages"].get(stage, {}).get("status") == "done"

    def mark(self, stage, status, **extra):
        self.state["stages"][stage] = {"status": status, "at": time.strftime("%Y-%m-%d %H:%M:%S"), **extra}
        self.path.write_text(json.dumps(self.state, indent=1))

    def json(self, name):
        p = self.dir / name
        return json.loads(p.read_text()) if p.exists() else {}

    @property
    def variant(self):
        return self.json("state.json").get("variant") or self.a.variant

    @property
    def gate_override(self):
        return bool(self.json("preflight.json").get("gate_override"))


# -- stages --------------------------------------------------------------------

def stage_preflight(p):
    sh("preflight.py", "--run", p.run, "--variant", p.variant)


def ingest_finished(p):
    qs = p.json("state.json").get("questions", {})
    return bool(qs) and all(v.get("status") == "done" for v in qs.values())


def stage_ingest(p):
    """Rerun ingest until every question is done. The server can drop connections or answer 502 under load;
    ingest saves its position after every pair, so each rerun continues where the last stopped."""
    a = p.a
    sel = (["--questions", a.questions] if a.questions else ["--sample", a.sample] if a.sample
           else ["--per-type", str(a.per_type)] if a.per_type else [])
    for attempt in range(1, 31):
        new = not (p.dir / "state.json").exists()
        args = ["--run", p.run, "--variant", p.variant, "--workers", str(a.workers), "--select", a.select, "--seed", str(a.seed)] + sel
        if a.split_roles and new:   # a resume keeps the shape the run started with; ingest.py reads it from state.json
            args.append("--split-roles")
        log(f"ingest attempt {attempt}")
        sh("ingest.py", *args, check=False)
        if ingest_finished(p):
            return
        time.sleep(30)
    raise GateFailed("ingest did not finish in 30 attempts; see the log above and runs/longmemeval/%s/state.json" % p.run)


async def server_counts(p):
    """(checked, bad): for every question without a lost conversation, the server's message count of its last
    session against the dataset's pair count for that session."""
    import data
    from auth import Auth, load_env
    from meko import Meko, MekoError
    cfg = load_env()
    state = p.json("state.json")
    qs = {q["question_id"]: q for q in data.load(state["variant"]) if q["question_id"] in state["questions"]}
    checks = []
    for qid, rec in state["questions"].items():
        if rec.get("dead_sessions") or qid not in qs:  # pairs split over a lost and a new conversation: a count says nothing
            continue
        sid, _, turns = data.sessions(qs[qid])[-1]
        cid = rec.get("sessions", {}).get(sid)
        if cid:
            checks.append((qid, sid, cid, len(data.pairs(turns)), rec["datapack_id"]))
    sem, bad = asyncio.Semaphore(8), []
    async with Meko(cfg["url"], Auth(cfg), cfg["agent"]) as meko:
        async def one(qid, sid, cid, want, dp):
            async with sem:
                got = None
                for attempt in range(5):  # a read is safe to repeat
                    try:
                        got = await meko.message_count(dp, cid)
                        break
                    except MekoError:
                        await asyncio.sleep(2 ** attempt)
                if got != want:
                    bad.append((qid, sid, want, got))
        await asyncio.gather(*(one(*c) for c in checks))
    return len(checks), bad


def stage_verify_ingest(p):
    state = p.json("state.json")
    qs = state.get("questions", {})
    problems = [f"{qid}: status {r.get('status')}, sent {r.get('sent')} of {r.get('total')}"
                for qid, r in qs.items() if r.get("status") != "done" or r.get("sent") != r.get("total")]
    if problems:
        raise GateFailed("ingest is incomplete: " + "; ".join(problems[:8]) + (" …" if len(problems) > 8 else ""))
    empty = [qid for qid, r in qs.items() if not r.get("memories")]
    if empty:
        raise GateFailed(f"{len(empty)} questions ended with no memories (extraction not running on the server?): {empty[:8]}")
    log(f"{len(qs)} questions done · {sum(r['sent'] for r in qs.values()):,} pairs sent · "
        f"{sum(r.get('memories') or 0 for r in qs.values()):,} memories")
    for attempt in range(1, 5):  # a count read right after ingest can lag the writes; a count that stays wrong is a real gap
        checked, bad = asyncio.run(server_counts(p))
        log(f"server holds the expected pair count for {checked - len(bad)}/{checked} checked sessions (the last session of each question)")
        if not bad:
            return
        time.sleep(30)
    raise GateFailed(f"{len(bad)} sessions hold a different number of pairs than the dataset (question, session, expected, found): {bad[:8]}"
                     " . More than expected means a pair was written twice; fewer, a write was lost.")


def stage_index(p):
    from auth import load_env
    load_env()
    if os.environ.get("MEKO_DB_URL"):
        log("MEKO_DB_URL is set: embedding the stored turns directly (for a stack whose database has no embedding worker)")
        state = str(p.dir / "state.json")
        if subprocess.run([str(LOCOMO / "embed_turns.py"), "--state", state]).returncode:
            raise GateFailed("embed_turns.py failed; see above")
        r = subprocess.run([str(LOCOMO / "embed_turns.py"), "--state", state, "--dry-run"], capture_output=True, text=True)
        log((r.stdout.strip().splitlines() or ["(no output)"])[-1])
        if not re.search(r"\b0 turns without embeddings", r.stdout):
            raise GateFailed("turns are still missing embeddings after embed_turns.py; rerun from index")
        (p.dir / "wait_index.json").write_text(json.dumps({"complete": True, "embedded_by": "embed_turns.py", "probes_missing": 0}))
        return
    import wait_index
    done, passes, secs, missing = asyncio.run(wait_index.wait(p.run))
    (p.dir / "wait_index.json").write_text(json.dumps({"complete": done, "passes": passes, "seconds": round(secs), "probes_missing": missing}))
    if not done:
        raise GateFailed("the conversation index was still changing after the maximum wait; rerun from index later")


def stage_retrieve(p):
    args = ["--run", p.run, "--ks", str(K), "--workers", "6"]
    if p.gate_override:
        args += ["--conversation-hit-distance", "2.0"]
    else:
        log("WARNING: this server has no conversation_hit_distance argument; using its default gate (0.35). "
            "Conversation context will reach only a fraction of the questions and the result is not comparable with the target.")
    sh("retrieve.py", *args)


def stage_verify_retrieve(p):
    from context import conversation_turns
    rows = [json.loads(l) for l in (p.dir / "retrieval.jsonl").read_text().splitlines() if l]
    rows = [r for r in rows if r["k"] == K]
    meta = p.json("retrieve.json")
    n_q = len(p.json("state.json").get("questions", {}))
    problems = []
    if meta.get("failed"):
        problems.append(f"{meta['failed']} searches failed")
    if len(rows) != n_q:
        problems.append(f"{len(rows)} retrieval rows at k={K}, expected {n_q}")
    if rows:
        mem = sum(len(r["hits"]) for r in rows) / len(rows)
        turns = [len(conversation_turns(r.get("conversation"))) for r in rows]
        log(f"memories per question {mem:.1f} · conversation turns per question {sum(turns) / len(turns):.1f} · "
            f"{sum(1 for t in turns if not t)} questions with no turns")
        if p.variant == "s" and mem < K - 1:
            problems.append(f"only {mem:.1f} memories per question; the memory search is returning fewer than asked for")
        if p.gate_override and sum(1 for t in turns if not t) > 0.01 * len(rows):
            problems.append("more than 1% of questions got no conversation turns")
    if problems:
        raise GateFailed("; ".join(problems))


def stage_answer(p):
    sh("answer.py", "--run", p.run, "--ks", str(K), "--model", ANSWER_MODEL,
       "--judge", "official", "--judge-model", JUDGE_MODEL, "--workers", "16")


def stage_report(p):
    from published import LME_N
    from report import SHORT
    sh("report.py", "--run", p.run)
    sh("compare.py", "--run", p.run, "--k", str(K), check=False)
    state = p.json("state.json")
    rows = [json.loads(l) for l in (p.dir / "answers.jsonl").read_text().splitlines() if l]
    rows = [r for r in rows if r["k"] == K]
    n_q = len(state.get("questions", {}))
    if len(rows) != n_q or any(r.get("judge") is None for r in rows):
        raise GateFailed(f"{len(rows)} judged answers at k={K}, expected {n_q}")
    by = {}
    for r in rows:
        by.setdefault(SHORT[r["type"]], []).append(int(bool(r["judge"])))
    per = {t: round(100 * sum(v) / len(v), 1) for t, v in by.items()}
    acc = lambda rs: round(100 * sum(int(bool(r["judge"])) for r in rs) / len(rs), 1) if rs else None
    five = [r for r in rows if SHORT[r["type"]] in FIVE]
    full_five = state.get("variant") == "s" and all(len(by.get(t, [])) == LME_N[t] for t in FIVE)
    within = bool(full_five and p.gate_override and abs(acc(five) - TARGET_ACC) <= TARGET_BAND)
    retrieval = (p.json("report.json").get("by_k", {}).get(str(K), {}).get("retrieval", {}))
    recall = {t: (None if c.get("full") is None else round(100 * c["full"], 1)) for t, c in retrieval.items()}
    result = {"run": p.run, "finished": time.strftime("%Y-%m-%d %H:%M"), "variant": state.get("variant"),
              "roles": state.get("roles", "packed"), "questions": n_q, "k": K,
              "accuracy_all": acc(rows), "accuracy_five_types": acc(five), "accuracy_ss_assistant": per.get("SS-Assistant"),
              "per_type": per, "abstention_accuracy": acc([r for r in rows if r.get("abstention")]),
              "recall_at_k_all": recall.get("All"), "recall_at_k_per_type": {t: v for t, v in recall.items() if t != "All"},
              "target": f"{TARGET_ACC} +/- {TARGET_BAND} over the five types, 444 questions, S variant, k={K} (docs/replication-longmemeval.md)",
              "target_applies": full_five, "within_target_band": within,
              "conversation_gate": "2.0 (benchmark)" if p.gate_override else "server default 0.35 (override not available)",
              "index_probes_missing": p.json("wait_index.json").get("probes_missing")}
    (p.dir / "result.json").write_text(json.dumps(result, indent=1))
    print("\n" + json.dumps(result, indent=1))
    if not p.gate_override:
        print("\nNOTE: this server does not accept the conversation_hit_distance argument, so this result is not comparable "
              "with the published target. It measures what Meko returns with its default conversation gate.")
    elif not full_five:
        print("\nNOTE: the target applies to the full S run (all five types, 444 questions); this run is a sample, so the "
              "numbers above are measured but not compared.")
    elif not within:
        print(f"\nNOTE: five-type accuracy {acc(five)} is outside {TARGET_ACC} +/- {TARGET_BAND}. Run-to-run variation is real: "
              "gpt-5.6-terra has no dated snapshot and memory extraction is not deterministic (docs/replication-longmemeval.md). "
              "Report this number as measured.")
    if "SS-Assistant" in per and state.get("roles") != "split":
        print("\nNOTE: SS-Assistant was measured with both speakers packed into `input`; the product shape is --split-roles on a "
              "server that extracts from the assistant turn (docs/longmemeval.md).")


FUNCS = {"preflight": stage_preflight, "ingest": stage_ingest, "verify-ingest": stage_verify_ingest, "index": stage_index,
         "retrieve": stage_retrieve, "verify-retrieve": stage_verify_retrieve, "answer": stage_answer, "report": stage_report}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="a name for this run; its files go in runs/longmemeval/<run>/")
    ap.add_argument("--variant", default="s", choices=["oracle", "s"], help="s (published numbers) or oracle (evidence sessions only)")
    ap.add_argument("--per-type", type=int, help="questions of each type (a sample; the target applies to the full run)")
    ap.add_argument("--sample", help="type=n,type=n")
    ap.add_argument("--questions", help="explicit question ids")
    ap.add_argument("--select", choices=["first", "random"], default="random")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--split-roles", action="store_true",
                    help="send the user turn as `input` and the assistant reply as `output` (the product shape) instead of "
                         "packing both speakers into `input`; needs a memory server that extracts from the assistant turn")
    ap.add_argument("--workers", type=int, default=4, help="questions ingested at a time")
    ap.add_argument("--from", dest="start", choices=STAGES, help="start at this stage")
    ap.add_argument("--only", choices=STAGES, help="run just this stage")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list or not args.run:
        print("\n".join(STAGES))
        return 0 if args.list else 2
    p = Pipeline(args.run, args)
    todo = [args.only] if args.only else STAGES[STAGES.index(args.start):] if args.start else STAGES
    (p.dir / "pipeline.pid").write_text(str(os.getpid()))  # status.py reads it to say whether the run is live
    try:
        for stage in todo:
            if p.done(stage) and not (args.only or args.start):
                log(f"{stage}: done earlier, skipping")
                continue
            log(f"=== {stage}")
            started = time.time()
            p.mark(stage, "running")
            try:
                FUNCS[stage](p)
            except GateFailed as e:
                p.mark(stage, "failed", reason=str(e))
                log(f"GATE FAILED at {stage}: {e}")
                log(f"fix the cause, then rerun: ./run_all.py --run {args.run}")
                return 1
            except Exception as e:  # noqa: BLE001  a crash is recorded like a failed gate, so a rerun knows where it stopped
                p.mark(stage, "failed", reason=f"{type(e).__name__}: {str(e)[:300]}")
                log(f"CRASHED at {stage}: {type(e).__name__}: {e}")
                log(f"fix the cause, then rerun: ./run_all.py --run {args.run}")
                raise
            p.mark(stage, "done", seconds=round(time.time() - started))
        log("all stages passed" if not args.only else f"{args.only} passed")
        return 0
    finally:
        (p.dir / "pipeline.pid").unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
