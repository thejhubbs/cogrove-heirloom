import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A transport and embedded credentials change how the same project is reached.
def test_the_same_repository_can_have_several_addresses() -> None:
	assert version_control_remote_py_module.same_repository(
		"writer@host:owner/work.git", right="https://writer:token@HOST/owner/work"
	)
	assert not version_control_remote_py_module.same_repository(
		"writer@host:owner/work.git", right="https://host/other/work"
	)
	assert version_control_remote_py_module.repository_name("writer@host:owner/work.git") == "work"


# Listing remotes in a folder without a repository is a failed read.
def test_a_failed_remote_lookup_is_distinct_from_a_repository_with_no_remote(tmp_path: Path) -> None:
	with pytest.raises(RuntimeError, match="remote"):
		version_control_remote_py_module.has_remote(root=tmp_path)


def test_a_remote_is_one_named_origin(grove: Path) -> None:
	assert not version_control_remote_py_module.has_remote()
	_git("remote", "add", "upstream", str(grove), root=grove)
	assert not version_control_remote_py_module.has_remote()
	_git("remote", "add", "origin", str(grove), root=grove)
	assert version_control_remote_py_module.has_remote()


def test_reading_the_remote_brings_its_commit_and_tags_without_moving_the_open_branch(grove: Path) -> None:
	remote = _remote(grove)
	version_control_branch = version_control_branch_py_module.current_version_control_branch()
	other = grove.with_name(f"{grove.name}-other")
	_git("clone", "-q", str(remote), str(other), root=grove)
	pushed = _commit(other, message="made elsewhere")
	_git("tag", "v1", root=other)
	_git("push", "-q", "origin", version_control_branch, "v1", root=other)
	assert version_control_remote_py_module.remote_branch_commit(version_control_branch) == pushed
	assert version_control_py_module.commit_of("refs/tags/v1") == pushed
	# The `@Version Control Branch` the folder is on is where it was: the caller only asked to read.
	assert version_control_py_module.commit_of("HEAD") != pushed


# The version of a `@Grove` is counted from the tags on its history. A `@Release`
# made on one `@Machine` tags work another already has.
def test_following_a_branch_brings_each_tag_on_its_history(grove: Path) -> None:
	remote = _remote(grove)
	shared = version_control_branch_py_module.current_version_control_branch()
	released = version_control_py_module.current_commit()
	_git("switch", "-q", "-c", "mine", root=grove)
	version_control_remote_py_module.follow_branch(shared)
	assert version_control_py_module.tags() == {}
	_git("tag", "v0.1", shared, root=remote)
	version_control_remote_py_module.follow_branch(shared)
	assert version_control_py_module.tags() == {"v0.1": released}


def test_following_an_unreachable_remote_explains_why_in_one_line(grove: Path) -> None:
	_git("remote", "add", "origin", str(grove.with_name("nowhere.git")), root=grove)
	with pytest.raises(RuntimeError, match="does not appear to be a git repository") as refused:
		version_control_remote_py_module.follow_branch("book")
	assert "\n" not in str(refused.value)


def test_a_push_preserves_the_other_writers_work_and_uses_only_the_requested_names(grove: Path) -> None:
	_remote(grove)
	first = version_control_py_module.current_commit()
	_git("branch", "local-only", root=grove)
	_git("branch", "ready", root=grove)
	_git("tag", "one", root=grove)
	_git("tag", "-a", "local-only-tag", "-m", "keep here", root=grove)
	_git("config", "push.followTags", "true", root=grove)
	version_control_remote_py_module.push(branches={"ready": None}, tags=["one"])
	second = _commit(grove, message="next")
	version_control_remote_py_module.push(branches={"review": second}, tags=[])
	held = version_control_remote_py_module.remote_names()
	assert "local-only" not in held.branches
	assert held.branches["ready"] == first
	assert held.branches["review"] == second
	assert held.tags == {"one": first}
	with pytest.raises(RuntimeError):
		version_control_remote_py_module.push(branches={"review": first}, tags=[])
	with pytest.raises(ValueError):
		version_control_remote_py_module.push(branches={"review": "0" * 40}, tags=[])
	with pytest.raises(ValueError):
		version_control_remote_py_module.push(branches={"review:other": second}, tags=[])
	version_control_remote_py_module.push(branches={}, tags=[])
	assert version_control_remote_py_module.remote_names() == held
	version_control_remote_py_module.follow_branch("review", tag="one")
	assert version_control_branch_py_module.branch_commit("review") == second


def test_remote_setup_resumes_locally_and_clears_only_its_own_address(grove: Path) -> None:
	address = "https://example.invalid/account/book.git"
	assert version_control_remote_py_module.pending_remote() is None
	version_control_remote_py_module.remember_pending_remote(address)
	assert version_control_remote_py_module.pending_remote() == address
	assert not version_control_remote_py_module.has_remote()
	version_control_remote_py_module.add_remote("origin", address=address)
	version_control_remote_py_module.remember_pending_remote(None)
	assert version_control_remote_py_module.pending_remote() is None
	assert version_control_remote_py_module.remote_address("origin") == address
	assert version_control_remote_py_module.display_address("https://who:private@example.invalid/book.git") == "https://example.invalid/book"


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


def _remote(grove: Path) -> Path:
	# A bare `@Version Control Repository` `grove` calls `origin`, holding what `grove` holds now.
	remote = grove.with_name(f"{grove.name}-remote.git")
	_git("clone", "-q", "--bare", str(grove), str(remote), root=grove)
	_git("remote", "add", "origin", str(remote), root=grove)
	return remote
