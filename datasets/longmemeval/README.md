# LongMemEval data

Run `./fetch.sh` to download the cleaned release of LongMemEval from
https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned into `longmemeval-cleaned/`:

| file | size | what |
|---|---|---|
| `longmemeval_oracle.json` | 15 MB | the 500 questions with only their evidence sessions (5,483 user+assistant pairs) |
| `longmemeval_s_cleaned.json` | 277 MB | the same questions with about 40 to 50 sessions each (124,342 pairs); the published numbers use this one |

The cleaned release (the benchmark authors' own) removes haystack sessions that contradicted the gold answer.
The data is MIT-licensed; it is downloaded rather than bundled because of its size. `fetch.sh` checks the
files against the checksums the published numbers were measured on.

Please cite Wu et al., "LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory" (ICLR 2025,
https://github.com/xiaowu0162/LongMemEval).
