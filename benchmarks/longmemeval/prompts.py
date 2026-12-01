"""Prompts for LongMemEval. Nothing here is paraphrased: the judges are verbatim from their
sources (the official harness, mem0, Lyzr Cognis) and the one answer prompt is ours.

  answer   ANSWER_PROMPT, below
  judge    official (default) · mem0 · cognis   — `--judge`
"""

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from context import context_block, human_date  # noqa: E402

# ---------------------------------------------------------------- answer prompts ----

# The answer prompt used by the baseline runs up to 2026-10-15 (lme-five-types and earlier), kept for reference.
BASELINE_ANSWER_PROMPT = """You are a helpful assistant with memory of your past conversations with the user.
Today's date is {question_date}. Work out any relative dates from it.

Below are memories extracted from those conversations and, where available, verbatim excerpts of the conversations themselves. Answer the user's question using only that information.
- Be direct and concise.
- If the information needed is not there, say that it was never discussed instead of guessing.
- If two memories disagree, the more recent one is current.

{context}

Question: {question}
Answer:"""

# Adopted 2026-10-16 after the fix experiments in analysis/fixes/README.md ("fix 1"): latest-dated value wins,
# enumerate before counting, "never discussed" only when both tiers are silent. KU 87.2 -> 94.9, multi-session 78.9 -> 80.5.
ANSWER_PROMPT = """You are a helpful assistant with memory of your past conversations with the user.
Today's date is {question_date}. Work out any relative dates from it.

Below are memories extracted from those conversations and, where available, verbatim excerpts of the conversations themselves. Answer the user's question using only that information.
- Facts can change over time. If the same fact appears with different values, the value with the latest date is the current one: answer with it and treat the earlier values as outdated. Check the dates on both the memories and the excerpts before answering.
- If the question asks how many, which, or for a list, first write out every matching item with its date, taken from both the memories and the excerpts, then count them, then give the final answer on the last line.
- Otherwise be direct and concise.
- Say that something was never discussed only if neither the memories nor the excerpts mention it.

{context}

Question: {question}
Answer:"""

# Lyzr Cognis's published judge (arXiv 2604.19771, Appendix A.1), verbatim. Their paper
# calls it "adapted from Mem0's evaluation methodology": a deliberately generous CORRECT/WRONG
# grader that accepts any answer touching the same topic, and any equivalent date format.
# It is the prompt they publish for their LoCoMo evaluation; their LongMemEval judge is not
# published, so selecting it here means "grade with Cognis's grader", not "reproduce their run".
COGNIS_JUDGE = """Your task is to label an answer to a question as \'CORRECT\' or \'WRONG\'. You will be given the following data:
    (1) a question (posed by one user to another user),
    (2) a \'gold\' (ground truth) answer,
    (3) a generated answer
which you will score as CORRECT/WRONG.

The point of the question is to ask about something one user should know about the other user based on their prior conversations. The gold answer will usually be a concise and short answer that includes the referenced topic, for example:
Question: Do you remember what I got the last time I went to Hawaii?
Gold answer: A shell necklace
The generated answer might be much longer, but you should be generous with your grading - as long as it touches on the same topic as the gold answer, it should be counted as CORRECT.

For time related questions, the gold answer will be a specific date, month, year, etc. The generated answer might be much longer or use relative time references (like "last Tuesday" or "next month"), but you should be generous with your grading - as long as it refers to the same date or time period as the gold answer, it should be counted as CORRECT. Even if the format differs (e.g., "May 7th" vs "7 May"), consider it CORRECT if it\'s the same date.

Now it\'s time for the real question:
Question: {question}
Gold answer: {answer}
Generated answer: {response}

First, provide a short (one sentence) explanation of your reasoning, then finish with CORRECT or WRONG.
Do NOT include both CORRECT and WRONG in your response, or it will break the evaluation script.

Just return the label CORRECT or WRONG in a json format with the key as "label"."""


# ---------------------------------------------------------------- judges ----

# Official LongMemEval judge: one template per question type, yes/no, temperature 0.
OFFICIAL_JUDGE = {
    "abstention": (
        "I will give you an unanswerable question, an explanation, and a response from a model. Please answer yes if the model correctly identifies the question as unanswerable. The model could say that the information is incomplete, or some other information is given but the asked information is not.\n\nQuestion: {question}\n\nExplanation: {answer}\n\nModel Response: {response}\n\nDoes the model correctly identify the question as unanswerable? Answer yes or no only."
    ),
    "single-session-user": (
        "I will give you a question, a correct answer, and a response from a model. Please answer yes if the response contains the correct answer. Otherwise, answer no. If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, you should also answer yes. If the response only contains a subset of the information required by the answer, answer no. \n\nQuestion: {question}\n\nCorrect Answer: {answer}\n\nModel Response: {response}\n\nIs the model response correct? Answer yes or no only."
    ),
    "temporal-reasoning": (
        "I will give you a question, a correct answer, and a response from a model. Please answer yes if the response contains the correct answer. Otherwise, answer no. If the response is equivalent to the correct answer or contains all the intermediate steps to get the correct answer, you should also answer yes. If the response only contains a subset of the information required by the answer, answer no. In addition, do not penalize off-by-one errors for the number of days. If the question asks for the number of days/weeks/months, etc., and the model makes off-by-one errors (e.g., predicting 19 days when the answer is 18), the model's response is still correct. \n\nQuestion: {question}\n\nCorrect Answer: {answer}\n\nModel Response: {response}\n\nIs the model response correct? Answer yes or no only."
    ),
    "knowledge-update": (
        "I will give you a question, a correct answer, and a response from a model. Please answer yes if the response contains the correct answer. Otherwise, answer no. If the response contains some previous information along with an updated answer, the response should be considered as correct as long as the updated answer is the required answer.\n\nQuestion: {question}\n\nCorrect Answer: {answer}\n\nModel Response: {response}\n\nIs the model response correct? Answer yes or no only."
    ),
    "single-session-preference": (
        "I will give you a question, a rubric for desired personalized response, and a response from a model. Please answer yes if the response satisfies the desired response. Otherwise, answer no. The model does not need to reflect all the points in the rubric. The response is correct as long as it recalls and utilizes the user's personal information correctly.\n\nQuestion: {question}\n\nRubric: {answer}\n\nModel Response: {response}\n\nIs the model response correct? Answer yes or no only."
    ),
}
OFFICIAL_JUDGE["single-session-assistant"] = OFFICIAL_JUDGE["single-session-user"]
OFFICIAL_JUDGE["multi-session"] = OFFICIAL_JUDGE["single-session-user"]

# mem0's judge, verbatim: one lenient template for every type, verdict after </judge_thinking>.
MEM0_JUDGE = """I will give you a question, a correct answer (or rubric), and a model response. Decide whether the model response is correct.

CORE PRINCIPLE — Semantic equivalence: Judge by MEANING, not exact words. Answer "yes" if every concept in the correct answer is addressed in the response, even with different vocabulary, more specific terms, or restructured phrasing.

IMPORTANT BIAS CHECK: You have a tendency to say "no" too quickly. Before concluding "no", you MUST verify the answer is truly wrong, not just differently worded. When in doubt, lean toward "yes".

Rules:

**Equivalence & Supersets**
- Equivalent or superset responses are correct. Extra details are fine unless proven to be factually wrong. Extra qualifiers are fine unless proven to be wrong. E.g., "a blue dress and a matching necklace" is correct when the answer is "a blue dress."
- If a response captures the most specific part (exact item/place/name) but omits a broader container, it's correct.
- Same factual meaning with different phrasing = correct (e.g., "No, you did not visit with a friend" ≈ "You didn't mention going with anyone").
- Adding scope qualifiers like "regular-season" or "excluding X" is fine as long as the core value is correct. The qualifier may narrow the context but does NOT make the answer wrong unless the correct answer explicitly includes the excluded items.

**Lists & Compound Terms**
- For list answers, match each item by semantic meaning. A concept is covered if restated via synonyms, sub-concepts, or related terms. Adding methodological detail or rewording verbs to near-synonyms is acceptable.
- A broad term like "A and B significance" is covered if the response addresses the topic area through related specific terms, even without naming each component literally.
- If some items as listed as "or"s, "maybe"s and potential answers, it's okay if the answer does not include those.
- If two items in a list achieve the same purpose, listing just one of them is fine.

IMPORTANT: The "anti-preference" items are very specific!
Eg. Someone "not interested in general AI topics" could be very interested in specific AI topics in general AI *conferences*; those are not the same thing and should be accepted! topics != conferences

**Numbers & Precision**
- Hedging ("at least 3", "approximately") is fine if the core number matches. A range that includes the correct answer is correct.
Generally, if the user themself would be satisfied by the response, it is acceptable. Ie. If the answer is conditional on information they would have (eg. their birthday, some hidden dependent information), and would be correct with that information, that is acceptable.
- More precise answers are correct: "22 days" matches "3 weeks"; "over $270" matches "$270."; "9 1/2 months" matches "9 months";

- Rough answers are correct: "about nine months" ≈ "9 months; "8 months and 20 days" matches "9 months";

- Off-by-one errors on days/weeks/months are acceptable.
- Approximate unit conversions are equivalent: "14 weeks" ≈ "3 months", "6 months" ≈ "half a year."
- Round time ranges generously: 7 months and 16 days ≈ 8 months.
- Notes instead of chords are acceptable when justified
- A correct number with added context (e.g., "about 5 months ago (around December 2022)") is correct — the parenthetical date is supplementary, not a contradiction.

**Dates & Temporal**
- Date format variations are equivalent: "February 1st" = "Feb 1, 2023" = "on February 1."
- Same-day event ordering swaps are acceptable.
- Outdated info alongside the correct updated answer is acceptable if the current value is identified.
- "recent" is upto 6 years ago, which means 2017+
- References like "last weekend", "last Wednesday", etc. are imprecise - people sometimes mean the weekend/Wednesday before the latest one if they're near it. "Last 3 months" can include boundary days of the 4th month back. "Last month" includes the current month so far. Be flexible with such timestamps

**Counting Edge Cases**
- If correct answer is "0" or "nothing found," model saying "not enough information" is also correct.
- Similarly, If correct answer is "not enough information", model saying "0" or "nothing found," is also correct.

**Preference/Personalization Rubrics** (apply in order):
1. Correct if the response demonstrates awareness of user's personal context (preferences, habits, interests). Need not satisfy every rubric point.
2. Primary criterion: do main suggestions align with what the user WANTS?
3. Anti-preferences: evaluate the OVERALL thrust, not keyword scanning. If the response largely suggests correct options, minor incidental references to "not-preferred" things are fine.
4. Mentioning a phone app as a MEANS to a preferred activity (e.g., meditation app for sleep) is not "suggesting phone use." Judge by the activity, not delivery mechanism.
5. "May not prefer" = mild preference, not hard prohibition. Secondary/context-dependent inclusion is fine.
6. Explicit acknowledgment of anti-preferences (e.g., "keep screens off") strengthens correctness.
7. Context-dependent suggestions are acceptable (reading is fine on a bus even if rubric flags visual attention activities). Adjacent genres alongside preferred ones are additive, not contradictory.
8. If the rubric mentions specific user resources/tools (e.g., "Suica card", "TripIt app"), the response is correct if it demonstrates awareness of the user's MAIN personal context even if it does not name every specific tool. The rubric is a guide, not a checklist.

**Abstention Matching**
- If correct answer = unanswerable/abstention, ANY phrasing that conveys "I don't have this information" is correct, regardless of what partial context is mentioned or omitted.
- Saying "not enough information" while mentioning partial related context = correct abstention.
- Saying "no record of X" or "only have plans for X, not actual dates" = correct abstention.
- The key test: does the response REFUSE to answer the question? If yes, it matches an abstention ground truth, period.

FINAL CHECK: Before answering "no," you MUST reason through these steps:
1. What is the core factual claim or intent of the correct answer?
2. Does the model response address that same claim, even in different words?
3. Is the response a superset (correct answer + extra details)?
4. For numbers: does the core number match, ignoring hedging/qualifiers?
5. For abstentions: does the response effectively decline to answer?
Only answer "no" if, after this analysis, a core concept is entirely unaddressed or contradicted.

Question: {question}

Correct Answer: {answer}

Model Response: {response}

Think step-by-step in <judge_thinking> tags, then give your final verdict as exactly "yes" or "no" on a new line after the closing tag."""


# ---------------------------------------------------------------- rendering ----

def answer_prompt(row, question_date):
    """The full prompt for one (question, k) row: memories oldest-first, then verbatim turns."""
    return ANSWER_PROMPT.format(context=context_block(row), question_date=question_date, question=row["question"])


def final_answer(text):
    return text.strip()


JUDGES = {
    "official": ("official LongMemEval judge, one template per question type (OFFICIAL_JUDGE)",
                 lambda: "".join(sorted(OFFICIAL_JUDGE.values()))),
    "mem0": ("mem0 LongMemEval judge (MEM0_JUDGE)", lambda: MEM0_JUDGE),
    "cognis": ("Lyzr Cognis judge, their published LoCoMo grader (COGNIS_JUDGE)", lambda: COGNIS_JUDGE),
}


def judge_prompt(judge, row, response):
    args = dict(question=row["question"], answer=str(row["gold"]), response=response)
    if judge == "mem0":
        return MEM0_JUDGE.format(**args)
    if judge == "cognis":
        return COGNIS_JUDGE.format(**args)
    return OFFICIAL_JUDGE["abstention" if row.get("abstention") else row["type"]].format(**args)


def judge_verdict(judge, text):
    """True when the judge passed the answer. Official: `yes` in a 10-token reply.
    mem0: the line after </judge_thinking>. Cognis: a CORRECT/WRONG label, usually as JSON."""
    if judge == "cognis":
        up = text.upper()
        return "CORRECT" in up and "WRONG" not in up.replace("CORRECT", "")
    if judge == "mem0" and "</judge_thinking>" in text:
        text = text.split("</judge_thinking>")[-1]
    return "yes" in text.strip().lower()[:20]


def judge_max_tokens(judge, reasoning):
    """The official judge answers in one word; the others explain themselves first."""
    return 2000 if reasoning else {"official": 10, "cognis": 300, "mem0": 800}[judge]


def fingerprints(judge):
    h = lambda t: hashlib.sha256(t.encode()).hexdigest()[:8]
    name, text = JUDGES[judge]
    return {"answer": {"name": "default LongMemEval answer prompt (ANSWER_PROMPT)", "file": "prompts.py",
                       "sha": h(ANSWER_PROMPT)},
            "judge": {"name": name, "file": "prompts.py", "sha": h(text())}}
