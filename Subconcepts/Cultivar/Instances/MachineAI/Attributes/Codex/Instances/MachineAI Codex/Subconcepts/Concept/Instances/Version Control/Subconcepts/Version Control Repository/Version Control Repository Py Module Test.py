import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module
import version_control_repository_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_each_repository_keeps_its_own_settings(grove: Path) -> None:
	key = "example.setup"
	assert version_control_repository_py_module.local_setting(key) is None
	version_control_repository_py_module.set_local_setting(key, value="first")
	version_control_repository_py_module.set_local_setting(key, value="second")
	assert version_control_repository_py_module.local_setting(key) == "second"
	version_control_repository_py_module.set_local_setting(key, value=None)
	version_control_repository_py_module.set_local_setting(key, value=None)
	assert version_control_repository_py_module.local_setting(key) is None


def test_existing_repository_data_cannot_become_a_private_history(grove: Path) -> None:
	for name in ("objects", "refs", "config", "worktrees"):
		with pytest.raises(ValueError):
			version_control_repository_py_module.private_history(name)
	assert not (grove / ".git" / "objects" / "HEAD").exists()
	name = "private"
	folder = version_control_repository_py_module.private_history_folder(name)
	folder.mkdir()
	(folder / "mine").write_text("leave here", encoding="utf-8")
	with pytest.raises(RuntimeError):
		version_control_repository_py_module.private_history(name)
	assert list(folder.iterdir()) == [folder / "mine"]


def test_a_private_snapshot_holds_one_version_of_each_file(grove: Path) -> None:
	history = version_control_repository_py_module.private_history("notes")
	assert history.snapshot() == (None, {})
	rel = "ignored/notes with spaces"
	(grove / "ignored").mkdir()
	(grove / rel).write_bytes(b"\0first\n\xff")
	first = history.commit_paths([rel], message="first")
	(grove / rel).write_bytes(b"second")
	history._git("add", "--force", "--", rel)
	assert history.snapshot() == (first, {rel: b"\0first\n\xff"})
	second = history.commit_paths([rel], message="second")
	(grove / rel).unlink()
	assert history.snapshot() == (second, {rel: b"second"})
	assert history.snapshot(commit=first) == (first, {rel: b"\0first\n\xff"})
	with pytest.raises(ValueError):
		history.snapshot(commit="0" * 40)


def test_a_missing_private_commit_is_not_an_empty_history(grove: Path) -> None:
	history = version_control_repository_py_module.private_history("notes")
	assert history.snapshot() == (None, {})
	(grove / "note").write_text("first", encoding="utf-8")
	head = history.commit_paths(["note"], message="first")
	obj = history.location / "objects" / head[:2] / head[2:]
	obj.rename(grove / "missing")
	with pytest.raises(RuntimeError, match="separate history"):
		history.snapshot()


# `@The User` signs every commit and has a hook for every repository, which turns each commit down.
# A private note asks for neither.
def test_a_private_commit_needs_no_signature_and_no_hook(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	hook = grove / "hooks/pre-commit"
	hook.parent.mkdir()
	hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
	hook.chmod(0o755)
	settings = {"commit.gpgsign": "true", "gpg.program": "false", "core.hooksPath": str(hook.parent)}
	monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(settings)))
	for number, (key, value) in enumerate(settings.items()):
		monkeypatch.setenv(f"GIT_CONFIG_KEY_{number}", key)
		monkeypatch.setenv(f"GIT_CONFIG_VALUE_{number}", value)
	(grove / "note").write_text("first", encoding="utf-8")
	with pytest.raises(RuntimeError, match="git commit failed"):
		version_control_py_module.commit_paths(["note"], message="shared")
	history = version_control_repository_py_module.private_history("notes")
	head = history.commit_paths(["note"], message="private")
	assert history.snapshot() == (head, {"note": b"first"})


def test_an_indexed_copy_keeps_its_files_and_only_the_chosen_commit(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	(grove / "new").write_text("later")
	later = version_control_py_module.commit_paths(["new"], message="Add a file")
	folder = grove.parent / "checked"
	folder.mkdir()
	(folder / ".gitignore").write_text("mine")
	with pytest.raises(ValueError):
		version_control_repository_py_module.index_copy("HEAD", root=folder)
	version_control_repository_py_module.index_copy(first, root=folder)
	assert version_control_py_module.current_commit(root=folder) == first
	assert version_control_py_module.commit_of(later, root=folder) is None
	assert version_control_py_module.tracked_paths(root=folder) == [".gitignore"]
	assert (folder / ".gitignore").read_text() == "mine"
	assert not version_control_remote_py_module.has_remote(root=folder)
	with pytest.raises(RuntimeError):
		version_control_repository_py_module.index_copy(later, root=folder)
	assert version_control_py_module.current_commit() == later


def test_a_new_repository_can_take_a_source_without_importing_its_names(grove: Path) -> None:
	commit = version_control_py_module.current_commit()
	version_control_py_module.make_tag("source-tag", commit=commit)
	folder = grove.parent / "fresh"
	folder.mkdir()
	assert version_control_repository_py_module.start_repository("new", source=str(grove), root=folder) == commit
	assert version_control_branch_py_module.current_version_control_branch(root=folder) == "new"
	assert not version_control_remote_py_module.has_remote(root=folder)
	assert version_control_py_module.tags(root=folder) == {}
	version_control_branch_py_module.create_branch("extra", commit=commit, root=folder)
	assert version_control_branch_py_module.branch_commit("extra", root=folder) == commit
	assert version_control_py_module.commits(since=None, until=commit, root=folder) == [{"commit": commit, "title": "root"}]
	with pytest.raises(RuntimeError):
		version_control_repository_py_module.start_repository("again", source=str(grove), root=folder)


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
