# Replicating the published LongMemEval scores

Everything a run needs to reproduce the published LongMemEval numbers: the stack and its settings (the same stack as LoCoMo, so most of it is a pointer to [replication.md](replication.md)), the harness settings, the commands, and the scores to expect. Set the stack up first. A stack left at its defaults runs without errors and scores lower.

## Target scores

S variant (cleaned release), retrieval depth k = 25, memories plus verbatim turns in the context, gpt-5.6-terra answers, the official per-type judge on gpt-4.1. Run `lme-terra-recheck` in `docs/runs/longmemeval/`.

| type | n | accuracy |
|---|---|---|
| SS-User | 70 | 97.1 |
| SS-Preference | 30 | 73.3 |
| Knowledge update | 78 | 94.9 |
| Temporal reasoning | 133 | 91.7 |
| Multi-session | 133 | 79.7 |
| **Five types, pooled** | 444 | **88.3** |
| abstention questions (inside the types) | 30 | 80.0 |

`run_all.py` compares its five-type accuracy with 88.3 and treats a result within ±3.0, the 95% sampling interval over 444 questions, as a replication. Single-session-assistant is not in the target: see the end of this page.

**How close to expect.** Three things vary between runs on an identical stack: `gpt-5.6-terra` has no dated snapshot, memory extraction is not deterministic, and the judge is an LLM. The types are small, so one answer is 3.3 points on SS-Preference and 1.3 on knowledge update; read the pooled number, and the per-type numbers as a pattern.

## 1. Configure the stack

Sections 1 and 2 of [replication.md](replication.md) apply unchanged: the component versions, the server settings (`MEMORY_SEARCH_MIN_SCORE=0`, `CONVERSATION_HIT_DISTANCE=2.0`, the raised PAT rate limits), the override file, the index contract row, the `runtime_config` check, and the two backdating patches. What matters more here than for LoCoMo:

- **One datapack per question.** The full run creates 500 datapacks (plus one per sample run). A free-tier account can create 10 in its lifetime: move the harness account to the pro tier (replication.md, section 1.3, step 3) before starting.
- **The PAT rate limit** is hit by datapack provisioning, not just searches. The client waits a `PAT_RATE_LIMITED` reply out (61 seconds, up to five times), so a stock limit costs time, not correctness.
- **Embedding the stored turns.** The database build behind the published numbers has no background worker for it; `run_all.py` embeds them itself when `MEKO_DB_URL` is set, and otherwise waits for the server's background embedding before retrieval.
- **Extraction model** `gpt-5.6-terra` (`LLM_MODEL`). This single setting moves the numbers more than anything in the harness.
- **Conversation gate.** On a server that accepts `conversation_hit_distance` per call, `retrieve.py --conversation-hit-distance 2.0` has the same effect as the container setting; `preflight.py` reports which you have.

## 2. Configure the harness

The same `.env` as LoCoMo (replication.md, section 3). Then fetch the dataset, which also checks the files against the published run's checksums:

```bash
datasets/longmemeval/fetch.sh
# longmemeval_oracle.json    sha256 821a2034…38620c   15 MB
# longmemeval_s_cleaned.json sha256 d6f21ea9…678c3a442  277 MB
```

Models, with the ids to pass:

| role | model | flag |
|---|---|---|
| answer | `gpt-5.6-terra` (no dated snapshot exists) | `--model gpt-5.6-terra` |
| judge | `gpt-4.1-2025-04-14` | `--judge official --judge-model gpt-4.1-2025-04-14` |

The published runs requested `gpt-4.1`, which was served as that snapshot; passing the snapshot id keeps it fixed. The harness fixes the rest: the answer call is capped at 2,000 output tokens for a reasoning model (500 otherwise), gpt-5.6-terra gets no temperature, the judge gets temperature 0 and ten output tokens, and the prompt's "today" is the question's own date.

**Ingest shape.** The published five-type numbers were made with both speakers of each pair packed into `input` (`roles: packed`, the default), the only shape a stock memory server extracts from. `--split-roles` sends the user turn as `input` and the assistant reply as `output`; use it only on a server that extracts from the assistant turn (meko-mcp-server PR 472 or later), and then its single-session-assistant number is the one that applies to the product.

## 3. Run

One command, from `benchmarks/longmemeval/`, with every gate described in `./run_all.py --help`:

```bash
./run_all.py --run rep1
```

Or phase by phase, with the flags the published run used. Use a new run id for every attempt.

```bash
cd benchmarks/longmemeval
./preflight.py --run rep1
./ingest.py    --run rep1 --variant s --workers 4
../locomo/embed_turns.py --state ../../runs/longmemeval/rep1/state.json             # self-hosted stack (MEKO_DB_URL set)
../locomo/embed_turns.py --state ../../runs/longmemeval/rep1/state.json --dry-run   # expect: 0 turns without embeddings
./retrieve.py  --run rep1 --ks 10,25,50 --conversation-hit-distance 2.0
./answer.py    --run rep1 --model gpt-5.6-terra --judge official --judge-model gpt-4.1-2025-04-14
./report.py    --run rep1
./compare.py   --run rep1 --k 25
```

What the files must show:

- `ingest.py` ends with `500/500 questions done · 0 failed`. The full S ingest is 124,342 pairs and one extraction call each on the server; on the published stack it ran at 4 questions in flight per memory-server replica and took near forty hours in all. A fresh stack with the free-tier quota on, a stock PAT limit or a slow extraction model is slower still.
- `runs/longmemeval/rep1/retrieve.json` has `"failed": 0`; the retrieve log reads `k=25   500 questions · avg 25.0 memories · 0 with none`. Fewer than 25 memories means `MEMORY_SEARCH_MIN_SCORE` is not 0 in effect; an average of 0 means the index contract or the turn embeddings are missing; most questions with no turns means the conversation gate is not 2.0.
- `report.md` shows `judged rows 1500 of 1500` and session-level R@25 of 0.98 or better for every type.
- `answer.json` lists the prompt hashes `c95ca3f2` (answer, `ANSWER_PROMPT`) and `e199e9c1` (the official judge templates). The earlier prompt, `BASELINE_ANSWER_PROMPT`, hashes to `350d7138` and is what run `lme-five-types` used.

Time and cost: the ingest is the long part and its cost is on the server (the extraction model). Retrieval took hours on the published stack because `memory_search` scanned every partition of a large table. Answering and judging take minutes: 500 answers from contexts of about 10,000 tokens each, plus 500 ten-token judge calls.

## 4. The prompt change that was adopted

Measured on 211 questions (knowledge update 78, multi-session 133) at k = 25, answers only, on the `lme-five-types` retrieval:

| change | KU | multi-session | decision |
|---|---|---|---|
| `BASELINE_ANSWER_PROMPT` | 87.2 | 78.9 | |
| **`ANSWER_PROMPT`**: latest-dated value wins; enumerate before counting; "never discussed" only when both tiers are silent | **94.9** | **80.5** | **adopted** |
| server settings `CONVERSATION_MATCH_TOP_K=5`, `CONVERSATION_MAX_THREAD_TURNS=80` | | 77.4 | rejected, settings back to stock |
| a chain-of-thought prompt with the judge reading only the final line | 91.0 / 93.6 | 78.2 / 81.2 | rejected: no gain, swaps wins |

Run `lme-fix1-prompt` is that trial; `lme-terra-recheck` is the adopted prompt on all five types.

## 5. Single-session-assistant

The 56 single-session-assistant questions are reported beside the target, never pooled into it. On a stock server, with the default packed ingest, the memory server extracts "User was recommended …" memories from text the harness put into the user's turn, so the number measures the harness as much as the product (89.3 with gpt-4.1-mini answers and memories only, in an earlier run). With `--split-roles` on a server that extracts from the assistant turn, the type read 96.4 at k = 10, 25 and 50 (run `ssa-pr472`, 2026-11-24, not bundled). Together with the five types under the shipped prompt that is 446 of 500, 89.2.

## 6. Record with any result

- The harness commit (`git rev-parse HEAD`).
- The memory server and memory engine versions, that the backdating patches were applied, and whether the server extracts from the assistant turn.
- The output of the `docker exec … env` checks in replication.md, section 1.2.
- `runs/longmemeval/<run>/run.json`, `state.json` (its `roles` field), `retrieve.json`, `answer.json`, `report.md` and `result.json`.
