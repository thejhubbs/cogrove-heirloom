import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_py_module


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


def _diverge(root: Path) -> None:
	# A `@Version Control Branch` named `theirs` that rewrites the one file the current one rewrites.
	shared = _write(root, rel="shared.txt")
	_git("add", "shared.txt", root=root)
	_git("commit", "-q", "-m", "base", root=root)
	_git("branch", "theirs", root=root)
	shared.write_text("ours", encoding="utf-8")
	_git("commit", "-q", "-am", "ours", root=root)
	_git("switch", "-q", "theirs", root=root)
	shared.write_text("theirs", encoding="utf-8")
	_git("commit", "-q", "-am", "theirs", root=root)
	_git("switch", "-q", "-", root=root)


def _merge_theirs(root: Path) -> None:
	# The conflict leaves the merge open, and git exits 1 to say so.
	result = subprocess.run(
		["git", "-C", str(root), "merge", "theirs"], capture_output=True, text=True
	)
	assert result.returncode == 1, result.stderr


def test_git_that_exits_non_zero_is_raised_only_by_the_form_that_raises(grove: Path) -> None:
	assert version_control_py_module.run_git_raw("rev-parse", "nowhere").returncode != 0
	with pytest.raises(RuntimeError, match="git rev-parse failed"):
		version_control_py_module.run_git("rev-parse", "nowhere")


def test_a_listed_name_is_kept_whole_whatever_it_holds(grove: Path) -> None:
	_write(grove, rel="a name.txt")
	_write(grove, rel="line\nbreak.txt")
	listed = version_control_py_module.run_git_list("ls-files", "--others", "--exclude-standard", "-z")
	assert sorted(listed) == ["a name.txt", "line\nbreak.txt"]


def test_a_merge_open_in_a_worktree_is_seen_from_that_folder_alone(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_diverge(grove)
	worktree = grove / "worktree"
	_git("worktree", "add", "-q", str(worktree), "-b", "work", root=grove)
	_merge_theirs(worktree)
	# In a `@Version Control Worktree` `.git` is a file, and its MERGE_HEAD sits elsewhere.
	assert (worktree / ".git").is_file()
	assert not version_control_py_module.merge_in_progress()
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", worktree)
	assert version_control_py_module.merge_in_progress()


def test_the_version_control_branch_that_is_open_is_read_from_git(grove: Path) -> None:
	_git("switch", "-q", "-c", "book", root=grove)
	assert version_control_py_module.current_version_control_branch() == "book"
	_git("switch", "-q", "--detach", root=grove)
	assert version_control_py_module.current_version_control_branch() is None


def test_uncommitted_paths_lists_what_git_status_lists(grove: Path) -> None:
	tracked = _write(grove, rel="tracked.txt")
	_git("add", "tracked.txt", root=grove)
	_commit(grove, message="tracked")
	tracked.write_text("edited", encoding="utf-8")
	_write(grove, rel="added.txt")
	_git("add", "added.txt", root=grove)
	_write(grove, rel="new.txt")
	_write(grove, rel="ignored/note.txt")
	assert version_control_py_module.paths_held_by_add() == ["added.txt"]
	# The ignored file is not listed, as `git status` does not list it.
	assert version_control_py_module.uncommitted_paths() == ["added.txt", "new.txt", "tracked.txt"]


def test_a_commit_holds_itself_and_each_commit_behind_it(grove: Path) -> None:
	first = _git("rev-parse", "HEAD", root=grove).strip()
	second = _git("commit-tree", "HEAD^{tree}", "-p", first, "-m", "second", root=grove).strip()
	side = _git("commit-tree", "HEAD^{tree}", "-p", first, "-m", "side", root=grove).strip()
	assert version_control_py_module.is_ancestor(ancestor=first, descendant=second)
	assert version_control_py_module.is_ancestor(ancestor=second, descendant=second)
	assert not version_control_py_module.is_ancestor(ancestor=second, descendant=first)
	assert not version_control_py_module.is_ancestor(ancestor=side, descendant=second)
	with pytest.raises(RuntimeError):
		version_control_py_module.is_ancestor(ancestor="0" * 39 + "1", descendant=second)


# Listing remotes in a folder without a repository is a failed read.
def test_a_failed_remote_lookup_is_distinct_from_a_repository_with_no_remote(tmp_path: Path) -> None:
	with pytest.raises(RuntimeError, match="remote"):
		version_control_py_module.has_remote(root=tmp_path)


def test_a_remote_is_one_named_origin(grove: Path) -> None:
	assert not version_control_py_module.has_remote()
	_git("remote", "add", "upstream", str(grove), root=grove)
	assert not version_control_py_module.has_remote()
	_git("remote", "add", "origin", str(grove), root=grove)
	assert version_control_py_module.has_remote()


def _remote(grove: Path) -> Path:
	# A bare `@Version Control Repository` `grove` calls `origin`, holding what `grove` holds now.
	remote = grove.with_name(f"{grove.name}-remote.git")
	_git("clone", "-q", "--bare", str(grove), str(remote), root=grove)
	_git("remote", "add", "origin", str(remote), root=grove)
	return remote


def test_a_fetch_brings_a_version_control_branch_and_each_tag_that_points_into_it(grove: Path) -> None:
	remote = _remote(grove)
	version_control_branch = version_control_py_module.current_version_control_branch()
	other = grove.with_name(f"{grove.name}-other")
	_git("clone", "-q", str(remote), str(other), root=grove)
	pushed = _commit(other, message="made elsewhere")
	_git("tag", "v1", root=other)
	_git("push", "-q", "origin", version_control_branch, "v1", root=other)
	tracking = f"refs/remotes/origin/{version_control_branch}"
	assert version_control_py_module.fetch(f"refs/heads/{version_control_branch}:{tracking}") is None
	assert version_control_py_module.commit_of(tracking) == pushed
	assert version_control_py_module.commit_of("refs/tags/v1") == pushed
	# The `@Version Control Branch` the folder is on is where it was: a `@Version Control - Fetch` moves only what it names.
	assert version_control_py_module.commit_of("HEAD") != pushed


def test_a_fetch_that_fails_says_why_in_one_line_and_raises_nothing(grove: Path) -> None:
	_git("remote", "add", "origin", str(grove.with_name("nowhere.git")), root=grove)
	said = version_control_py_module.fetch("book:book")
	assert "does not appear to be a git repository" in said
	assert "\n" not in said


def test_a_name_git_does_not_hold_resolves_to_no_commit(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	assert version_control_py_module.commit_of("HEAD") == head
	assert version_control_py_module.commit_of("refs/heads/nowhere") is None
	# A tag with a message of its own holds an object, which is followed.
	_git("tag", "-a", "v0", "-m", "the first", root=grove)
	assert _git("rev-parse", "refs/tags/v0", root=grove).strip() != head
	assert version_control_py_module.commit_of("refs/tags/v0") == head


def test_each_worktree_is_named_with_its_version_control_branch_and_whether_it_is_bare_or_gone(grove: Path) -> None:
	_git("branch", "-m", "book", root=grove)
	_git("worktree", "add", "-q", "-b", "alpha", ".worktrees/alpha", root=grove)
	_git("worktree", "add", "-q", "--detach", ".worktrees/loose", root=grove)
	_git("worktree", "add", "-q", "-b", "lost", ".worktrees/lost", root=grove)
	(grove / ".worktrees/lost").rename(grove.with_name(f"{grove.name}-lost"))

	registered = version_control_py_module.registered_worktrees(root=grove / ".worktrees/alpha")

	def worktree(version_control_branch: str | None, *, gone: bool = False) -> version_control_py_module.Worktree:
		return version_control_py_module.Worktree(version_control_branch=version_control_branch, bare=False, gone=gone)

	assert registered == {
		grove.resolve(): worktree("book"),
		(grove / ".worktrees/alpha").resolve(): worktree("alpha"),
		(grove / ".worktrees/loose").resolve(): worktree(None),
		(grove / ".worktrees/lost").resolve(): worktree("lost", gone=True),
	}


def test_a_worktree_of_a_bare_repository_is_named_beside_the_bare_one(grove: Path) -> None:
	bare = _remote(grove)
	_git("worktree", "add", "-q", "--detach", str(grove / "beside"), root=bare)
	registered = version_control_py_module.registered_worktrees(root=grove / "beside")
	assert registered[bare.resolve()].bare
	assert not registered[(grove / "beside").resolve()].bare
