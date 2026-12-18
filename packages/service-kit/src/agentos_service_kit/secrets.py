from pathlib import Path


class SecretUnavailableError(RuntimeError):
    pass


def read_secret(path: str | Path) -> str:
    """Read a generated secret file. Errors name the file, never its content."""
    secret_path = Path(path)
    try:
        value = secret_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise SecretUnavailableError(f"secret file {secret_path.name} is not readable") from exc
    if not value:
        raise SecretUnavailableError(f"secret file {secret_path.name} is empty")
    return value
