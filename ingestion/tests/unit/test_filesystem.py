import os
from pathlib import Path, PurePosixPath

import pytest

from agentos_ingestion.connectors.filesystem import (
    RootUnavailableError,
    UnsafeRootError,
    check_root,
    discover,
    open_verified,
)


def _jsonl(relative: PurePosixPath) -> bool:
    return relative.suffix == ".jsonl"


def test_home_directory_its_parents_and_system_roots_are_refused(tmp_path: Path) -> None:
    home = tmp_path / "home" / "someone"
    (home / ".claude" / "projects").mkdir(parents=True)
    for candidate in (home, tmp_path / "home", Path("/")):
        with pytest.raises(UnsafeRootError):
            check_root(candidate, str(home))
    assert check_root(home / ".claude" / "projects", str(home)) == home / ".claude" / "projects"


def test_missing_root_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(RootUnavailableError):
        check_root(tmp_path / "absent", "/nonexistent-home")


def test_discovery_skips_links_leaving_the_root_and_keeps_links_inside(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    (root / "project").mkdir(parents=True)
    outside.mkdir()
    (root / "project" / "a.jsonl").write_text("{}\n")
    (root / "project" / "notes.txt").write_text("x")
    (root / ".hidden.jsonl").write_text("{}\n")
    (outside / "secret.jsonl").write_text("{}\n")
    os.symlink(outside / "secret.jsonl", root / "escape.jsonl")
    os.symlink(outside, root / "escape-dir")
    os.symlink(root / "project" / "a.jsonl", root / "alias.jsonl")

    found = discover(root.resolve(), _jsonl, max_files=10, max_depth=4)

    assert [str(item.relative) for item in found.files] == ["alias.jsonl", "project/a.jsonl"]
    assert found.links_outside_root == 2
    assert found.too_many_files is False
    assert found.files[0].real_path == (root / "project" / "a.jsonl").resolve()


def test_discovery_honours_depth_and_file_limits(tmp_path: Path) -> None:
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (deep / "deep.jsonl").write_text("{}\n")
    for name in ("1.jsonl", "2.jsonl", "3.jsonl"):
        (tmp_path / name).write_text("{}\n")

    shallow = discover(tmp_path, _jsonl, max_files=10, max_depth=2)
    assert [str(item.relative) for item in shallow.files] == ["1.jsonl", "2.jsonl", "3.jsonl"]
    limited = discover(tmp_path, _jsonl, max_files=2, max_depth=5)
    assert limited.too_many_files is True
    assert len(limited.files) == 2


def test_open_refuses_a_file_replaced_after_discovery(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_text("{}\n")
    found = discover(tmp_path, _jsonl, max_files=10, max_depth=1).files[0]
    replacement = tmp_path / "b.jsonl"
    replacement.write_text('{"new":1}\n')
    os.replace(replacement, path)
    with pytest.raises(OSError, match="changed"):
        open_verified(found)
