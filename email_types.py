# Decisions:
#   - All shared types live here, and this file imports no Gmail or model code, so any file can use it cheaply.
#   - The file is not called types.py, because Python has a built-in module with that name and the two would clash.
#   - EvalRow is a TypedDict, because each row is saved as JSON and a TypedDict is already a plain dict.
#   - The key is "sender", not "from", because "from" is a reserved word in Python and classify_email also says sender.
from enum import StrEnum
from typing import Literal, TypedDict


class EmailClass(StrEnum):  # members compare equal to plain text, and print as it too
    APPLIED = "applied"  # NAME = value
    REJECTED = "rejected"
    IN_PROGRESS = "in_progress"
    OTHER = "other"


# One Gmail job label: its id in Gmail and the class it means.
class JobLabel(TypedDict):
    gmail_id: str
    email_class: EmailClass


# One line of the eval file: an email plus its right answer.
class EvalRow(TypedDict):
    id: str
    sender: str
    subject: str
    body: str
    true_class: EmailClass


# What the model said about one email.
class ModelAnswer(TypedDict):
    predicted: EmailClass | Literal["invalid"]
    evidence: list[str]  # phrases the model says it copied from the email
    confidence: int | None
    raw_reply: str | None  # kept only for invalid replies, to see what went wrong


# One graded email: the row, and what the model said about it.
class EvalResult(TypedDict):
    row: EvalRow
    answer: ModelAnswer


# The three counts behind recall and precision for one class.
class ClassScore(TypedDict):
    actual_count: int  # emails that really are this class
    predicted_count: int  # emails the model said are this class
    correct_count: int  # emails where both are true


# prompt.json: everything we tune.
class PromptConfig(TypedDict):
    system_prompt: str
    instructions: str  # added after the system prompt
    model: str
    temperature: float
    max_body_chars: int  # longer emails are cut to this length


# summary.json: how one prompt did on the whole eval set.
class RunSummary(TypedDict):
    run_id: str
    prompt_id: str  # same prompt, model, temperature and body limit = same id
    dataset_id: str  # same emails and labels = same id
    model: str
    temperature: float
    prompt: str
    max_body_chars: int  # longer emails are cut to this length
    email_count: int
    correct_count: int
    invalid_count: int
    class_scores: dict[str, ClassScore]
    answers_by_true_class: dict[str, dict[str, int]]
    trick_email_count: int  # made-up emails that try to fool the model
    trick_missed: list["EmailRecord"]  # the ones that fooled it


# One email inside details.json.
class EmailRecord(TypedDict):
    id: str
    subject: str
    true_class: EmailClass
    answer: ModelAnswer


# details.json has one of these per class.
class ClassDetails(TypedDict):
    score: ClassScore
    missed: list[EmailRecord]  # really this class, but the model said something else
    false_alarms: list[EmailRecord]  # the model said this class, but it is not
    found: list[EmailRecord]  # really this class, and the model said so
