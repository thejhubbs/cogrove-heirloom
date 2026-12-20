import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_branch_py_module
import version_control_py_module
import version_control_worktree_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A `@Version Control Worktree` points at its primary folder, so moving that
# folder leaves it pointing at nothing.
def test_a_repository_that_cannot_be_read_is_distinct_from_a_folder_with_none(tmp_path: Path) -> None:
	assert version_control_worktree_py_module.worktree_root(root=tmp_path) is None
	primary = tmp_path / "primary"
	primary.mkdir()
	_git("init", "-q", root=primary)
	apart = tmp_path / "apart"
	version_control_worktree_py_module.open_worktree(apart, name="apart", commit=_commit(primary, message="start"), root=primary)
	assert version_control_worktree_py_module.worktree_root(root=apart) == apart.resolve()
	primary.rename(tmp_path / "moved")
	with pytest.raises(RuntimeError, match="Could not read the repository"):
		version_control_worktree_py_module.worktree_root(root=apart)


def test_each_worktree_is_named_with_its_version_control_branch_and_whether_it_is_bare_or_gone(grove: Path) -> None:
	_git("branch", "-m", "book", root=grove)
	_git("worktree", "add", "-q", "-b", "alpha", ".worktrees/alpha", root=grove)
	_git("worktree", "add", "-q", "--detach", ".worktrees/loose", root=grove)
	_git("worktree", "add", "-q", "-b", "lost", ".worktrees/lost", root=grove)
	(grove / ".worktrees/lost").rename(grove.with_name(f"{grove.name}-lost"))

	registered = version_control_worktree_py_module.registered_worktrees(root=grove / ".worktrees/alpha")

	def worktree(version_control_branch: str | None, *, gone: bool = False) -> version_control_worktree_py_module.Worktree:
		return version_control_worktree_py_module.Worktree(version_control_branch=version_control_branch, bare=False, gone=gone)

	assert registered == {
		grove.resolve(): worktree("book"),
		(grove / ".worktrees/alpha").resolve(): worktree("alpha"),
		(grove / ".worktrees/loose").resolve(): worktree(None),
		(grove / ".worktrees/lost").resolve(): worktree("lost", gone=True),
	}


def test_a_worktree_of_a_bare_repository_is_named_beside_the_bare_one(grove: Path) -> None:
	bare = _remote(grove)
	_git("worktree", "add", "-q", "--detach", str(grove / "beside"), root=bare)
	registered = version_control_worktree_py_module.registered_worktrees(root=grove / "beside")
	assert registered[bare.resolve()].bare
	assert not registered[(grove / "beside").resolve()].bare


def test_two_open_folders_keep_their_edits_and_names_separate(grove: Path) -> None:
	before = version_control_py_module.current_commit()
	side = grove.parent / "work\napart"
	version_control_worktree_py_module.open_worktree(side, name="side", commit=before)
	assert version_control_worktree_py_module.is_linked_worktree(root=side)
	assert version_control_worktree_py_module.primary_worktree(root=side) == grove.resolve()
	assert version_control_worktree_py_module.worktree_state_folder(root=side) != version_control_worktree_py_module.worktree_state_folder()
	_write(side, rel="local")
	assert not version_control_py_module.uncommitted_paths()
	assert version_control_py_module.uncommitted_paths(root=side) == ["local"]
	with pytest.raises(RuntimeError):
		version_control_worktree_py_module.remove_worktree(side, name="side")
	with pytest.raises(RuntimeError):
		version_control_worktree_py_module.remove_worktree(side, name="another", discard=True)
	with pytest.raises(RuntimeError):
		version_control_branch_py_module.delete_branch("side", expected=before)
	assert (side / "local").read_text(encoding="utf-8") == "x"
	held = version_control_py_module.commit_paths(["local"], message="separate", root=side)
	version_control_worktree_py_module.remove_worktree(side, name="side")
	with pytest.raises(RuntimeError):
		version_control_branch_py_module.delete_branch("side", expected=before)
	assert version_control_branch_py_module.branch_commit("side") == held
	assert version_control_py_module.current_commit() == before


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


def _write(root: Path, *, rel: str) -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text("x", encoding="utf-8")
	return path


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


def _remote(grove: Path) -> Path:
	# A bare `@Version Control Repository` `grove` calls `origin`, holding what `grove` holds now.
	remote = grove.with_name(f"{grove.name}-remote.git")
	_git("clone", "-q", "--bare", str(grove), str(remote), root=grove)
	_git("remote", "add", "origin", str(remote), root=grove)
	return remote
