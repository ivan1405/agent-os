"""Static detection of Python imports that cross module boundaries."""

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = frozenset(
    {".venv", "node_modules", "__pycache__", ".mypy_cache", ".ruff_cache", "dist", "build"}
)


@dataclass(frozen=True)
class Violation:
    file: Path
    line: int
    imported: str
    owner: str

    def describe(self, root: Path) -> str:
        return f"{self.file.relative_to(root)}:{self.line} imports {self.imported} (owned by {self.owner})"


def python_files(directory: Path) -> Iterator[Path]:
    for path in sorted(directory.rglob("*.py")):
        if not SKIP_DIRS.intersection(path.relative_to(directory).parts):
            yield path


def top_level_imports(path: Path) -> Iterator[tuple[int, str]]:
    tree = ast.parse(path.read_bytes(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.lineno, node.module.split(".")[0]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute | ast.Name)
            and (node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id)
            in {"import_module", "__import__"}
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            yield node.lineno, node.args[0].value.split(".")[0]


def package_name(module_id: str) -> str:
    return "agentos_" + module_id.replace("-", "_")


def scan_scopes(root: Path, present: Iterable[str]) -> list[tuple[str | None, Path]]:
    """Directories scanned, each with the module allowed to import its own package there."""
    scopes: list[tuple[str | None, Path]] = [(module_id, root / module_id) for module_id in present]
    for shared in ("packages", "infrastructure"):
        scopes += [(None, path) for path in sorted((root / shared).glob("*")) if path.is_dir()]
    scopes.append((None, root / "tests"))
    return [(owner, directory) for owner, directory in scopes if directory.is_dir()]


def cross_module_violations(
    root: Path, module_ids: Iterable[str], present: Iterable[str]
) -> list[Violation]:
    """Imports of one module's package from another module, packages/ or tests/.

    `module_ids` is every module id whose package name is reserved; `present` are the module
    directories to scan.
    """
    owners = {package_name(module_id): module_id for module_id in module_ids}
    violations: list[Violation] = []
    for scope_owner, directory in scan_scopes(root, present):
        for file in python_files(directory):
            for line, name in top_level_imports(file):
                owner = owners.get(name)
                if owner is not None and owner != scope_owner:
                    violations.append(Violation(file, line, name, owner))
    return violations
