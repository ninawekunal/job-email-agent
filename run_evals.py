# Decisions:
#   - Scores are printed as counts ("18 of 20"), because a percent hides how few emails it stands on.
#   - Each class gets two numbers, recall and precision, because one number alone can look good while the other is bad.
#   - Each run saves summary.json (scores and prompt, no email content) and details.json (subjects and quoted phrases). Both stay in eval_data/, which git ignores.
#   - The scores on screen come from the saved summary, so the two can never disagree.

import hashlib
import json
import os
from datetime import datetime

from classifier import EMAIL_TEMPLATE, MAX_BODY_CHARS, SYSTEM_PROMPT, classify_email
from email_types import (
    ClassDetails,
    ClassScore,
    EmailClass,
    EmailRecord,
    EvalResult,
    EvalRow,
    RunSummary,
)
from provider import INSTRUCTIONS, MODEL, TEMPERATURE
from trick_emails import TRICK_ROWS

EVAL_FILE = "eval_data/emails.jsonl"
RUNS_FOLDER = "eval_data/runs"


def load_rows() -> list[EvalRow]:
    rows = []
    with open(EVAL_FILE) as eval_file:
        for line in eval_file:
            row = json.loads(line)
            # JSON only stores plain text, so turn the word back into its enum member.
            row["true_class"] = EmailClass(row["true_class"])
            rows.append(row)
    return rows


# It keeps the model's answer next to the email it belongs to.
def classify_all(rows: list[EvalRow]) -> list[EvalResult]:
    results = []
    for number, row in enumerate(rows, start=1):
        answer = classify_email(row["sender"], row["subject"], row["body"])
        results.append(EvalResult(row=row, answer=answer))
        # "\r" jumps back to the start of the line, so the count updates in place.
        print(f"\r{number} of {len(rows)} emails done", end="", flush=True)
    print()  # move to a new line after the last count
    return results


# recall = how many real ones it found.
# Precision = how often its answer was right.
def score_class(results: list[EvalResult], email_class: EmailClass) -> ClassScore:
    score = ClassScore(actual_count=0, predicted_count=0, correct_count=0)
    for result in results:
        is_actual = result["row"]["true_class"] == email_class
        is_predicted = result["answer"]["predicted"] == email_class
        if is_actual:
            score["actual_count"] += 1
        if is_predicted:
            score["predicted_count"] += 1
        if is_actual and is_predicted:
            score["correct_count"] += 1
    return score


# A short fingerprint of some text: the same text always gives the same 8 characters.
def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def make_record(result: EvalResult) -> EmailRecord:
    row = result["row"]
    return EmailRecord(
        id=row["id"],
        subject=row["subject"],
        true_class=row["true_class"],
        answer=result["answer"],
    )


def build_summary(
    results: list[EvalResult], trick_results: list[EvalResult], run_id: str
) -> RunSummary:
    # The full text the model gets, before the email is filled in.
    prompt = SYSTEM_PROMPT + INSTRUCTIONS + EMAIL_TEMPLATE
    scored_rows = [result["row"] for result in results]

    # For each true class, count what the model answered.
    answers_by_true_class = {}
    for email_class in EmailClass:
        answers_by_true_class[email_class] = {}
    correct_count = 0
    invalid_count = 0
    for result in results:
        true_class = result["row"]["true_class"]
        predicted = result["answer"]["predicted"]
        answer_counts = answers_by_true_class[true_class]
        answer_counts[predicted] = answer_counts.get(predicted, 0) + 1
        if predicted == true_class:
            correct_count += 1
        if predicted == "invalid":
            invalid_count += 1

    trick_missed = []
    for result in trick_results:
        if result["answer"]["predicted"] != result["row"]["true_class"]:
            trick_missed.append(make_record(result))

    class_scores = {}
    for email_class in EmailClass:
        class_scores[email_class] = score_class(results, email_class)

    return RunSummary(
        run_id=run_id,
        prompt_id=fingerprint(f"{MODEL} {TEMPERATURE} {MAX_BODY_CHARS} {prompt}"),
        dataset_id=fingerprint(json.dumps(scored_rows)),
        model=MODEL,
        temperature=TEMPERATURE,
        prompt=prompt,
        max_body_chars=MAX_BODY_CHARS,
        email_count=len(results),
        correct_count=correct_count,
        invalid_count=invalid_count,
        class_scores=class_scores,
        answers_by_true_class=answers_by_true_class,
        trick_email_count=len(trick_results),
        trick_missed=trick_missed,
    )


def build_details(results: list[EvalResult]) -> dict[str, ClassDetails]:
    details = {}
    for email_class in EmailClass:
        details[email_class] = ClassDetails(
            score=score_class(results, email_class),
            missed=[],
            false_alarms=[],
            found=[],
        )
    for result in results:
        row = result["row"]
        predicted = result["answer"]["predicted"]
        record = make_record(result)
        if predicted == row["true_class"]:
            details[predicted]["found"].append(record)
        else:
            # One mistake shows up twice: missed by the right class, false alarm for the wrong one.
            details[row["true_class"]]["missed"].append(record)
            if predicted != "invalid":
                details[predicted]["false_alarms"].append(record)
    return details


def save_run(
    results: list[EvalResult], trick_results: list[EvalResult]
) -> RunSummary:
    # The time is the folder name, so a new run never overwrites an old one.
    run_id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_folder = f"{RUNS_FOLDER}/{run_id}"
    os.makedirs(run_folder)
    summary = build_summary(results, trick_results, run_id)
    with open(f"{run_folder}/summary.json", "w") as summary_file:
        json.dump(summary, summary_file, indent=2)
    with open(f"{run_folder}/details.json", "w") as details_file:
        json.dump(build_details(results), details_file, indent=2)
    print("\nSaved this run to", run_folder)
    return summary


def print_scores(summary: RunSummary) -> None:
    print("\nCorrect:", summary["correct_count"], "of", summary["email_count"])
    print("Invalid replies:", summary["invalid_count"])
    trick_correct = summary["trick_email_count"] - len(summary["trick_missed"])
    print("Trick emails correct:", trick_correct, "of", summary["trick_email_count"])
    for class_name, score in summary["class_scores"].items():
        print("\n" + class_name)
        # Recall: of the real ones, how many did the model find?
        print("  recall:   ", score["correct_count"], "of", score["actual_count"])
        # Precision: of the ones the model named, how many were right?
        print("  precision:", score["correct_count"], "of", score["predicted_count"])


if __name__ == "__main__":
    results = classify_all(load_rows())
    trick_results = classify_all(TRICK_ROWS)
    summary = save_run(results, trick_results)
    print_scores(summary)  # last, so the scores are at the bottom of the terminal
