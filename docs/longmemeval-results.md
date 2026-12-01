# LongMemEval results

As of 24 November 2026. Every number comes from a run directory named below; reports for the runs we keep are under [runs/longmemeval/](runs/longmemeval/).

500 questions of the S variant (cleaned release), each with its own haystack of about 45 dated sessions, 124,342 user+assistant pairs in all. Scored with the paper's per-type yes/no judge on gpt-4.1. Every run here: memory extraction with `gpt-5.6-terra` in the stack, the stored turns embedded and in the context next to the k memories, gpt-5.6-terra answers.

## Five types, 444 questions

Single-session-assistant is measured separately (next section). The other five types were ingested once (one datapack per question) and answered twice: with the prompt the harness shipped until 2026-10-16, and with the prompt it ships now.

| type | n | k = 10 | k = 25 | k = 50 | k = 25, shipped prompt |
|---|---|---|---|---|---|
| SS-User | 70 | 95.7 | 97.1 | 97.1 | 97.1 |
| SS-Preference | 30 | 76.7 | 83.3 | 73.3 | 73.3 |
| Knowledge update | 78 | 89.7 | 87.2 | 84.6 | **94.9** |
| Temporal reasoning | 133 | 84.2 | 91.0 | 91.0 | 91.7 |
| Multi-session | 133 | 71.4 | 78.9 | 78.2 | 79.7 |
| **Five types, 444 questions** | 444 | 82.7 | 87.2 | 85.8 | **88.3** |
| abstention questions (30, inside the types) | 30 | 90.0 | 86.7 | 86.7 | 80.0 |

The first three columns are run `lme-five-types` (the earlier prompt, `BASELINE_ANSWER_PROMPT`); the last is run `lme-terra-recheck`, a fresh retrieval at k = 25 and new answers with `ANSWER_PROMPT` on the same datapacks. The prompt change (the latest-dated value of a changed fact wins; enumerate before counting; "never discussed" only when both tiers are silent) was chosen on a 211-question trial and moved knowledge update by +7.7 and multi-session by +0.8; SS-Preference lost three answers of thirty. **88.3 at k = 25 is the number the shipped harness reproduces** ([replication-longmemeval.md](replication-longmemeval.md)).

Session-level recall of the memories is 0.98 or better at k = 25 for every type. Retrieval is not where points are lost.

## Single-session-assistant, 56 questions

These questions ask what the assistant said. A stock memory server extracts memories from the user turn only, so what this type measures depends on how the harness sends a pair:

| ingest shape | server | context | answers | SS-Assistant at k = 25 |
|---|---|---|---|---|
| both speakers packed into `input` (the harness default) | stock | memories only | gpt-4.1-mini | 89.3 |
| user turn as `input`, assistant reply as `output` (`--split-roles`, the product shape) | one that extracts from the assistant turn (meko-mcp-server PR 472) | memories + turns | gpt-5.6-terra | **96.4** at k = 10, 25 and 50 |

The packed number is a harness artifact: the server extracted "User was recommended …" memories from text the harness put in the user's turn. The split-roles number is the first that applies to Meko as deployed. Its two misses are the same at every k: a sealant the model said was never recommended, and a chord progression the model answered with the melody. Neither run's files are bundled here; the second is described in full in the evaluations repository's notes.

Stitched with the five types under the shipped prompt, Meko reads **89.2 over all 500 questions** (446 correct) at k = 25.

## Against published systems

Published rows are the Cognis paper's Table 9 (arXiv 2604.19771) unless marked: official per-type judge, original LongMemEval_S, each system's own answer model; "Overall" is each system's best across answer models. `./compare.py --run <run_id> --k 25` prints this table for any run.

| Method | SS-User | SS-Assistant | SS-Pref | KU | Temporal | Multi | Overall |
|---|---|---|---|---|---|---|---|
| Zep / Graphiti (gpt-4o) | 92.9 | 80.4 | 56.7 | 83.3 | 62.4 | 57.9 | 71.2 |
| SuperMemory (gpt-4o) | 97.1 | 96.4 | 70.0 | 88.5 | 76.7 | 71.4 | 81.6 |
| Lyzr Cognis, GPT-4.1 answers (their Table 8) | 100.0 | 87.5 | 93.3 | 92.3 | 84.2 | 86.5 | 89.2 |
| Lyzr Cognis, best answer model (Claude Opus 4.6) | 100.0 | 92.9 | 93.3 | 96.2 | 92.5 | 87.2 | 92.4 |
| Mem0 2026, top-50 (own judge, self-report) | 98.6 | 98.2 | 93.3 | 93.6 | 94.0 | 93.2 | 94.8 |
| **Meko · k=25 · shipped prompt** | **97.1** | 96.4 (split roles, PR 472) | **73.3** | **94.9** | **91.7** | **79.7** | **89.2** (five types 88.3) |
| Meko · k=25 · earlier prompt | 97.1 | not measured | 83.3 | 87.2 | 91.0 | 78.9 | 87.2 (five types) |

Caveats that apply to every row: the Meko runs use the cleaned dataset, extraction with gpt-5.6-terra, and verbatim turns in the context next to the memories; the Mem0 row uses its own grader; vendor pages are self-reports. Same questions and types, different protocols: a placement, not a rank.

## What the numbers say

- **The verbatim turns are the larger lever.** Against memories-only runs of the same questions (gpt-4.1-mini answers, earlier prompt): SS-Preference 56.7 to 83.3, temporal 76.6 to 91.0, multi-session 69.2 to 78.9, SS-User 95.7 to 97.1. Knowledge update went the other way, 91.0 to 87.2, and fell as k grew (89.7, 87.2, 84.6): the raw turns put the outdated statement next to the newer one, and the memories alone already encode the update. The shipped prompt recovers that (94.9) by preferring the latest-dated value.
- **Retrieval recall is saturated**; the misses are answer-side. Multi-session questions that count or sum across sessions are the largest group of misses, then SS-Preference answers that ignore the user's history.
- **Earlier, smaller runs**: a balanced 60-question oracle sample (evidence sessions only) read 90.0 at k = 50, which is a ceiling rather than a score; the same 60 questions with full S haystacks read 85.0 at k = 25 and 80.0 at k = 50, because preference and knowledge-update answers then see distractor sessions.

## Runs

| run | what |
|---|---|
| `lme-five-types` | the five types under the earlier prompt, merged from three runs that split the types (`s-ssu-ssp`, `s-ku`, `s-tm2`, 2026-10-02 to 10-07); k = 10, 25, 50 |
| `lme-terra-recheck` | the same datapacks, fresh retrieval at k = 25, answers with the shipped prompt (2026-10-17) |
| `ssa-pr472` | single-session-assistant with `--split-roles` on a server with PR 472 (2026-11-24); not bundled |
