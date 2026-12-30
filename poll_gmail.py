# Read first: sync_once, then handle_new_mail, then list_new_message_ids.
# Decisions:
#   - The cursor is Gmail's historyId, because Gmail tracks changes by it.
#   - The cursor is saved only after every email is handled,
#     so a crash repeats emails and never skips one.
#   - The scope is read-only, because this step never changes the mailbox.
#   - A 404 from history.list means the cursor is too old, so the script re-reads the newest 50 inbox emails and takes a fresh cursor.

# if scopes change, delete token json and login again.
import json
import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# import poll_gmail; s = poll_gmail.get_service()

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
CLIENT_SECRET_FILE = "credentials.json"  # scripts id card from google.
TOKEN_FILE = "token.json"  # saved login, written by this script.
CURSOR_FILE = "sync_state.json"  # The last historyID this script handled.


def get_service():
    credentials = None
    # token.json should exist After the first login. So the later runs should skip the browser

    if os.path.exists(TOKEN_FILE):
        credentials = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if credentials is None or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            # The short-lived path ran out. Swap the login for a new one
            credentials.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
            credentials = flow.run_local_server(port=0)  # opens the browser

        with open(TOKEN_FILE, "w") as token_file:
            token_file.write(credentials.to_json())
    return build("gmail", "v1", credentials=credentials)


def load_cursor():
    # No file name means this is the first run
    if not os.path.exists(CURSOR_FILE):
        return None
    with open(CURSOR_FILE) as cursor_file:
        return json.load(cursor_file)["history_id"]


def save_cursor(history_id):
    with open(CURSOR_FILE, "w") as cursor_file:
        json.dump({"history_id": history_id}, cursor_file)


def start_from_now(service):
    # Ask Gmail for Its counter right now, which is the historyID and store it.
    # Nothing is red here since there is no cursor stored earlier.
    profile = service.users().getProfile(userId="me").execute()
    save_cursor(profile["historyId"])
    print("Cursor saved:", profile["historyId"])


def list_new_message_ids(service, cursor):
    message_ids = []
    page_token = None
    while True:
        response = (
            service.users()
            .history()
            .list(
                userId="me",
                startHistoryId=cursor,
                historyTypes=["messageAdded"],
                labelId="INBOX",
                pageToken=page_token,  # None means "first page"
            )
            .execute()
        )
        for record in response.get("history", []):
            for added in record.get("messagesAdded", []):
                message_ids.append(added["message"]["id"])
        page_token = response.get("nextPageToken")
        if page_token is None:
            # Last page: its historyId is the new cursor.
            return message_ids, response["historyId"]


def print_email(service, message_id):
    try:
        message = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=message_id,
                format="metadata",
                metadataHeaders=["From", "Subject"],
            )
            .execute()
        )
    except HttpError as error:
        # 404 here means the email no longer exists, so skip it.
        if error.resp.status == 404:
            return
        raise
    headers = {}
    for header in message["payload"]["headers"]:
        headers[header["name"]] = header["value"]
    print(message_id, "|", headers.get("From"), "|", headers.get("Subject"))


def handle_new_mail(service, cursor):
    message_ids, newest_history_id = list_new_message_ids(service, cursor)
    for message_id in message_ids:
        print_email(service, message_id)
    # We should save the cursor last so that even if the worker crashes, This mail won't be skipped

    save_cursor(newest_history_id)
    print("Handled", len(message_ids), "new emails.")


def catch_up_after_gap(service):
    # Take the new cursor FIRST, so mail that arrives during the catch-up is kept.
    profile = service.users().getProfile(userId="me").execute()
    response = (
        service.users()
        .messages()
        .list(
            userId="me",
            labelIds=["INBOX"],
            maxResults=50,
        )
        .execute()
    )
    # The history is gone, so re-read the newest inbox emails directly.
    for message in response.get("messages", []):
        print_email(service, message["id"])
    save_cursor(profile["historyId"])


def sync_once():
    service = get_service()
    cursor = load_cursor()
    if cursor is None:
        start_from_now(service)
        print("Send yourself an email, then run this again.")
        return
    try:
        handle_new_mail(service, cursor)
    except HttpError as error:
        # 404 means our cursor is older than the history Gmail still keeps.
        if error.resp.status != 404:
            raise
        print("Cursor too old. Re-reading the newest inbox emails.")
        catch_up_after_gap(service)


if __name__ == "__main__":
    sync_once()
