"""No Python imports across module boundaries (brief section 3.5)."""

from agentos_tests.imports import cross_module_violations, python_files, scan_scopes
from agentos_tests.repo import KNOWN_MODULES, REPO_ROOT, module_ids


def test_no_python_import_crosses_a_module_boundary() -> None:
    present = module_ids()
    violations = cross_module_violations(REPO_ROOT, {*KNOWN_MODULES, *present}, present)
    assert [violation.describe(REPO_ROOT) for violation in violations] == []


def test_scan_covers_every_module_shared_package_and_this_project() -> None:
    present = module_ids()
    scopes = {
        directory.relative_to(REPO_ROOT).as_posix(): owner
        for owner, directory in scan_scopes(REPO_ROOT, present)
    }
    assert {module_id: scopes.get(module_id) for module_id in present} == {m: m for m in present}
    assert {
        "packages/auth",
        "packages/messaging",
        "packages/service-kit",
        "infrastructure/bootstrap",
        "tests",
    } <= set(scopes)
    assert all(
        any(True for _ in python_files(REPO_ROOT / path))
        for path in ("packages/messaging", "tests")
    )
