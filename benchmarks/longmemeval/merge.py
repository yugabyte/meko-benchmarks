#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Merge LongMemEval runs that cover different question types into one run, so one configuration split across
runs (or machines) reads as one result.

  ./merge.py --run lme-five-types --from s-ku,s-tm2,.import/s-ssu-ssp --scope "five types, SS-Assistant left out by decision"

Each source is a run id under runs/longmemeval/ (or a path relative to it). The sources must not share a question.
Writes runs/longmemeval/<run>/ with retrieval.jsonl, answers.jsonl, state.json, run.json and answer.json joined from
the sources, then the usual report. The sources are left as they are.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
RUNS = Path(__file__).resolve().parents[2] / "runs" / "longmemeval"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--from", dest="sources", required=True, help="comma-separated source runs")
    ap.add_argument("--scope", default="", help="what the merged run covers, in words")
    a = ap.parse_args()
    srcs = [RUNS / s.strip() for s in a.sources.split(",") if s.strip()]
    for s in srcs:
        for f in ("retrieval.jsonl", "answers.jsonl", "state.json", "answer.json"):
            if not (s / f).exists():
                sys.exit(f"{s}: no {f}")
    out = RUNS / a.run
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} exists; pick a new run id")
    out.mkdir(parents=True, exist_ok=True)
    seen, questions, ret, ans, infos, cfgs = {}, {}, [], [], [], []
    for s in srcs:
        st = json.loads((s / "state.json").read_text())
        for qid, rec in st.get("questions", {}).items():
            if qid in seen:
                sys.exit(f"question {qid} is in both {seen[qid]} and {s.name}")
            seen[qid] = s.name
            questions[qid] = rec
        ret += [l for l in (s / "retrieval.jsonl").read_text().splitlines() if l.strip()]
        ans += [l for l in (s / "answers.jsonl").read_text().splitlines() if l.strip()]
        infos.append(json.loads((s / "answer.json").read_text()))
        cfgs.append(json.loads((s / "run.json").read_text()) if (s / "run.json").exists() else {})
    for key in ("answer_model", "judge", "judge_model"):
        vals = {i.get(key) for i in infos}
        if len(vals) > 1:
            print(f"warning: sources differ in {key}: {sorted(map(str, vals))}")
    variant = json.loads((srcs[0] / "state.json").read_text()).get("variant")
    (out / "state.json").write_text(json.dumps({"run": a.run, "variant": variant, "questions": questions}, indent=1))
    (out / "retrieval.jsonl").write_text("\n".join(ret) + "\n")
    (out / "answers.jsonl").write_text("\n".join(ans) + "\n")
    names = [s.name for s in srcs]
    first = cfgs[0]
    (out / "run.json").write_text(json.dumps({
        "started": min(c.get("started", "") for c in cfgs if c.get("started")) if any(c.get("started") for c in cfgs) else "",
        "variant": variant, "sample": a.scope or f"merged from {', '.join(names)}", "ks": first.get("ks"),
        "context": first.get("context"), "answer_model": infos[0].get("answer_model"), "judge": infos[0].get("judge"),
        "judge_model": infos[0].get("judge_model"), "scope": a.scope, "merged_from": names}, indent=1))
    (out / "answer.json").write_text(json.dumps({**infos[0], "finished": max(i.get("finished", "") for i in infos),
                                                 "rows": len(ans), "merged_from": names}, indent=1))
    import report
    report.main_for(a.run)
    print(f"merged {len(questions)} questions from {', '.join(names)} into {a.run}")


if __name__ == "__main__":
    main()
