"""Which CI jobs a set of changed files needs.

Pull requests run only what their changed paths can break; pushes run everything. Rules:

- `.github/`, `infrastructure/`, root files and paths outside a known project run everything.
  `docs/`, `.gitignore` and Markdown outside projects, `contracts/` and `frontend/` run nothing.
- A Python project's `tests/` and Markdown run that project. Any other file in it also runs
  every project depending on it through `[tool.uv.sources]` paths and boots the stack:
  `compose` and the `integration` and `deployment` system suites, plus `resilience` when the
  system test project depends on it (`packages/messaging`).
- `tests/<suite>/` runs that system suite; the rest of `tests/` runs every suite.
- `frontend/` runs the frontend job; its image files also boot the stack.
- `contracts/` runs the projects and frontend whose code mentions the changed path (scanned, so
  new readers are picked up without editing this file), the owner of an HTTP contract (every
  owner for `common`), the owners and consumers an event schema lists, and the suites that
  read contracts. `auth` and `modules` files are baked into images, so they boot the stack.

The system test project (`tests/`) scans every project, so any project change runs its static
suites; its stack suites run as separate jobs.
"""

import json
import os
import re
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

SYSTEM_PROJECT = "tests"
SYSTEM_SUITES = ("integration", "deployment", "resilience")
STACK_SUITES = frozenset({"integration", "deployment"})
STATIC_SYSTEM_SUITES = frozenset({"contracts", "e2e"})
FRONTEND = "frontend"
FRONTEND_IMAGE_FILES = frozenset({"frontend/Dockerfile", "frontend/compose.yaml"})
FRONTEND_IMAGE_DIRS = ("frontend/nginx/",)
PROJECT_GLOBS = ("*/pyproject.toml", "packages/*/pyproject.toml", "infrastructure/*/pyproject.toml")
EVERYTHING_DIRS = frozenset({".github", "infrastructure"})
DOCUMENTATION_FILES = frozenset({".gitignore"})
SKIPPED_DIRS = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "dist",
        "node_modules",
        "playwright-report",
        "test-results",
    }
)
PYTHON_SOURCES = frozenset({".py"})
FRONTEND_SOURCES = frozenset({".cjs", ".js", ".mjs", ".ts", ".tsx"})

Segments = tuple[str, ...]

# `contracts/http/x/v1/openapi.yaml`; a placeholder (`<module>`, `*`) ends the path.
_SLASHED = re.compile(r"(?<![\w-])contracts((?:/[\w.-]+)+)")
# `"contracts" / "http" / "x"`; a bare `"contracts"` refers to every contract.
_JOINED = re.compile(r"""["']contracts["']((?:\s*/\s*["'][\w.-]+["'])*)""")
_QUOTED = re.compile(r"""["']([\w.-]+)["']""")


def contract_references(text: str) -> set[Segments]:
    """Contract paths a source file mentions, each cut at its first non-literal segment."""
    references: set[Segments] = set()
    for match in _SLASHED.finditer(text):
        segments = (segment.rstrip(".") for segment in match.group(1).split("/"))
        references.add(("contracts", *(segment for segment in segments if segment)))
    for match in _JOINED.finditer(text):
        references.add(("contracts", *_QUOTED.findall(match.group(1))))
    return references


@dataclass(frozen=True)
class Impact:
    python: frozenset[str] = frozenset()
    suites: frozenset[str] = frozenset()
    compose: bool = False
    frontend: bool = False
    everything: bool = False

    def __or__(self, other: "Impact") -> "Impact":
        return Impact(
            self.python | other.python,
            self.suites | other.suites,
            self.compose or other.compose,
            self.frontend or other.frontend,
            self.everything or other.everything,
        )

    def describe(self) -> str:
        if self.everything:
            return "everything"
        parts = []
        if self.python:
            parts.append("python: " + ", ".join(sorted(self.python)))
        if self.suites:
            parts.append("system: " + ", ".join(s for s in SYSTEM_SUITES if s in self.suites))
        if self.compose:
            parts.append("compose")
        if self.frontend:
            parts.append("frontend")
        return "; ".join(parts) or "nothing"


EVERYTHING = Impact(everything=True)
NOTHING = Impact()


@dataclass(frozen=True)
class Selection:
    python: tuple[str, ...]
    suites: tuple[str, ...]
    compose: bool
    frontend: bool
    everything: bool

    def outputs(self) -> dict[str, str]:
        """GitHub Actions step outputs: JSON lists for matrices, `true`/`false` flags."""
        return {
            "python": json.dumps(list(self.python), separators=(",", ":")),
            "system": json.dumps(list(self.suites), separators=(",", ":")),
            "compose": json.dumps(self.compose),
            "frontend": json.dumps(self.frontend),
        }


@dataclass(frozen=True)
class Repo:
    root: Path
    # Python project path -> project paths it depends on through `[tool.uv.sources]`.
    projects: Mapping[str, frozenset[str]]
    # Python project path or `frontend` -> contract paths its code mentions.
    readers: Mapping[str, frozenset[Segments]]

    @classmethod
    def load(cls, root: Path) -> "Repo":
        root = root.resolve()
        projects: dict[str, frozenset[str]] = {}
        for pattern in PROJECT_GLOBS:
            for pyproject in root.glob(pattern):
                projects[pyproject.parent.relative_to(root).as_posix()] = _path_sources(
                    root, pyproject
                )
        readers = {name: _scan(root / name, PYTHON_SOURCES) for name in projects}
        readers[FRONTEND] = _scan(root / FRONTEND, FRONTEND_SOURCES)
        return cls(root, dict(sorted(projects.items())), readers)

    @property
    def system(self) -> frozenset[str]:
        return frozenset({SYSTEM_PROJECT}) & self.projects.keys()

    def select(self, impacts: Iterable[Impact]) -> Selection:
        total = NOTHING
        for impact in impacts:
            total |= impact
        if total.everything:
            return self.select_all()
        return Selection(
            tuple(project for project in self.projects if project in total.python),
            tuple(suite for suite in SYSTEM_SUITES if suite in total.suites),
            total.compose,
            total.frontend,
            everything=False,
        )

    def select_all(self) -> Selection:
        return Selection(tuple(self.projects), SYSTEM_SUITES, True, True, everything=True)

    def impact(self, path: str) -> Impact:
        parts = PurePosixPath(path).parts
        documentation = path.endswith(".md") or path in DOCUMENTATION_FILES
        if len(parts) == 1:
            return NOTHING if documentation else EVERYTHING
        top = parts[0]
        if top == "docs":
            return NOTHING
        if top == "contracts":
            return self._contract_impact(path, parts)
        if top == FRONTEND:
            return self._frontend_impact(path)
        if top == SYSTEM_PROJECT and SYSTEM_PROJECT in self.projects:
            return self._system_impact(path, parts)
        project = self.project_of(path)
        if top in EVERYTHING_DIRS or project is None:
            return NOTHING if documentation else EVERYTHING
        inner = PurePosixPath(path).relative_to(project)
        if inner.parts[0] == "tests" or inner.suffix == ".md":
            return Impact(python=frozenset({project}) | self.system)
        affected = self.dependents(project)
        suites = frozenset(SYSTEM_SUITES) if SYSTEM_PROJECT in affected else STACK_SUITES
        return Impact(python=affected | self.system, suites=suites, compose=True)

    def project_of(self, path: str) -> str | None:
        return max((p for p in self.projects if path.startswith(p + "/")), key=len, default=None)

    def dependents(self, project: str) -> frozenset[str]:
        """`project` and every project depending on it, directly or through others."""
        found = {project}
        pending = [project]
        while pending:
            current = pending.pop()
            for other, sources in self.projects.items():
                if current in sources and other not in found:
                    found.add(other)
                    pending.append(other)
        return frozenset(found)

    def readers_of(self, path: str) -> frozenset[str]:
        segments = PurePosixPath(path).parts
        return frozenset(
            name
            for name, references in self.readers.items()
            if any(segments[: len(reference)] == reference for reference in references)
        )

    def _contract_impact(self, path: str, parts: Segments) -> Impact:
        kind = parts[1] if len(parts) > 2 else None
        readers = self.readers_of(path)
        python = (readers - {FRONTEND}) | self.system
        frontend = FRONTEND in readers
        if kind == "http":
            owner = parts[2] if len(parts) > 3 else ""
            owners = self._http_owners() if owner == "common" else frozenset({owner})
            return Impact(
                python | (owners & self.projects.keys()),
                frozenset({"integration"}),
                False,
                frontend,
            )
        if kind == "events":
            parties = self._event_parties(parts[2]) if len(parts) > 3 else frozenset()
            return Impact(python | parties, frozenset({"integration"}), False, frontend)
        if kind in ("auth", "modules"):
            return Impact(python, STACK_SUITES, True, frontend)
        return NOTHING if path.endswith(".md") else EVERYTHING

    def _frontend_impact(self, path: str) -> Impact:
        if path in FRONTEND_IMAGE_FILES or path.startswith(FRONTEND_IMAGE_DIRS):
            return Impact(self.system, STACK_SUITES, compose=True, frontend=True)
        return Impact(frontend=True)

    def _system_impact(self, path: str, parts: Segments) -> Impact:
        suite = parts[1] if len(parts) > 2 else None
        if suite in SYSTEM_SUITES:
            return Impact(self.system, frozenset({suite}))
        if suite in STATIC_SYSTEM_SUITES or path.endswith(".md"):
            return Impact(self.system)
        return Impact(self.system, frozenset(SYSTEM_SUITES))

    def _http_owners(self) -> frozenset[str]:
        return frozenset(p.name for p in (self.root / "contracts/http").glob("*") if p.is_dir())

    def _event_parties(self, event_type: str) -> frozenset[str]:
        """Owners and consumers listed by every version of an event schema."""
        parties: set[str] = set()
        for schema_path in (self.root / "contracts/events" / event_type).glob("*/schema.json"):
            try:
                schema = json.loads(schema_path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return frozenset(self.projects)
            for key in ("x-owner", "x-consumers"):
                value = schema.get(key, []) if isinstance(schema, dict) else []
                parties.update([value] if isinstance(value, str) else value)
        return frozenset(parties) & self.projects.keys()


def _path_sources(root: Path, pyproject: Path) -> frozenset[str]:
    document = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    sources = document.get("tool", {}).get("uv", {}).get("sources", {})
    paths: set[str] = set()
    for source in sources.values():
        for entry in source if isinstance(source, list) else [source]:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                target = Path(os.path.normpath(pyproject.parent / entry["path"]))
                paths.add(target.relative_to(root).as_posix())
    return frozenset(paths)


def _scan(directory: Path, suffixes: frozenset[str]) -> frozenset[Segments]:
    references: set[Segments] = set()
    for path in _files(directory):
        if path.suffix in suffixes:
            text = path.read_text(encoding="utf-8", errors="replace")
            if "contracts" in text:
                references |= contract_references(text)
    return frozenset(references)


def _files(directory: Path) -> Iterator[Path]:
    for current, directories, files in directory.walk():
        directories[:] = [name for name in directories if name not in SKIPPED_DIRS]
        yield from (current / name for name in files)
