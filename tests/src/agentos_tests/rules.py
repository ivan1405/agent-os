"""Repository-wide data rules from AGENTS.md and contracts/events/README.md."""

# Payloads carry identifiers, counts and metrics; never prompts, outputs, tool arguments,
# secrets or raw file paths. These property names, when they hold strings, would carry them.
CONTENT_PROPERTY_NAMES = frozenset(
    {
        "prompt",
        "prompts",
        "instructions",
        "system_prompt",
        "completion",
        "content",
        "transcript",
        "output_text",
        "arguments",
        "tool_arguments",
        "tool_input",
        "secret",
        "password",
        "api_key",
        "access_token",
        "refresh_token",
        "file_path",
        "raw_path",
        "path",
        "cwd",
    }
)

# Money is a decimal string in JSON, never a float.
MONEY_NAME_PARTS = ("cost", "amount", "price", "budget")


def is_money_name(name: str) -> bool:
    lowered = name.lower()
    return any(part in lowered for part in MONEY_NAME_PARTS)
