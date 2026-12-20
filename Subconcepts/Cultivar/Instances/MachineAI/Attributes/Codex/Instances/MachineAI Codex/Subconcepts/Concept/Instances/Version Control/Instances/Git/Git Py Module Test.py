import subprocess
from pathlib import Path

import pytest

from concept_py_module import Concept
import git_py_module
import py_bootstrap
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_git_that_exits_non_zero_is_raised_only_by_the_form_that_raises(grove: Path) -> None:
	assert git_py_module.run("rev-parse", "nowhere").returncode != 0
	with pytest.raises(RuntimeError, match="git rev-parse failed"):
		git_py_module.read("rev-parse", "nowhere")


# A caller that ran git itself would have to change if another system took its place.
def test_only_version_control_runs_git_through_this_module() -> None:
	home = Concept.parse(value="Version Control").to_folder_path()
	importers = [
		path for rel in version_control_py_module.listed_paths(under="Subconcepts") if rel.endswith(".py")
		if "import git_py_module\n" in (path := py_bootstrap.GROVE_FOLDER_ROOT / rel).read_text(encoding="utf-8")
	]
	assert importers
	assert [path for path in importers if not path.is_relative_to(home)] == []


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	_git("init", "-q", root=tmp_path)
	(tmp_path / ".gitignore").write_text("ignored/\n", encoding="utf-8")
	_git("add", ".gitignore", root=tmp_path)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	return tmp_path
