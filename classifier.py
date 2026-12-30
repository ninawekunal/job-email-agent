# Decisions:
#   - The model may answer with one of four words, and code checks the answer again, because a model can always reply with something else.
#   - A reply that is not one of the four words becomes "invalid", not "other", so the evals can count how often that happens.
#   - An empty reply is also "invalid", so one bad reply does not stop a whole eval run.
#   - The rules go in a system message and the email goes in <email> tags, because a stranger wrote the email and could put orders in it.
#   - "invalid" is not in EmailClass, because it is a failed reply and not a kind of email.

import json
import re

from email_types import EmailClass, ModelAnswer
from prompt_config import PROMPT_CONFIG
from provider import ask_model

# llama3.2 reads at most 4,096 tokens (word pieces) here. Past that, Ollama drops the START of the prompt,
# which holds our class rules. So we cut the body ourselves.
MAX_BODY_CHARS = PROMPT_CONFIG["max_body_chars"]

# The plain words the model may answer with, taken from the enum.
CLASSES = [email_class.value for email_class in EmailClass]

SYSTEM_PROMPT = PROMPT_CONFIG["system_prompt"]

EMAIL_TEMPLATE = """<email>
{email_text}
</email>"""


def build_prompt(sender: str, subject: str, body: str) -> str:
    short_body = body[
        :MAX_BODY_CHARS
    ]  # job emails usually say the important part first
    email_text = f"From: {sender}\nSubject: {subject}\n\n{short_body}"
    # Remove any <email> tags the sender wrote, so they cannot close our tag early.
    email_text = re.sub(r"</?email>", "", email_text, flags=re.IGNORECASE)
    return EMAIL_TEMPLATE.format(email_text=email_text)


def parse_answer(reply: str | None) -> ModelAnswer:
    invalid_answer = ModelAnswer(
        predicted="invalid", evidence=[], confidence=None, raw_reply=reply
    )
    # The model can send back no text at all, which is also a failed reply.
    if not reply:
        return invalid_answer
    # The reply is text like {"evidence": ["move forward with other candidates"], "answer": "rejected", "confidence": 90}, so turn it into a dict first.
    try:
        fields = json.loads(reply)
        answer = fields["answer"]
    except (ValueError, KeyError, TypeError):
        # Not JSON, or JSON without an "answer": count it, do not crash.
        return invalid_answer
    if answer in CLASSES:
        return ModelAnswer(
            predicted=EmailClass(answer),  # turn the word into its enum member
            evidence=fields.get("evidence", []),
            confidence=fields.get("confidence"),
            raw_reply=None,
        )
    else:
        return invalid_answer


def classify_email(sender: str, subject: str, body: str) -> ModelAnswer:
    prompt = build_prompt(sender, subject, body)
    reply = ask_model(SYSTEM_PROMPT, prompt, CLASSES)
    return parse_answer(reply)
