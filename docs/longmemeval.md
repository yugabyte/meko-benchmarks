# LongMemEval pipeline

LongMemEval ([paper](https://arxiv.org/abs/2410.10813), [repo](https://github.com/xiaowu0162/LongMemEval)) is 500 questions. Each question ships with its own haystack of user–assistant chat sessions, every session stamped with a date, plus the date the question is asked. The harness replays each haystack into its own Meko datapack, retrieves context for the question (memories plus verbatim turns), has an LLM answer from that context, and judges the answer with the paper's own per-type judge.

Variants: **oracle** has only the evidence sessions (5,483 pairs in total); **S** has about 40 to 50 sessions per question (124,342 pairs) and is what published numbers use; **M** has about 500 per question and nobody reports on it. The harness uses the [cleaned release](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned) by the benchmark's authors, which drops noisy sessions that contradict the gold answer. Some published systems ran the original; that is a caveat the comparison carries.

![one LongMemEval question](img/longmemeval-question.svg)

## Question types

| type | n | tests |
|---|---|---|
| single-session-user | 70 | recall a fact the user said in one session |
| single-session-assistant | 56 | recall a fact the assistant said |
| single-session-preference | 30 | apply a user preference to a new request |
| multi-session | 133 | combine facts across sessions |
| knowledge-update | 78 | the newer fact wins over the older one |
| temporal-reasoning | 133 | dates and durations relative to the question date |

Thirty questions, ids ending `_abs`, are abstention questions: the right answer is that it was never discussed. They count inside their type and are reported alone too.

## The three phases

![LongMemEval phases](img/longmemeval-phases.svg)

Each phase is resumable. The question set is fixed on the first run (`--per-type`, `--sample` or `--questions`, drawn with `--seed`), so a resume and a second variant use the same questions.

### 1 · Ingest

The same five MCP tools as LoCoMo (`datapack_create`, `conversation_create`, `conversation_add_message`, `memory_get_all`, `memory_get_by_id`). What differs:

- **One datapack per question**, `lme-<run_id>-<qid>`, because retrieval scopes by datapack and nothing narrower. Sessions are shared between questions in the dataset, so this duplicates ingestion; Mem0's harness does the same with one user per question. Datapacks are provisioned serially first, under the client's create lock; the API server rate-limits each key for this, and the client waits the limit out.
- **A message per user+assistant pair.** By default both speakers go into `input` as `[2023/05/20 (Sat) 02:21] User: … / Assistant: …` (`roles: packed` in `state.json`), because a stock memory server extracts memories from `input` only, and 56 questions are about what the assistant said. `--split-roles` sends the user turn as `input` and the assistant reply as `output`, the shape a product client uses; what the server extracts from the reply is then the server's decision. The date prefix is what the extractor resolves "last week" against.
- **`metadata.session_date`** from the haystack date, so memories and turns carry the session's date, not today's.
- **Zero memories is reported, not hidden.** A question that ends with no memories after all its pairs is logged and `run_all.py` stops on it; assistant-produced artifacts (tables, plans) legitimately extract to nothing and rely on the conversation tier.

### 2 · Retrieve

`context_search` once per question with `force_source="conversation"` (the server ignores `limit` there: 10 candidate chunks, best 3 sessions, up to 50 turns), then `memory_search` at each k. `--conversation-hit-distance 2.0` passes the published runs' conversation gate to servers that accept it; `preflight.py` finds out whether yours does.

Every hit is tagged with its LongMemEval session id: memory hits carry the Meko conversation id as `run_id`, turns carry `conversation_id`, and ingest recorded session id to conversation id. That mapping is what session-level recall is scored on; 95 S questions repeat a session date, so dates would not do.

### 3 · Answer and judge

The model reads the same block LoCoMo uses (memories oldest-first with dates, then verbatim turns) inside one short prompt: use only the memories and excerpts, today is the question date, the latest-dated value of a changed fact is the current one, enumerate before counting, say that something was never discussed only when neither tier mentions it. It is `ANSWER_PROMPT` in `benchmarks/longmemeval/prompts.py`; the earlier `BASELINE_ANSWER_PROMPT` is kept beside it for the runs that used it.

Judging:

| `--judge` | what it is |
|---|---|
| `official` (default) | the paper's templates, one per type plus abstention, each ending "Answer yes or no only"; temperature 0; `yes` in a 10-token reply is a pass. gpt-4.1 by default, as the published rows use |
| `mem0` | mem0's single lenient template with a `<judge_thinking>` block |
| `cognis` | the CORRECT/WRONG grader printed in the Lyzr Cognis paper (their LoCoMo grader; their LongMemEval judge is the official one) |

All prompts are verbatim in `benchmarks/longmemeval/prompts.py`; `answer.json` records which ones a run used, with hashes.

## Scores

| score | what it is |
|---|---|
| accuracy | share of answers the judge marked correct, per type and overall; abstention questions shown alone too |
| Hit@k · R@k · MRR · NDCG | the k memories mapped to their sessions, scored against `answer_session_ids` (R@k is the official retrieval definition: the share of evidence sessions retrieved); abstention excluded. On oracle every session is evidence, so these read 1.00; they mean something on S |
| Full@k | share of questions whose every evidence session is among the k memories: the all-or-nothing recall that Loom's benchmark reports as Recall@k. `result.json` carries it as `recall_at_k` |
| turn in ctx | a `has_answer` turn reached the model verbatim through the conversation tier |
| gold in ctx | share of the gold answer's words present anywhere in the context |

`run_all.py` pools the five types other than single-session-assistant into one accuracy and compares it with the published target ([replication-longmemeval.md](replication-longmemeval.md)); single-session-assistant is reported beside it, because what it measures depends on the ingest shape (above).

## What a long ingest needs

Meko stores each conversation as a Langfuse trace, and every write to a conversation first reads that trace back to check who owns it. Langfuse stores each event in its blob store before anything else, so if that store cannot accept the write, the trace never exists and the id the server already handed out answers "not found" forever. That is not a wait-it-out condition: on the first full attempt 336 of 500 questions died over three hours while the stack's disk sat at 100%.

Two guards exist. The ingest will not start until a probe conversation comes back readable, and a failure says to check the stack's disk. During the run, a conversation that never becomes readable is abandoned after about 45 seconds and the session gets a fresh one; the lost id is kept in the run's state so retrieval still maps its turns to the right session. A write whose outcome is unknown (the connection broke mid-request) is checked against the server's message count before it is sent again.

Throughput is bounded by the server, not by the harness: one synchronous extraction call per pair, on top of the memory server's connection pools. On the stack behind the published numbers, four questions in flight per memory-server replica was the useful limit, and the full S variant took near forty hours of ingest. The levers that change that are a faster extraction model or a smaller stratified sample, not more workers. Failed questions resume from their last pair with the same command.

## Run isolation

![run isolation](img/isolation.svg)

Every run ingests its own datapacks, so runs never see each other's memories. `./ingest.py --run <run_id> --delete` removes a run's datapacks and resets its state.

## What a first probe found

Three oracle questions through a stock stack before the harness was built:

| finding | consequence |
|---|---|
| the extraction prompt's observation-date slot was never filled, so it defaulted to today: "last week" in a 2023 turn became a date in the year of the run | the backdating patch described in [replication.md](replication.md) passes the turn's date; after it, every date mention in the probe was 2023 |
| an assistant-produced shift-rotation table extracted to zero memories from seven pairs | single-session-assistant questions depend on the conversation tier, which found the evidence turn at distance 0.31, or on a server that extracts from the assistant turn |
| knowledge updates are stored as two dated memories, not superseded | measured, not patched; the answer prompt prefers the latest-dated value, and the model has the dates and the verbatim turns |
| `memory_search` hits carry `run_id` = the Meko conversation id | exact session mapping for recall |
| the API server rate-limits each key at 60 per minute, burst 10 | the client waits the limit out instead of failing; the published stack raised it (replication.md) |

The extraction model in the stack behind the published numbers is `gpt-5.6-terra`; Mem0 and Lyzr extract with a gpt-4o-mini class model. This moves the numbers more than anything in the harness.

## Underlying scripts

These scripts live in `benchmarks/longmemeval/`; `run_all.py` chains them, and each runs on its own and resumes from `runs/longmemeval/<run_id>/`.

```bash
./preflight.py   --run <run_id>                           # settings, dataset, models, Meko, gate override
./ingest.py      --run <run_id> --variant s               # phase 1, all 500; --per-type N or --sample type=n for a subset
./ingest.py      --run <run_id> --variant s --split-roles # the product shape (user as input, assistant as output)
../locomo/embed_turns.py --state ../../runs/longmemeval/<run_id>/state.json   # self-hosted stacks whose database has no embedding worker
./wait_index.py  --run <run_id>                           # otherwise: wait for the server's background embedding
./retrieve.py    --run <run_id> --ks 10,25,50 --conversation-hit-distance 2.0  # phase 2
./answer.py      --run <run_id> --judge official --judge-model gpt-4.1-2025-04-14   # phase 3
./report.py      --run <run_id>                           # score tables
./compare.py     --run <run_id> --k 25                    # next to published systems
./status.py      --run <run_id> --watch 30                # progress bars, per-type table, questions in flight
./calls.py       --run <run_id> --qid <qid> --k 25        # the exact calls one question made
./merge.py       --run <new> --from <run_a>,<run_b>       # join runs that cover different question types
./inspect_data.py --variant s                             # what is in a variant, in numbers that size a run
```
