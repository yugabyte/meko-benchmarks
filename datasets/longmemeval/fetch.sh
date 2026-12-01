#!/usr/bin/env bash
# Download LongMemEval (Wu et al., ICLR 2025), cleaned release, into datasets/longmemeval/longmemeval-cleaned/.
# The data is MIT-licensed but the S file is 277 MB, so it is downloaded, not bundled. The M variant (2.7 GB,
# about 500 sessions per question) is not fetched: nobody reports on it and the harness does not use it.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p longmemeval-cleaned
BASE=https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main
for f in longmemeval_oracle.json longmemeval_s_cleaned.json; do
  if [ -s "longmemeval-cleaned/$f" ]; then
    echo "$f: already here"
  else
    echo "$f: downloading"
    curl -fL --progress-bar "$BASE/$f" -o "longmemeval-cleaned/$f.part"
    mv "longmemeval-cleaned/$f.part" "longmemeval-cleaned/$f"
  fi
done
# The published numbers were measured on exactly these files.
shasum -a 256 -c <<'SUMS'
821a2034d219ab45846873dd14c14f12cfe7776e73527a483f9dac095d38620c  longmemeval-cleaned/longmemeval_oracle.json
d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442  longmemeval-cleaned/longmemeval_s_cleaned.json
SUMS
python3 - <<'PY'
import json
for v in ("oracle", "s_cleaned"):
    d = json.load(open(f"longmemeval-cleaned/longmemeval_{v}.json"))
    pairs = sum(1 for q in d for s in q["haystack_sessions"] for t in s if t["role"] == "assistant")
    print(f"{v}: {len(d)} questions, {pairs:,} assistant turns")
    assert len(d) == 500, "unexpected dataset contents"
PY
