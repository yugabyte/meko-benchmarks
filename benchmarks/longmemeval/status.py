#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Where a LongMemEval run is, per question type.

  ./status.py --run <run_id>
  ./status.py --run <run_id> --watch 10

Progress bars per phase, throughput and ETA for the ingest (from the last half hour of samples,
kept in status.samples so a one-shot call sees them too), the per-type table, and the questions
in flight or failed.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from tables import Table

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"
TYPES = ["single-session-user", "single-session-assistant", "single-session-preference",
         "knowledge-update", "temporal-reasoning", "multi-session"]
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def rows_of(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l] if path.exists() else []


def bar(done, total, width=24):
    filled = int(width * done / total) if total else 0
    return "█" * filled + "░" * (width - filled) + f" {100 * done / total:3.0f}%" if total else "–"


def alive(d):
    try:
        os.kill(int((d / "pipeline.pid").read_text()), 0)
        return True
    except (OSError, ValueError):
        return False


def rate(d, sent, window=1800):
    """Pairs per minute over the last `window` seconds of (time, sent) samples."""
    path = d / "status.samples"
    now = time.time()
    samples = [tuple(map(float, l.split())) for l in path.read_text().splitlines() if l] if path.exists() else []
    samples = [x for x in samples if now - x[0] <= window and x[1] <= sent] + [(now, float(sent))]
    path.write_text("".join(f"{t:.0f} {n:.0f}\n" for t, n in samples))
    while len(samples) > 2 and samples[0][1] == samples[1][1]:   # idle prefix (provisioning) would drag the rate down
        samples.pop(0)
    span = samples[-1][0] - samples[0][0]
    return 60 * (samples[-1][1] - samples[0][1]) / span if span >= 30 else None


def eta(remaining, per_min):
    if not per_min:
        return "–"
    mins = remaining / per_min
    return f"{mins / 60:.1f} h" if mins >= 90 else f"{mins:.0f} min"


def render(run, tick):
    d = RUNS / run
    state = json.loads((d / "state.json").read_text())
    qs = state["questions"]
    cfg = json.loads((d / "run.json").read_text()) if (d / "run.json").exists() else {}
    ret, ans = rows_of(d / "retrieval.jsonl"), rows_of(d / "answers.jsonl")
    ks = sorted({r["k"] for r in ret}) or [None]
    k_show = ks[-1]
    pairs_sent, pairs_total = sum(r["sent"] for r in qs.values()), sum(r["total"] for r in qs.values())
    n_done = sum(1 for r in qs.values() if r["status"] == "done")
    n_failed = sum(1 for r in qs.values() if r["status"] == "failed")
    live = alive(d)
    per_min = rate(d, pairs_sent) if pairs_sent < pairs_total and live else None
    started = cfg.get("started")
    head = f"{SPIN[tick % len(SPIN)] if live else '■'} Run {run} · LongMemEval {state.get('variant')} · {time.strftime('%H:%M:%S', time.gmtime())} UTC"
    head += f" · {'live' if live else 'not running'}" + (f" · started {started}" if started else "")
    lines = [head,
             f"  ingest    {bar(pairs_sent, pairs_total)}  {pairs_sent:,}/{pairs_total:,} pairs · {n_done}/{len(qs)} questions"
             + (f" · {n_failed} failed" if n_failed else "")
             + (f" · {per_min:.0f} pairs/min · ETA {eta(pairs_total - pairs_sent, per_min)}" if per_min else ""),
             f"  retrieve  {bar(len({r['qid'] for r in ret}), len(qs))}  {len({r['qid'] for r in ret})}/{len(qs)} questions · ks {ks if ks != [None] else '–'}",
             f"  answer    {bar(len(ans), len(ret))}  {len(ans)}/{len(ret)} rows", ""]
    table = []
    for t in TYPES + ["abstention"]:
        ids = [q for q, r in qs.items() if (r.get("abstention") if t == "abstention" else r["type"] == t and not r.get("abstention"))]
        if not ids:
            continue
        done = sum(1 for q in ids if qs[q]["status"] == "done")
        failed = sum(1 for q in ids if qs[q]["status"] == "failed")
        mem = sum(qs[q].get("memories") or 0 for q in ids)
        got = len({r["qid"] for r in ret if r["qid"] in ids})
        judged = [a["judge"] for a in ans if a["qid"] in ids and a["k"] == k_show and a["judge"] is not None]
        acc = f"{100 * sum(judged) / len(judged):.0f}%" if judged else "–"
        table.append([t, str(len(ids)), f"{done}/{len(ids)}" + (f" ({failed} failed)" if failed else ""), str(mem), str(got),
                      f"{sum(1 for a in ans if a['qid'] in ids and a['k'] == k_show)}", acc])
    lines.append(Table(None, ["type", "questions", "ingested", "memories", "retrieved", f"answered@k={k_show}", "accuracy so far"], table).boxed())
    active = [(q, r) for q, r in qs.items() if r["status"] in ("ingesting", "failed")]
    if active:
        rows = [[q, r["type"].replace("single-session-", "ss-"), r["status"], f"{r['sent']}/{r['total']}", str(len(r.get("sessions", {}))),
                 (r.get("error") or "")[:60]] for q, r in active[:16]]
        n_bad = sum(1 for _, r in active if r["status"] == "failed")
        title = f"in flight ({len(active) - n_bad})" + (f" · failed ({n_bad})" if n_bad else "")
        lines += ["", Table(title, ["question", "type", "status", "pairs", "sessions", "error"], rows).boxed()]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--watch", type=int, metavar="SECONDS")
    args = ap.parse_args()
    tick = 0
    while True:
        out = render(args.run, tick)
        if not args.watch:
            print(out)
            break
        print("\033[2J\033[H" + out + f"\n\nrefreshing every {args.watch}s · Ctrl-C to leave (the run keeps going)", flush=True)
        tick += 1
        try:
            time.sleep(args.watch)
        except KeyboardInterrupt:
            print()
            break


if __name__ == "__main__":
    main()
