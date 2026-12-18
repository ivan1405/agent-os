"""Backward-compatibility rules for versioned JSON schemas (additive changes only)."""

import subprocess
from pathlib import Path
from typing import Any

from agentos_tests.repo import REPO_ROOT


def _types(schema: dict[str, Any]) -> set[str] | None:
    value = schema.get("type")
    if value is None:
        return None
    return {value} if isinstance(value, str) else set(value)


def breaking_changes(old: Any, new: Any, path: str = "$") -> list[str]:
    """Changes that break producers or consumers of an existing major version."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return [] if old == new else [f"{path}: schema replaced"]
    problems: list[str] = []
    old_types, new_types = _types(old), _types(new)
    if old_types is not None and (new_types is None or not old_types <= new_types):
        if new_types is not None:
            problems.append(
                f"{path}: type narrowed from {sorted(old_types)} to {sorted(new_types)}"
            )
    if "const" in old and old.get("const") != new.get("const"):
        problems.append(f"{path}: const changed from {old['const']!r} to {new.get('const')!r}")
    if "enum" in old:
        allowed: list[Any] = new["enum"] if "enum" in new else old["enum"]
        removed = [value for value in old["enum"] if value not in allowed]
        if removed:
            problems.append(f"{path}: enum values removed {removed}")
    if old.get("pattern") != new.get("pattern") and "pattern" in new:
        problems.append(f"{path}: pattern changed")
    added_required = sorted(set(new.get("required", [])) - set(old.get("required", [])))
    if added_required:
        problems.append(f"{path}: newly required {added_required}")
    if (
        old.get("additionalProperties", True) is not False
        and new.get("additionalProperties") is False
    ):
        problems.append(f"{path}: object closed to additional properties")
    old_props, new_props = old.get("properties") or {}, new.get("properties") or {}
    for name, sub in old_props.items():
        if name not in new_props:
            problems.append(f"{path}.{name}: property removed")
        else:
            problems += breaking_changes(sub, new_props[name], f"{path}.{name}")
    for key in ("items",):
        if isinstance(old.get(key), dict):
            problems += breaking_changes(old[key], new.get(key, {}), f"{path}[]")
    for key in ("allOf", "anyOf", "oneOf"):
        old_list, new_list = old.get(key) or [], new.get(key) or []
        if len(old_list) != len(new_list):
            if old_list:
                problems.append(
                    f"{path}: {key} branches changed from {len(old_list)} to {len(new_list)}"
                )
            continue
        for index, (a, b) in enumerate(zip(old_list, new_list, strict=True)):
            problems += breaking_changes(a, b, f"{path}.{key}[{index}]")
    return problems


def _git(*args: str, root: Path = REPO_ROOT) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )
    return result.stdout if result.returncode == 0 else None


def baseline_commit(base_ref: str, root: Path = REPO_ROOT) -> str | None:
    """The fork point of HEAD and the base branch: contracts as they were before this branch."""
    merge_base = _git("merge-base", "HEAD", base_ref, root=root)
    return merge_base.strip() if merge_base else None


def file_at(commit: str, relative_path: str, root: Path = REPO_ROOT) -> str | None:
    return _git("show", f"{commit}:{relative_path}", root=root)
