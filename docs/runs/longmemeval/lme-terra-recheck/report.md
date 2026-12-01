### Run lme-terra-recheck

| setting | value |
|---|---|
| benchmark | LongMemEval s (cleaned) |
| questions | 444 · SS-User 70, SS-Pref 30, KU 78, Temporal 133, Multi 133 · 30 abstention |
| context | k memories + conversation turns |
| retrieval depths | 25 |
| judged rows | 444 of 444 |

### Judge accuracy (%) by question type, per retrieval depth

| k | SS-User | SS-Pref | KU | Temporal | Multi | All | Abstention | Non-abst. |
|---|---|---|---|---|---|---|---|---|
| 25 | 97.1 | 73.3 | 94.9 | 91.7 | 79.7 | 88.3 | 80.0 | 88.9 |

### Retrieval: session-level scores of the memories, and what reached the context

| k | type | n | Hit@k | R@k | MRR | NDCG | turn in ctx % | gold in ctx % |
|---|---|---|---|---|---|---|---|---|
| 25 | SS-User | 70 | 1.00 | 1.00 | 0.97 | 0.97 | 42.2 | 97.3 |
| 25 | SS-Pref | 30 | 1.00 | 1.00 | 0.91 | 0.93 | 46.7 | 67.9 |
| 25 | KU | 78 | 1.00 | 1.00 | 0.99 | 0.99 | 48.6 | 89.0 |
| 25 | Temporal | 133 | 1.00 | 0.98 | 0.94 | 0.95 | 46.5 | 69.4 |
| 25 | Multi | 133 | 1.00 | 1.00 | 0.98 | 0.97 | 60.3 | 60.3 |
| 25 | All | 444 | 1.00 | 0.99 | 0.96 | 0.97 | 50.2 | 75.6 |

### How to read

| column | meaning |
|---|---|
| accuracy | share of answers the judge marked correct (official LongMemEval judge unless answer.json says otherwise) |
| Abstention | the _abs questions alone; they also count inside their type |
| Hit@k · R@k · MRR · NDCG | the k memories mapped to their sessions, scored against the question's evidence sessions |
|  | (abstention excluded; on the oracle variant every session is evidence, so these read 1.00) |
| turn in ctx % | a has_answer turn reached the model verbatim through the conversation tier |
| gold in ctx % | share of the gold answer's words present anywhere in the context |
