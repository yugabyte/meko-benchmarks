#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""A LongMemEval run next to the published accuracies (Cognis paper, Table 9).

  ./compare.py --run <run_id>            largest k in the run's report
  ./compare.py --run <run_id> --k 25
  ./compare.py --run <run_id> --markdown
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from tables import RULE, Table

RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"
COLS = ["SS-User", "SS-Assistant", "SS-Pref", "KU", "Temporal", "Multi", "Overall"]

from published import LME

# common/published.py: Cognis Table 8/9/10 rows, Zep, SuperMemory, Mem0 2026 (self-reports marked there).
PUBLISHED = {name: [row["by"][c] for c in COLS[:-1]] + [row["overall"]] for name, row in LME.items()}
CAVEATS = [
    "Published rows: each system's own answer model and judge model (named in common/published.py); Cognis uses the official",
    "per-type templates on gpt-4.1, Mem0 2026 its own unified judge; vendor pages are self-reports. This run: cleaned",
    "LongMemEval_S/oracle, the judge and answer model in answer.json. Same questions and types; the decimals are not comparable.",
]
GREEN, RED, END = "\x1b[32m", "\x1b[31m", "\x1b[0m"


def delta(meko, best, colour):
    if meko is None or not best:
        return "–"
    d = (meko - best) / best * 100
    text = f"{'+' if d >= 0 else '−'}{abs(d):.1f}%"
    return f"{GREEN if d >= 0 else RED}{text}{END}" if colour else text


def build(run, k, colour):
    s = json.loads((RUNS / run / "report.json").read_text())
    ks = sorted(s["by_k"], key=int)
    k = str(k) if k else ks[-1]
    byk = s["by_k"][k]
    meko = [byk["accuracy"].get(c) for c in COLS[:-1]] + [byk.get("accuracy_all")]
    meko = [None if v is None else v * 100 for v in meko]
    best = [max(r[i] for r in PUBLISHED.values()) for i in range(len(COLS))]
    rows = [[name] + [f"{v:.1f}" for v in vals] for name, vals in PUBLISHED.items()]
    rows += [RULE, [f"Meko · {run} · k={k}"] + ["–" if v is None else f"{v:.1f}" for v in meko], RULE,
             ["Δ vs best"] + [delta(m, b, colour) for m, b in zip(meko, best)]]
    return Table(f"LongMemEval: run {run} against published systems (accuracy %, k={k})", ["Method"] + COLS, rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--k", type=int)
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--color", action="store_true")
    a = ap.parse_args()
    if not (RUNS / a.run / "report.json").exists():
        sys.exit(f"no report for run {a.run} yet")
    t = build(a.run, a.k, colour=not a.markdown and (a.color or sys.stdout.isatty()))
    print(t.markdown() if a.markdown else t.boxed())
    print("\n" + ("\n".join(CAVEATS) if not a.markdown else " ".join(CAVEATS)))


if __name__ == "__main__":
    main()
