#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=1.40", "httpx>=0.27"]
# ///
"""Phase 3 — answer each question from what was retrieved, then judge it.

  ./answer.py --run <run_id>                          official judge (gpt-4.1)
  ./answer.py --run <run_id> --judge mem0             mem0's lenient judge instead of the official one
  ./answer.py --run <run_id> --judge cognis           Lyzr Cognis's published grader
  ./answer.py --run <run_id> --model gpt-4.1 --ks 50  answer with a different model
  ./answer.py --run <run_id> --dry-run                print one prompt, call nothing

The answer model reads the memories and conversation turns retrieve.py stored, with the
question date as today. The judge sees question, gold, answer and returns yes/no.
Writes runs/longmemeval/<run_id>/answers.jsonl (resumable) and answer.json (what ran), then the report.
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import overrides
import prompts
from context import context_block, conversation_turns, human_date
from spans import Spans, llm_span

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def reasoning_model(model):
    return model.startswith(("gpt-5", "o1", "o3", "o4")) or "terra" in model


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--ks", help="subset of the ks in retrieval.jsonl")
    ap.add_argument("--model", default="gpt-5.6-terra", help="answer model")
    ap.add_argument("--judge", choices=["official", "mem0", "cognis"], default="official")
    ap.add_argument("--judge-model", default="gpt-4.1")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--prompts-file", help="JSON {NAME: text} of edited prompts to use for this run")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    applied = overrides.apply(args.prompts_file, {n: prompts for n in ("ANSWER_PROMPT", "OFFICIAL_JUDGE", "MEM0_JUDGE", "COGNIS_JUDGE")}) \
        if args.prompts_file else []
    if applied:
        log(f"prompt overrides from {args.prompts_file}: {', '.join(applied)}")

    ret_path = RUNS / args.run / "retrieval.jsonl"
    if not ret_path.exists():
        sys.exit(f"no {ret_path} — run retrieve.py first")
    rows = [json.loads(l) for l in ret_path.read_text().splitlines() if l]
    if args.ks:
        keep = {int(k) for k in args.ks.split(",")}
        rows = [r for r in rows if r["k"] in keep]
    out_path = RUNS / args.run / "answers.jsonl"
    have = {(r["qid"], r["k"]) for r in map(json.loads, out_path.read_text().splitlines())} if out_path.exists() else set()
    todo = [r for r in rows if (r["qid"], r["k"]) not in have]
    log(f"run {args.run} · {len(rows)} (question, k) rows · {len(todo)} to answer · "
        f"model={args.model} judge={'off' if args.no_judge else args.judge + '/' + args.judge_model}")
    if args.dry_run:
        r = todo[0] if todo else rows[0]
        print(prompts.answer_prompt(r, human_date(r["question_date"]))[:4000])
        return

    from auth import load_env
    load_env()
    from openai import AsyncOpenAI
    client = AsyncOpenAI()
    gate, lock = asyncio.Semaphore(args.workers), asyncio.Lock()
    out = out_path.open("a")

    spans = Spans(RUNS / args.run, "answer")

    async def ask(model, text, max_tokens, tag):
        """One model call; `tag` = (qid, call name, k), recorded in spans/<qid>.jsonl with prompt and raw reply."""
        kw = {} if reasoning_model(model) else {"temperature": 0}
        t0, params = time.time(), {"api": "chat.completions", "max_completion_tokens": max_tokens, **kw}
        try:
            r = await client.chat.completions.create(model=model, max_completion_tokens=max_tokens,
                                                     messages=[{"role": "user", "content": text}], **kw)
        except Exception as e:
            sp = llm_span(tag[1], tag[2], model, t0, params, None, text, err=f"{type(e).__name__}: {str(e)[:400]}")
            spans.write(tag[0], {**sp, "phase": "judge" if tag[1] == "judge" else "answer"})
            raise
        out = r.choices[0].message.content or ""
        spans.write(tag[0], {**llm_span(tag[1], tag[2], model, t0, params, None, text, r, out), "phase": "judge" if tag[1] == "judge" else "answer"})
        return out

    async def one(row):
        async with gate:
            today = human_date(row["question_date"])
            raw = await ask(args.model, prompts.answer_prompt(row, today), 2000 if reasoning_model(args.model) else 500,
                            (row["qid"], "answer", row["k"]))
            answer = prompts.final_answer(raw)
            verdict, judge_raw = None, None
            if not args.no_judge:
                judge_raw = await ask(args.judge_model, prompts.judge_prompt(args.judge, row, answer),
                                      prompts.judge_max_tokens(args.judge, reasoning_model(args.judge_model)),
                                      (row["qid"], "judge", row["k"]))
                verdict = prompts.judge_verdict(args.judge, judge_raw)
        result = {k: row[k] for k in ("qid", "type", "k", "question", "gold", "question_date", "abstention")}
        result.update(answer=answer, judge=verdict, judge_raw=(judge_raw or "")[-200:], hits=len(row["hits"]),
                      turns=len(conversation_turns(row.get("conversation"))), context_chars=len(context_block(row)))
        async with lock:
            out.write(json.dumps(result) + "\n")
            out.flush()

    started = time.time()
    await asyncio.gather(*(one(r) for r in todo))
    log(f"answered {len(todo)} in {time.time() - started:.0f}s")
    (RUNS / args.run / "answer.json").write_text(json.dumps({
        "finished": time.strftime("%Y-%m-%d %H:%M"), "answer_model": args.model,
        "temperature": None if reasoning_model(args.model) else 0, "prompt": "default",
        "judge": None if args.no_judge else args.judge, "judge_model": None if args.no_judge else args.judge_model,
        "prompts": prompts.fingerprints(args.judge), "prompt_overrides": applied, "rows": len(rows)}, indent=1))

    import report
    report.main_for(args.run)


if __name__ == "__main__":
    asyncio.run(main())
