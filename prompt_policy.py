"""Named request checks for synthetic data used in the gateway demo."""

import re
from typing import NamedTuple

DEMO_CREDENTIAL_RULE = "block_demo_credential"
EXAMPLE_EMAIL_RULE = "redact_example_email"
EXAMPLE_EMAIL = re.compile(
    r"(?<![\w.+@-])[A-Z0-9._%+-]+@example\.com(?![\w-]|\.[A-Z0-9])",
    re.IGNORECASE | re.ASCII,
)


class Inspection(NamedTuple):
    decision: str
    prompt: str | None
    rule_id: str | None


def inspect_prompt(prompt):
    # A blocking match takes priority even if the same prompt needs redaction.
    if "DEMO_SECRET_" in prompt:
        return Inspection("block", None, DEMO_CREDENTIAL_RULE)

    redacted, matches = EXAMPLE_EMAIL.subn("[REDACTED_EMAIL]", prompt)
    if matches:
        return Inspection("redact", redacted, EXAMPLE_EMAIL_RULE)

    return Inspection("allow", prompt, None)
