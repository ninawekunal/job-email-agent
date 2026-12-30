# Decisions:
#   - Your hand-applied Gmail labels are the right answers, so nothing is labeled by a model.
#   - "other" means inbox mail with none of your job labels.
#   - An email with labels from two classes counts once, and the later stage wins (see CLASS_PRIORITY).
#   - Each class gets a random sample from all its labels, so one big label does not fill the whole class.
#   - Plain text is used first, and HTML only when there is none, because plain text needs no cleaning.

import base64
import html
import json
import os
import random
import re

from email_types import EmailClass, EvalRow, JobLabel
from poll_gmail import get_service

# Left: the Gmail label name, spelled exactly as in Gmail. Right: the class it means.
LABEL_TO_CLASS = {
    "Jobs/Applied": EmailClass.APPLIED,
    "Jobs/Applied/Linkedin": EmailClass.APPLIED,
    "Jobs/Referrals": EmailClass.APPLIED,
    "Jobs/Rejections": EmailClass.REJECTED,
    "Jobs/In Progress": EmailClass.IN_PROGRESS,
    "Jobs/Final Stage": EmailClass.IN_PROGRESS,
}

# If you have more than 50 emails per class, you can raise this, up to 250.
# The limit comes from collect_other: it asks for twice this number, and Gmail returns at most 500 per call.
MAX_PER_CLASS = 50
# Gmail limits how much we can read per minute. On that error, wait and try again, longer each time.
MAX_RETRIES = 8
# If an email has labels from two classes, the class listed first here wins.
CLASS_PRIORITY = [EmailClass.REJECTED, EmailClass.IN_PROGRESS, EmailClass.APPLIED]
EVAL_FILE = "eval_data/emails.jsonl"


def print_labels(service):
    response = service.users().labels().list(userId="me").execute()
    for label in response["labels"]:
        print(label["id"], "|", label["name"])


def find_label_ids(service) -> dict[str, JobLabel]:
    response = (
        service.users().labels().list(userId="me").execute(num_retries=MAX_RETRIES)
    )
    label_by_name = {}
    for label in response["labels"]:
        name = label["name"]
        if name in LABEL_TO_CLASS:  # skip labels that are not about jobs
            label_by_name[name] = JobLabel(
                gmail_id=label["id"],
                email_class=LABEL_TO_CLASS[name],
            )
    return label_by_name


# Find the first non-empty piece of the email with this type, such as "text/plain".
def find_part_text(payload: dict, mime_type: str) -> str:
    # If this piece has the type we want, decode it and stop here.
    if payload.get("mimeType") == mime_type:
        data = payload["body"].get("data", "")
        # Gmail may leave off the "=" padding that the decoder needs, so add it back.
        padded = data + "=" * (-len(data) % 4)
        return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")
    # Otherwise ask each piece inside this one, and keep the first text found.
    for part in payload.get("parts", []):
        text = find_part_text(part, mime_type)
        if text.strip() != "":
            return text
    return ""


# Keep only the words a person would read in an HTML email.
def html_to_text(html_text: str) -> str:
    # Drop hidden parts together with their content: comments, styles, scripts and the title.
    text = re.sub(r"<!--.*?-->", " ", html_text, flags=re.DOTALL)
    text = re.sub(
        r"<(style|script|title)\b.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE
    )
    # Drop every other tag, but keep the words around it.
    text = re.sub(r"<[^>]+>", " ", text)
    # Turn codes like "&amp;" back into "&".
    text = html.unescape(text)
    # Squeeze long runs of spaces and empty lines into single spaces.
    return " ".join(text.split())


def find_plain_text(payload: dict) -> str:
    plain_text = find_part_text(payload, "text/plain")
    if plain_text.strip() != "":
        return plain_text
    # No plain text in this email, so read the HTML version.
    return html_to_text(find_part_text(payload, "text/html"))


# Fetch one whole email
def fetch_message(service, message_id):
    return (
        service.users()
        .messages()
        .get(userId="me", id=message_id, format="full")
        .execute(num_retries=MAX_RETRIES)
    )


# Turn one email into one row
def message_to_row(message: dict, email_class: EmailClass) -> EvalRow:
    headers = {}
    for header in message["payload"]["headers"]:
        headers[header["name"]] = header["value"]

    return EvalRow(
        id=message["id"],
        sender=headers.get("From", ""),
        subject=headers.get("Subject", ""),
        body=find_plain_text(message["payload"]),
        true_class=email_class,
    )


# Get the id of every email that has one label
def list_message_ids(service, label_id: str) -> list[str]:
    message_ids = []
    page_token = None
    while True:
        response = (
            service.users()
            .messages()
            .list(
                userId="me",
                labelIds=[label_id],
                maxResults=500,  # the most Gmail gives in one page
                pageToken=page_token,  # None means "first page"
            )
            .execute(num_retries=MAX_RETRIES)
        )
        for item in response.get("messages", []):
            message_ids.append(item["id"])
        page_token = response.get("nextPageToken")
        if page_token is None:
            return message_ids


# Collecting the eval set here. label_by_name is what find_label_ids returns.
def collect_labeled(service, label_by_name: dict[str, JobLabel]) -> list[EvalRow]:
    rows = []
    seen_ids = set()  # emails that already belong to a class
    for email_class in CLASS_PRIORITY:
        # Put the emails from all labels of this class into one list.
        class_ids = []
        for label in label_by_name.values():
            if label["email_class"] != email_class:
                continue
            for message_id in list_message_ids(service, label["gmail_id"]):
                if message_id not in seen_ids:
                    seen_ids.add(message_id)
                    class_ids.append(message_id)

        # A fixed seed (42) picks the same emails each run, as long as the labels do not change.
        sample_size = min(MAX_PER_CLASS, len(class_ids))
        chosen_ids = random.Random(42).sample(class_ids, sample_size)
        for message_id in chosen_ids:
            message = fetch_message(service, message_id)
            rows.append(message_to_row(message, email_class))
    return rows


# Collect newest inbox emails that have none of your job labels.
def collect_other(service, label_by_name: dict[str, JobLabel]) -> list[EvalRow]:
    job_label_ids = set()
    for label in label_by_name.values():
        job_label_ids.add(label["gmail_id"])

    rows = []
    response = (
        service.users()
        .messages()
        .list(userId="me", labelIds=["INBOX"], maxResults=MAX_PER_CLASS * 2)
        .execute(num_retries=MAX_RETRIES)
    )
    for item in response.get("messages", []):
        if len(rows) == MAX_PER_CLASS:
            break  # we have enough, so stop reading more emails
        message = fetch_message(service, item["id"])
        has_job_label = False
        for label_id in message.get("labelIds", []):
            if label_id in job_label_ids:
                has_job_label = True
        # Mail with one of your job labels is not "other", so skip it.
        if not has_job_label:
            rows.append(message_to_row(message, EmailClass.OTHER))
    return rows


def build_eval_set() -> None:
    service = get_service()
    label_by_name = find_label_ids(service)
    rows = collect_labeled(service, label_by_name)
    rows = rows + collect_other(service, label_by_name)
    os.makedirs("eval_data", exist_ok=True)
    with open(EVAL_FILE, "w") as eval_file:
        eval_file.writelines(json.dumps(row) + "\n" for row in rows)
    print("Saved", len(rows), "emails to", EVAL_FILE)


if __name__ == "__main__":
    build_eval_set()
