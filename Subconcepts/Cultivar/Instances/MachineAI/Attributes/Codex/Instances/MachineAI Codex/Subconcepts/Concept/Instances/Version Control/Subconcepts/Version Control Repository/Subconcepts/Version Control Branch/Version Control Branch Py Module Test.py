import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_branch_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_the_version_control_branch_that_is_open_is_read_from_git(grove: Path) -> None:
	_git("switch", "-q", "-c", "book", root=grove)
	assert version_control_branch_py_module.current_version_control_branch() == "book"
	_git("switch", "-q", "--detach", root=grove)
	assert version_control_branch_py_module.current_version_control_branch() is None


def test_a_branch_name_cannot_ask_for_an_earlier_commit(grove: Path) -> None:
	current = _commit(grove, message="another")
	version_control_branch_py_module.create_branch("ready", commit=current)
	with pytest.raises(ValueError):
		version_control_branch_py_module.branch_commit("ready^")
	assert version_control_branch_py_module.branch_commit("ready") == current


def test_a_local_move_cannot_discard_work_or_pass_another_writers_update(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	_git("branch", "ready", root=grove)
	next_commit = _commit(grove, message="one")
	last = _commit(grove, message="two")
	version_control_branch_py_module.advance_branch("ready", expected=first, commit=next_commit)
	with pytest.raises(RuntimeError):
		version_control_branch_py_module.advance_branch("ready", expected=first, commit=last)
	with pytest.raises(RuntimeError):
		version_control_branch_py_module.advance_branch("ready", expected=next_commit, commit=first)
	with pytest.raises(RuntimeError):
		version_control_branch_py_module.integrate_branch(
			"ready", expected=next_commit, commit=first, title="too early", summary="missing one"
		)
	assert version_control_branch_py_module.branch_commit("ready") == next_commit
	assert version_control_py_module.current_commit() == last


# A `@Grove` knows work has landed because the line it landed on includes that version.
# Whether the commits inside the work can still be read one by one is up to the system.
def test_a_titled_merge_includes_the_version_it_brought_in(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	_git("branch", "ready", root=grove)
	_commit(grove, message="one")
	work = _commit(grove, message="two")
	merged = version_control_branch_py_module.integrate_branch(
		"ready", expected=first, commit=work, title="both", summary="two pieces of work"
	)
	assert version_control_py_module.is_ancestor(ancestor=work, descendant=merged)
	assert version_control_py_module.commits(since=merged, until=work) == []
	assert version_control_py_module.commits(since=first, until=merged, integrations_only=True) == [
		{"commit": merged, "title": "both"},
	]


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


def _commit(root: Path, *, message: str) -> str:
	_git("commit", "-q", "--allow-empty", "-m", message, root=root)
	return _git("rev-parse", "HEAD", root=root).strip()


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
