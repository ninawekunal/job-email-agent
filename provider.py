# Review guide
# Read first: ask_model. It is the only function in this file.
# Decisions:
#   - One function, so using a different model means editing only this file.
#   - The model is told the exact answer shape, so it cannot write a free sentence.
#   - Temperature is 0, so the same email gets the same answer on every run.


# a user prompt is the specific task, question, or data you send in a given turn to that model.

# A system prompt sets the AI's persistent role, rules, tone, and boundaries across interactions

from ollama import chat

from prompt_config import PROMPT_CONFIG

MODEL = PROMPT_CONFIG["model"]
# How creative the replies can be, from 0 to 2. 0 gives the same answer each time.
TEMPERATURE = PROMPT_CONFIG["temperature"]
# Added after every system prompt. It lives up here so run_evals.py can save the exact text the model saw.
INSTRUCTIONS = PROMPT_CONFIG["instructions"]


def ask_model(system_prompt: str, prompt: str, choices: list[str]) -> str | None:
    # The shape forces the fields to exist.
    # Prompt tells the model how to fill them.

    answer_shape = {
        "type": "object",
        "properties": {
            # model finds proof first before picking an answer.
            "evidence": {
                "type": "array",
                "items": {
                    "type": "string",
                },
            },
            "answer": {"type": "string", "enum": choices},
            "confidence": {"type": "integer"},
        },
        "required": ["evidence", "answer", "confidence"],
    }
    # We get back something like:
    # {"evidence": ["move forward with other candidates"], "answer": "rejected", "confidence": 90}

    response = chat(
        model=MODEL,
        messages=[
            # Our standing rules. The email never goes in here.
            {
                "role": "system",
                "content": system_prompt + INSTRUCTIONS,
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        format=answer_shape,  # How I want the output to be.
        options={
            "temperature": TEMPERATURE
        },  # how creative the responses can be. Value from 0 to 2, 2 being creative.
    )
    return response.message.content
