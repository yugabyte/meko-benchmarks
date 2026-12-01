### Run lme-five-types

| setting | value |
|---|---|
| benchmark | LongMemEval s (cleaned) |
| questions | 444 · SS-User 70, SS-Pref 30, KU 78, Temporal 133, Multi 133 · 30 abstention |
| context | k memories + conversation turns |
| retrieval depths | 10, 25, 50 |
| judged rows | 1332 of 1332 |

### Judge accuracy (%) by question type, per retrieval depth

| k | SS-User | SS-Pref | KU | Temporal | Multi | All | Abstention | Non-abst. |
|---|---|---|---|---|---|---|---|---|
| 10 | 95.7 | 76.7 | 89.7 | 84.2 | 71.4 | 82.7 | 90.0 | 82.1 |
| 25 | 97.1 | 83.3 | 87.2 | 91.0 | 78.9 | 87.2 | 86.7 | 87.2 |
| 50 | 97.1 | 73.3 | 84.6 | 91.0 | 78.2 | 85.8 | 86.7 | 85.7 |

### Retrieval: session-level scores of the memories, and what reached the context

| k | type | n | Hit@k | R@k | MRR | NDCG | turn in ctx % | gold in ctx % |
|---|---|---|---|---|---|---|---|---|
| 10 | SS-User | 70 | 1.00 | 1.00 | 0.97 | 0.98 | 43.8 | 97.4 |
| 10 | SS-Pref | 30 | 1.00 | 1.00 | 0.93 | 0.95 | 36.7 | 64.3 |
| 10 | KU | 78 | 1.00 | 1.00 | 0.99 | 0.99 | 48.6 | 89.0 |
| 10 | Temporal | 133 | 1.00 | 0.95 | 0.95 | 0.95 | 46.5 | 63.4 |
| 10 | Multi | 133 | 1.00 | 0.96 | 0.98 | 0.97 | 60.3 | 51.9 |
| 10 | All | 444 | 1.00 | 0.97 | 0.97 | 0.97 | 49.8 | 71.5 |
| 25 | SS-User | 70 | 1.00 | 1.00 | 0.98 | 0.98 | 43.8 | 97.4 |
| 25 | SS-Pref | 30 | 1.00 | 1.00 | 0.93 | 0.95 | 36.7 | 67.5 |
| 25 | KU | 78 | 1.00 | 1.00 | 0.99 | 0.99 | 48.6 | 89.0 |
| 25 | Temporal | 133 | 1.00 | 0.99 | 0.96 | 0.96 | 46.5 | 69.5 |
| 25 | Multi | 133 | 1.00 | 1.00 | 0.98 | 0.97 | 60.3 | 60.3 |
| 25 | All | 444 | 1.00 | 1.00 | 0.97 | 0.97 | 49.8 | 75.6 |
| 50 | SS-User | 70 | 1.00 | 1.00 | 0.97 | 0.98 | 43.8 | 97.7 |
| 50 | SS-Pref | 30 | 1.00 | 1.00 | 0.93 | 0.95 | 36.7 | 72.2 |
| 50 | KU | 78 | 1.00 | 1.00 | 0.99 | 0.99 | 48.6 | 89.4 |
| 50 | Temporal | 133 | 1.00 | 1.00 | 0.96 | 0.96 | 46.5 | 72.4 |
| 50 | Multi | 133 | 1.00 | 1.00 | 0.98 | 0.98 | 60.3 | 60.8 |
| 50 | All | 444 | 1.00 | 1.00 | 0.97 | 0.97 | 49.8 | 77.4 |

### How to read

| column | meaning |
|---|---|
| accuracy | share of answers the judge marked correct (official LongMemEval judge unless answer.json says otherwise) |
| Abstention | the _abs questions alone; they also count inside their type |
| Hit@k · R@k · MRR · NDCG | the k memories mapped to their sessions, scored against the question's evidence sessions |
|  | (abstention excluded; on the oracle variant every session is evidence, so these read 1.00) |
| turn in ctx % | a has_answer turn reached the model verbatim through the conversation tier |
| gold in ctx % | share of the gold answer's words present anywhere in the context |
