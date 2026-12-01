"""LongMemEval dataset access (xiaowu0162/longmemeval-cleaned).

A question is a dict with: question_id, question_type, question, answer, question_date,
haystack_session_ids, haystack_dates, haystack_sessions (list of sessions, each a list of
{role, content, has_answer?} turns), answer_session_ids. Ids ending "_abs" are abstention
questions. Dates look like "2023/05/20 (Sat) 02:21".
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parents[2] / "datasets" / "longmemeval" / "longmemeval-cleaned"
VARIANTS = {"oracle": "longmemeval_oracle.json", "s": "longmemeval_s_cleaned.json", "m": "longmemeval_m_cleaned.json"}
TYPES = ["single-session-user", "single-session-assistant", "single-session-preference",
         "multi-session", "knowledge-update", "temporal-reasoning"]


def load(variant="oracle"):
    return json.loads((DATA / VARIANTS[variant]).read_text())


def to_iso(date_text):
    """'2023/05/20 (Sat) 02:21' -> '2023-05-20T02:21:00+00:00' (UTC, like LoCoMo)."""
    clean = re.sub(r"\s*\([A-Za-z]{3}\)", "", str(date_text)).strip()
    return datetime.strptime(clean, "%Y/%m/%d %H:%M").replace(tzinfo=timezone.utc).isoformat()


def is_abstention(q):
    return str(q["question_id"]).endswith("_abs")


def sessions(q):
    """(session_id, date_text, turns) in date order."""
    triples = list(zip(q["haystack_session_ids"], q["haystack_dates"], q["haystack_sessions"]))
    return sorted(triples, key=lambda t: to_iso(t[1]))


def pairs(turns):
    """Group a session's turns into (user, assistant) pairs; a dangling turn stands alone."""
    out, cur = [], []
    for t in turns:
        cur.append(t)
        if t["role"] == "assistant":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def pair_text(turns, date_text=None):
    """What Meko stores for one pair: both roles named, so assistant facts are extracted too,
    and the session date up front so extraction resolves 'last week' against it, not today."""
    body = "\n".join(f"{'User' if t['role'] == 'user' else 'Assistant'}: {t['content']}" for t in turns)
    return f"[{date_text}] {body}" if date_text else body


def pair_split(turns, date_text=None):
    """(input, output) for one pair the way a product client sends it: the user turn as `input`
    (date up front, as in pair_text) and the assistant reply as `output`. What the memory server
    extracts from `output` is then the server's decision (meko-mcp-server PR 472 adds it), not
    the harness's. A pair with no user turn falls back to pair_text as `input`."""
    user = [t["content"] for t in turns if t["role"] == "user"]
    assistant = [t["content"] for t in turns if t["role"] != "user"]
    if not user:
        return pair_text(turns, date_text), ""
    text = "\n".join(user)
    return (f"[{date_text}] {text}" if date_text else text), "\n".join(assistant)
