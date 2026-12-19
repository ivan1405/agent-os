"""`agentos-ci affected`: print and export the CI jobs for changed paths read from stdin."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from agentos_ci.affected import Impact, Repo, Selection


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentos-ci")
    commands = parser.add_subparsers(dest="command", required=True)
    affected = commands.add_parser(
        "affected", help="select CI jobs for the changed paths on stdin (one per line)"
    )
    affected.add_argument("--all", action="store_true", help="select every job")
    affected.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    args = parser.parse_args(argv)

    repo = Repo.load(args.root)
    if args.all:
        changes: list[tuple[str, Impact]] = []
        selection = repo.select_all()
    else:
        paths = sorted({line.strip() for line in sys.stdin if line.strip()})
        changes = [(path, repo.impact(path)) for path in paths]
        selection = repo.select(impact for _, impact in changes)

    outputs = selection.outputs()
    print(json.dumps(outputs, indent=2))
    _append(os.environ.get("GITHUB_OUTPUT"), "".join(f"{k}={v}\n" for k, v in outputs.items()))
    _append(os.environ.get("GITHUB_STEP_SUMMARY"), summary(selection, changes, args.all))
    return 0


def summary(selection: Selection, changes: Sequence[tuple[str, Impact]], forced: bool) -> str:
    def names(values: Sequence[str]) -> str:
        return ", ".join(f"`{value}`" for value in values) or "none"

    lines = ["## CI selection", ""]
    if forced:
        lines += ["Every job runs (push or manual run).", ""]
    lines += [
        "| Job | Runs |",
        "| --- | --- |",
        f"| python | {names(selection.python)} |",
        f"| system | {names(selection.suites)} |",
        f"| compose | {'yes' if selection.compose else 'no'} |",
        f"| frontend | {'yes' if selection.frontend else 'no'} |",
        "",
    ]
    if changes:
        lines += [
            f"<details><summary>{len(changes)} changed paths</summary>",
            "",
            "| Path | Selects |",
            "| --- | --- |",
            *(f"| `{path}` | {impact.describe()} |" for path, impact in changes),
            "",
            "</details>",
            "",
        ]
    return "\n".join(lines)


def _append(path: str | None, text: str) -> None:
    if path:
        with Path(path).open("a", encoding="utf-8") as file:
            file.write(text)


if __name__ == "__main__":
    sys.exit(main())
