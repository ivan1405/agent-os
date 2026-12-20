import pytest

from agentos_ingestion.domain.project_meta import (
    ProjectMetadata,
    basename_from_path,
    clean_branch,
    clean_repository,
    default_label,
    derive_project_metadata,
    effective_label,
    parse_git_remote,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/Users/alice/repos/agent-os", "agent-os"),
        ("/workspace/synthetic/ledger/", "ledger"),
        (r"C:\Users\alice\src\my-app", "my-app"),
        ("/", None),
        ("   ", None),
        (None, None),
        (123, None),
    ],
)
def test_basename_from_path(raw: object, expected: str | None) -> None:
    assert basename_from_path(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://github.com/ivan1405/agent-os.git",
            ("github.com", "ivan1405/agent-os", "agent-os"),
        ),
        (
            "https://token@github.com/ivan1405/agent-os",
            ("github.com", "ivan1405/agent-os", "agent-os"),
        ),
        ("git@github.com:ivan1405/agent-os.git", ("github.com", "ivan1405/agent-os", "agent-os")),
        (
            "ssh://git@gitlab.com:22/org/team/platform.git",
            ("gitlab.com", "org/team/platform", "platform"),
        ),
        ("/Users/alice/repos/agent-os", (None, None, "agent-os")),
        ("not a url", (None, None, None)),
        (None, (None, None, None)),
    ],
)
def test_parse_git_remote(raw: object, expected: tuple[str | None, str | None, str | None]) -> None:
    assert parse_git_remote(raw) == expected


def test_clean_repository_accepts_owner_repo_and_rejects_raw_paths() -> None:
    assert clean_repository("ivan1405/agent-os") == (None, "ivan1405/agent-os", "agent-os")
    assert clean_repository("https://github.com/ivan1405/agent-os.git") == (
        "github.com",
        "ivan1405/agent-os",
        "agent-os",
    )
    assert clean_repository("/Users/alice/repos/agent-os") == (None, None, None)
    assert clean_repository(r"C:\src\agent-os") == (None, None, None)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("main", "main"),
        ("refs/heads/feat/projects", "feat/projects"),
        ("HEAD", None),
        ("", None),
        ("bad\nbranch", None),
        ("x" * 200, None),
    ],
)
def test_clean_branch(raw: object, expected: str | None) -> None:
    assert clean_branch(raw) == expected


def test_derive_project_metadata_prefers_remote_then_repository_then_cwd_basename() -> None:
    from_remote = derive_project_metadata(
        cwd="/Users/alice/work/local-checkout",
        remote_url="git@github.com:ivan1405/agent-os.git",
        branch="refs/heads/main",
    )
    assert from_remote == ProjectMetadata(
        display_name="agent-os",
        repository="ivan1405/agent-os",
        remote_host="github.com",
        branch="main",
    )

    from_cwd = derive_project_metadata(
        cwd="/Users/alice/work/local-checkout",
        branch="feat/ui",
    )
    assert from_cwd == ProjectMetadata(
        display_name="local-checkout",
        repository=None,
        remote_host=None,
        branch="feat/ui",
    )
    assert "/Users/alice" not in repr(from_cwd)


def test_labels_follow_alias_then_repository_then_display_name_then_hash() -> None:
    key = "prj_0123456789abcdef0123"
    assert default_label(key, repository="ivan1405/agent-os", display_name="agent-os") == (
        "ivan1405/agent-os"
    )
    assert default_label(key, display_name="agent-os") == "agent-os"
    assert default_label(key) == "project 01234567"
    assert (
        effective_label(
            key, alias="Core app", repository="ivan1405/agent-os", display_name="agent-os"
        )
        == "Core app"
    )
