import json
import os
from pathlib import Path

import pytest

from agentos_ci.affected import Repo, Selection, contract_references

REAL_REPO = Path(__file__).resolve().parents[3]
ALL_PROJECTS = (
    "finops",
    "identity",
    "infrastructure/bootstrap",
    "ingestion",
    "packages/auth",
    "packages/messaging",
    "packages/service-kit",
    "registry",
    "tests",
)
EVERYTHING = Selection(
    ALL_PROJECTS, ("integration", "deployment", "resilience"), True, True, everything=True
)
NOTHING = Selection((), (), False, False, everything=False)
SERVICE_PACKAGES = ("packages/auth", "packages/messaging", "packages/service-kit")


def write(root: Path, path: str, text: str = "") -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def project(root: Path, path: str, *dependencies: str) -> None:
    sources = "".join(
        f'agentos-{Path(d).name} = {{ path = "{os.path.relpath(root / d, root / path)}" }}\n'
        for d in dependencies
    )
    write(root, f"{path}/pyproject.toml", f'[project]\nname = "x"\n\n[tool.uv.sources]\n{sources}')


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    project(tmp_path, "packages/service-kit")
    project(tmp_path, "packages/auth", "packages/service-kit")
    project(tmp_path, "packages/messaging")
    project(tmp_path, "identity", "packages/auth", "packages/service-kit")
    for service in ("registry", "ingestion", "finops"):
        project(tmp_path, service, *SERVICE_PACKAGES)
    project(tmp_path, "tests", "packages/messaging")
    project(tmp_path, "infrastructure/bootstrap", "packages/messaging")
    write(
        tmp_path,
        "finops/tests/conftest.py",
        'OPENAPI = ROOT.parent / "contracts" / "http" / "ingestion" / "v1" / "openapi.yaml"\n',
    )
    write(
        tmp_path,
        "ingestion/tests/unit/test_contract.py",
        'CONTRACT = REPO / "contracts/http/ingestion/v1/openapi.yaml"\n',
    )
    write(
        tmp_path,
        "identity/tests/conftest.py",
        'ACCOUNTS = REPO / "contracts/auth/dev-accounts.json"\n',
    )
    write(
        tmp_path,
        "registry/tests/events.py",
        'EVENTS = Path(__file__).resolve().parents[2] / "contracts" / "events"\n'
        'DESCRIPTION = "Reviews synthetic contracts."\n',
    )
    write(
        tmp_path,
        "tests/src/agentos_tests/repo.py",
        'schema = REPO_ROOT / "contracts/modules/module.schema.json"\n'
        'contract = root / "contracts/http" / module_id / "v1/openapi.yaml"\n',
    )
    write(
        tmp_path, "frontend/scripts/generate-api.mjs", 'new URL("../../contracts/http/", base);\n'
    )
    write(
        tmp_path,
        "frontend/src/mocks/contracts.test.ts",
        'import catalog from "../../../contracts/modules/catalog.json";\n',
    )
    write(tmp_path, "frontend/node_modules/pkg/index.js", 'read("../contracts/auth/x.json");\n')
    write(tmp_path, "contracts/http/ingestion/v1/openapi.yaml")
    write(tmp_path, "contracts/http/finops/v1/openapi.yaml")
    write(tmp_path, "contracts/http/common/v1/components.yaml")
    write(
        tmp_path,
        "contracts/events/usage.recorded/v1/schema.json",
        json.dumps({"x-owner": ["ingestion"], "x-consumers": ["finops", "frontend"]}),
    )
    return Repo.load(tmp_path)


def select(repo: Repo, *paths: str) -> Selection:
    return repo.select(repo.impact(path) for path in paths)


def test_service_source_change_runs_the_service_and_boots_the_stack(repo: Repo) -> None:
    selection = select(repo, "finops/src/agentos_finops/main.py", "finops/migrations/0002.py")

    assert selection == Selection(
        ("finops", "tests"), ("integration", "deployment"), True, False, everything=False
    )


def test_service_tests_and_readme_run_only_that_service_and_the_static_system_checks(
    repo: Repo,
) -> None:
    selection = select(repo, "finops/tests/unit/test_budget.py", "finops/README.md")

    assert selection == Selection(("finops", "tests"), (), False, False, everything=False)


def test_package_change_runs_every_project_that_depends_on_it(repo: Repo) -> None:
    selection = select(repo, "packages/service-kit/src/agentos_service_kit/errors.py")

    assert selection == Selection(
        (
            "finops",
            "identity",
            "ingestion",
            "packages/auth",
            "packages/service-kit",
            "registry",
            "tests",
        ),
        ("integration", "deployment"),
        True,
        False,
        everything=False,
    )


def test_package_used_by_the_system_tests_also_runs_resilience(repo: Repo) -> None:
    selection = select(repo, "packages/messaging/uv.lock")

    assert selection == Selection(
        (
            "finops",
            "infrastructure/bootstrap",
            "ingestion",
            "packages/messaging",
            "registry",
            "tests",
        ),
        ("integration", "deployment", "resilience"),
        True,
        False,
        everything=False,
    )


def test_package_tests_do_not_run_dependents(repo: Repo) -> None:
    selection = select(repo, "packages/auth/tests/test_auth.py")

    assert selection == Selection(("packages/auth", "tests"), (), False, False, everything=False)


def test_http_contract_runs_its_owner_its_readers_journeys_and_frontend(repo: Repo) -> None:
    ingestion = select(repo, "contracts/http/ingestion/v1/openapi.yaml")
    finops = select(repo, "contracts/http/finops/v1/openapi.yaml")

    assert ingestion == Selection(
        ("finops", "ingestion", "tests"), ("integration",), False, True, everything=False
    )
    assert finops == Selection(("finops", "tests"), ("integration",), False, True, everything=False)


def test_common_http_components_run_every_contract_owner(repo: Repo) -> None:
    selection = select(repo, "contracts/http/common/v1/components.yaml")

    assert selection == Selection(
        ("finops", "ingestion", "tests"), ("integration",), False, True, everything=False
    )


def test_event_contract_runs_owners_consumers_and_readers(repo: Repo) -> None:
    selection = select(repo, "contracts/events/usage.recorded/v1/examples/claude-code.json")

    assert selection == Selection(
        ("finops", "ingestion", "registry", "tests"),
        ("integration",),
        False,
        False,
        everything=False,
    )


def test_files_baked_into_images_boot_the_stack(repo: Repo) -> None:
    catalog = select(repo, "contracts/modules/catalog.json")
    accounts = select(repo, "contracts/auth/dev-accounts.json")

    assert catalog == Selection(
        ("tests",), ("integration", "deployment"), True, True, everything=False
    )
    assert accounts == Selection(
        ("identity", "tests"), ("integration", "deployment"), True, False, everything=False
    )


def test_bare_contracts_directory_reference_reads_every_contract(
    tmp_path: Path, repo: Repo
) -> None:
    write(tmp_path, "registry/tests/conftest.py", 'CONTRACTS = ROOT / "contracts"\n')

    selection = select(Repo.load(tmp_path), "contracts/http/finops/v1/openapi.yaml")

    assert selection.python == ("finops", "registry", "tests")


def test_system_suite_change_runs_only_that_suite(repo: Repo) -> None:
    assert select(repo, "tests/integration/test_w1.py") == Selection(
        ("tests",), ("integration",), False, False, everything=False
    )
    assert select(repo, "tests/contracts/test_compose.py", "tests/README.md") == Selection(
        ("tests",), (), False, False, everything=False
    )


def test_shared_system_test_code_runs_every_suite(repo: Repo) -> None:
    selection = select(repo, "tests/src/agentos_tests/compose.py")

    assert selection == Selection(
        ("tests",), ("integration", "deployment", "resilience"), False, False, everything=False
    )


def test_frontend_source_runs_only_the_frontend(repo: Repo) -> None:
    selection = select(repo, "frontend/src/App.tsx", "frontend/package-lock.json")

    assert selection == Selection((), (), False, True, everything=False)


def test_frontend_image_files_boot_the_stack(repo: Repo) -> None:
    selection = select(repo, "frontend/nginx/default.conf")

    assert selection == Selection(
        ("tests",), ("integration", "deployment"), True, True, everything=False
    )


@pytest.mark.parametrize(
    "path", ["docs/brief.md", "README.md", "AGENTS.md", ".gitignore", ".github/pull_request.md"]
)
def test_documentation_runs_nothing(repo: Repo, path: str) -> None:
    assert select(repo, path) == NOTHING


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        "compose.yaml",
        "Makefile",
        ".env.example",
        "infrastructure/compose.yaml",
        "infrastructure/bootstrap/src/agentos_bootstrap/provision.py",
        "removed-module/src/main.py",
        "contracts/schemas/new.json",
    ],
)
def test_root_infrastructure_and_unknown_paths_run_everything(repo: Repo, path: str) -> None:
    assert select(repo, "finops/README.md", path) == EVERYTHING


def test_no_changes_select_nothing(repo: Repo) -> None:
    assert select(repo) == NOTHING


def test_outputs_are_matrix_json_and_flags(repo: Repo) -> None:
    outputs = select(repo, "finops/src/agentos_finops/main.py").outputs()

    assert outputs == {
        "python": '["finops","tests"]',
        "system": '["integration","deployment"]',
        "compose": "true",
        "frontend": "false",
    }


def test_contract_references_cut_paths_at_placeholders_and_ignore_prose() -> None:
    text = """
    CONTRACT = ROOT / "contracts/http/finops/v1/openapi.yaml"
    Docstring: see `contracts/http/common`. Every contracts/events/*/v*/schema.json file.
    payload checked against contracts/http/<module>/v1/openapi.yaml and contracts/modules/catalog.json.
    EVENTS = parents[3] / "contracts" / "events" / name
    "description": "Reviews synthetic contracts."
    """

    assert contract_references(text) == {
        ("contracts", "http", "finops", "v1", "openapi.yaml"),
        ("contracts", "http", "common"),
        ("contracts", "events"),
        ("contracts", "http"),
        ("contracts", "modules", "catalog.json"),
    }


def test_real_repository_service_change() -> None:
    repo = Repo.load(REAL_REPO)

    assert select(repo, "finops/src/agentos_finops/main.py") == Selection(
        ("finops", "tests"), ("integration", "deployment"), True, False, everything=False
    )
    assert select(repo, "ingestion/tests/unit/test_parsers.py", "docs/brief.md") == Selection(
        ("ingestion", "tests"), (), False, False, everything=False
    )
