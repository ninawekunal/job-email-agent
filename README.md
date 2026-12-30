# Job Email Agent

This project reads job-search emails from Gmail and sorts each one into a class: `applied`, `rejected`, `in_progress` or `other`.
It uses a local language model, so no email leaves your computer for classification.
It also scores every prompt on a labeled set of real emails, so a prompt change can be measured instead of guessed.

## Status

| Part | State |
|---|---|
| Read new Gmail messages with a saved cursor | Working |
| Build a labeled eval set from Gmail labels | Working |
| Classify an email with a local model | Working |
| Score a prompt and save each run | Working |
| Classify new mail automatically as it arrives | Planned |
| AWS deployment, label writing and dashboard | Planned |

## System design

This is the target design.
Only the local parts listed as working above are built today.

![System design: Gmail sends a note to Pub/Sub, a worker on AWS fetches the new mail and queues it, and a second worker classifies it, applies a Gmail label and updates a job board. A GitHub Action builds a dashboard from counts only.](docs/system-design.png)

1. Gmail tells a Pub/Sub topic that something changed, without sending the email itself.
2. A small function checks that the call really came from Google, then starts the read worker.
3. The read worker fetches new mail, stores the body in S3, creates a job in DynamoDB and puts its id on a queue.
4. The classify worker takes one job at a time, asks the model for a class and applies the Gmail label.
5. A job that fails five times moves to a dead-letter queue, where it waits for a person to look at it.
6. A schedule also starts the read worker every 15 minutes, in case a notification is lost.

## How it works today

```
Gmail labels -> build_eval_set.py -> eval_data/emails.jsonl
                                              |
prompt.json  -> classifier.py  <------- run_evals.py -> eval_data/runs/<time>/
                     |                                    summary.json
                 provider.py -> Ollama                    details.json
```

| File | What it does |
|---|---|
| `poll_gmail.py` | Lists new inbox mail since the last run |
| `build_eval_set.py` | Turns hand-labeled Gmail messages into an eval set |
| `prompt_config.py` | Loads the private prompt, or the demo prompt |
| `classifier.py` | Builds the prompt and checks the model's reply |
| `provider.py` | The only file that talks to the model |
| `run_evals.py` | Scores the prompt and saves the results |
| `trick_emails.py` | Made-up emails that try to fool the model |
| `email_types.py` | Shared types |

## Setup

You need Python 3.11 or newer, [Ollama](https://ollama.com) and a Gmail account.

1. Install the packages and download the model.

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ollama pull llama3.2
   ```

2. In Google Cloud, turn on the Gmail API and create an OAuth client of type "Desktop app".
   Save its file as `credentials.json` in this folder.

3. Change `LABEL_TO_CLASS` in `build_eval_set.py` to match your own Gmail labels.

4. To tune your own prompt, copy the demo prompt and edit the copy.
   Git ignores `prompt.json`, and the demo prompt is used when it is missing.

   ```bash
   cp prompt.example.json prompt.json
   ```

## Run it

```bash
.venv/bin/python build_eval_set.py   # save up to 50 labeled emails per class
.venv/bin/python run_evals.py        # score the prompt on them
.venv/bin/python poll_gmail.py       # list mail that arrived since the last run
```

The first Gmail command opens a browser so you can log in.
The app asks for read-only access.

## Results so far

This is the first recorded run, with llama3.2 on 200 emails, 50 per class.
It was made with an early version of the private prompt, before long emails were cut and before the rules moved to a system message.

**Correct: 123 of 200**

| Class | Recall (real ones it found) | Precision (its answers that were right) |
|---|---|---|
| applied | 31 of 50 | 31 of 66 |
| rejected | 19 of 50 | 19 of 23 |
| in_progress | 36 of 50 | 36 of 61 |
| other | 37 of 50 | 37 of 50 |

Rejections are the weakest class: 17 of the 50 were called `applied`.

## Design choices

- **Hand-applied Gmail labels are the right answers.** No model labels the eval set.
- **A bad reply counts as `invalid`.** It is not hidden inside `other`, and it does not stop a run.
- **Email text is treated as untrusted.** Rules go in a system message, the email goes inside tags, and the model may only answer with one of the four classes.
- **That guard is not enough alone.** In a small test, three of four trick emails still fooled llama3.2, so no action should run on an answer without a check.
- **Private data stays out of git.** Logins, real emails, saved runs and the tuned prompt are all ignored.
