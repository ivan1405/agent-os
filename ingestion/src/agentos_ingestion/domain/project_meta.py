"""Derived, privacy-safe project display metadata. Raw absolute paths are never retained."""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from agentos_ingestion.domain import identity

_SCP_REMOTE = re.compile(r"^(?:[^@/\s]+@)?([A-Za-z0-9.-]{2,253}):([^/\s].*)$")
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:[\\/]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MAX_NAME = 120
_MAX_REPO = 200


@dataclass(frozen=True, slots=True)
class ProjectMetadata:
    """Display-only metadata derived from local tool logs (never raw absolute paths)."""

    display_name: str | None = None
    repository: str | None = None
    remote_host: str | None = None
    branch: str | None = None

    @property
    def empty(self) -> bool:
        return not (self.display_name or self.repository or self.remote_host or self.branch)

    def merge(self, other: "ProjectMetadata | None") -> "ProjectMetadata":
        if other is None:
            return self
        return ProjectMetadata(
            display_name=other.display_name or self.display_name,
            repository=other.repository or self.repository,
            remote_host=other.remote_host or self.remote_host,
            branch=other.branch or self.branch,
        )


def _clean_text(value: Any, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or _CONTROL.search(cleaned):
        return None
    return cleaned[:max_len]


def basename_from_path(raw: Any) -> str | None:
    """Extract only the final folder name from a POSIX or Windows path. Never returns a path."""
    cleaned = _clean_text(raw, 4096)
    if not cleaned:
        return None
    normalized = cleaned.replace("\\", "/").rstrip("/")
    if not normalized:
        return None
    # Reject bare Windows drive like "C:"
    if len(normalized) == 2 and normalized[1] == ":" and normalized[0].isalpha():
        return None
    base = normalized.rsplit("/", 1)[-1].strip()
    if not base or base in (".", "..", "~"):
        return None
    return base[:_MAX_NAME]


def _clean_repo_path(path: str) -> tuple[str | None, str | None]:
    stripped = path.strip().strip("/")
    if stripped.endswith(".git"):
        stripped = stripped[:-4]
    stripped = stripped.strip("/")
    if not stripped or len(stripped) > _MAX_REPO or _CONTROL.search(stripped):
        return None, None
    segments = stripped.split("/")
    if any(not seg or seg in (".", "..") or any(c.isspace() for c in seg) for seg in segments):
        return None, None
    repo = "/".join(segments)
    return repo, segments[-1][:_MAX_NAME]


def parse_git_remote(raw: Any) -> tuple[str | None, str | None, str | None]:
    """Parse a git remote URL into (remote_host, repository, repo_name).

    Credentials (userinfo) and local filesystem paths are never returned.
    """
    cleaned = _clean_text(raw, 2048)
    if not cleaned:
        return None, None, None
    if _DRIVE_PREFIX.match(cleaned) or cleaned.startswith(("/", "\\", "~")):
        name = basename_from_path(cleaned)
        if name and name.endswith(".git") and len(name) > 4:
            name = name[:-4]
        return None, None, name

    if "://" in cleaned:
        try:
            parts = urlsplit(cleaned)
        except ValueError:
            return None, None, None
        scheme = parts.scheme.lower()
        if scheme == "file":
            name = basename_from_path(parts.path)
            if name and name.endswith(".git") and len(name) > 4:
                name = name[:-4]
            return None, None, name
        if scheme not in ("http", "https", "ssh", "git"):
            return None, None, None
        host = (parts.hostname or "").lower()
        if not host or not _HOST.match(host):
            return None, None, None
        repo, repo_name = _clean_repo_path(parts.path)
        if not repo:
            return None, None, None
        return host, repo, repo_name

    match = _SCP_REMOTE.match(cleaned)
    if match:
        host = match.group(1).lower()
        if not _HOST.match(host):
            return None, None, None
        repo, repo_name = _clean_repo_path(match.group(2))
        if not repo:
            return None, None, None
        return host, repo, repo_name

    return None, None, None


def clean_repository(raw: Any) -> tuple[str | None, str | None, str | None]:
    """Normalize an explicit repository value (either `owner/repo` or a remote URL)."""
    cleaned = _clean_text(raw, 2048)
    if not cleaned:
        return None, None, None
    if "://" in cleaned or _SCP_REMOTE.match(cleaned):
        return parse_git_remote(cleaned)
    if _DRIVE_PREFIX.match(cleaned) or cleaned.startswith(("/", "\\", "~")):
        return None, None, None
    if "\\" in cleaned:
        return None, None, None
    repo, repo_name = _clean_repo_path(cleaned)
    return None, repo, repo_name


def clean_branch(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if cleaned.startswith("refs/heads/"):
        cleaned = cleaned[len("refs/heads/") :]
    if (
        not cleaned
        or cleaned == "HEAD"
        or len(cleaned) > _MAX_NAME
        or _CONTROL.search(cleaned)
        or any(ch.isspace() for ch in cleaned)
    ):
        return None
    return cleaned


def derive_project_metadata(
    *,
    cwd: Any = None,
    git_root: Any = None,
    repository: Any = None,
    remote_url: Any = None,
    branch: Any = None,
) -> ProjectMetadata | None:
    """Build privacy-safe project display metadata from raw producer log fields."""
    host, repo, repo_name = parse_git_remote(remote_url)
    if repo is None and repository is not None:
        r_host, r_repo, r_name = clean_repository(repository)
        host = host or r_host
        repo = r_repo
        repo_name = repo_name or r_name
    display_name = repo_name or basename_from_path(git_root) or basename_from_path(cwd)
    clean_b = clean_branch(branch)
    meta = ProjectMetadata(
        display_name=display_name,
        repository=repo,
        remote_host=host,
        branch=clean_b,
    )
    return None if meta.empty else meta


def default_label(
    project_key: str,
    *,
    repository: str | None = None,
    display_name: str | None = None,
) -> str:
    """Default project label (without owner alias): repository, else derived name, else redacted hash."""
    return repository or display_name or identity.default_project_label(project_key)


def effective_label(
    project_key: str,
    *,
    alias: str | None = None,
    repository: str | None = None,
    display_name: str | None = None,
) -> str:
    """Effective display label for a project or session: owner alias wins over derived metadata."""
    return alias or default_label(project_key, repository=repository, display_name=display_name)
