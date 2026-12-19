import io
from pathlib import Path

import pytest

from agentos_ci.cli import main


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for path in ("registry", "tests"):
        (tmp_path / path).mkdir()
        (tmp_path / path / "pyproject.toml").write_text('[project]\nname = "x"\n')
    return tmp_path


def test_affected_writes_step_outputs_and_summary(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr("sys.stdin", io.StringIO("registry/tests/test_api.py\n\ndocs/brief.md\n"))

    assert main(["affected", "--root", str(repo)]) == 0

    assert output.read_text() == (
        'python=["registry","tests"]\nsystem=[]\ncompose=false\nfrontend=false\n'
    )
    text = summary.read_text()
    assert "| python | `registry`, `tests` |" in text
    assert "| `docs/brief.md` | nothing |" in text
    assert "| `registry/tests/test_api.py` | python: registry, tests |" in text


def test_affected_all_selects_every_job(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    assert main(["affected", "--all", "--root", str(repo)]) == 0

    assert output.read_text() == (
        'python=["registry","tests"]\nsystem=["integration","deployment","resilience"]\n'
        "compose=true\nfrontend=true\n"
    )
