# Decisions:
#   - The tuned prompt and settings live in prompt.json, which git ignores, so the code can be public and the prompt stays private.
#   - Without prompt.json, the simple demo prompt is used, so anyone can clone the repo and run it.
#   - Only text and numbers are kept in the file, never code, because running code from a downloaded file is not safe.
import json
import os

from email_types import PromptConfig

PRIVATE_FILE = "prompt.json"
DEMO_FILE = "prompt.example.json"


def load_prompt_config() -> PromptConfig:
    if os.path.exists(PRIVATE_FILE):
        config_path = PRIVATE_FILE
    else:
        print("No prompt.json found, so using the demo prompt.")
        config_path = DEMO_FILE
    with open(config_path) as config_file:
        return json.load(config_file)


PROMPT_CONFIG = load_prompt_config()
