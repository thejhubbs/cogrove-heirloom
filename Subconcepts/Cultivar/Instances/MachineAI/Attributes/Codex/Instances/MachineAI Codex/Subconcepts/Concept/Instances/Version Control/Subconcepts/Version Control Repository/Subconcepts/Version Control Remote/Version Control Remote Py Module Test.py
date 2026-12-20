import base64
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
	version_control_remote_py_module.push(branches={"ready": None}, tags={"one": None})
	second = _commit(grove, message="next")
	version_control_remote_py_module.push(branches={"review": second}, tags={})
	held = version_control_remote_py_module.remote_names()
	assert "local-only" not in held.branches
	assert held.branches["ready"] == first
	assert held.branches["review"] == second
	assert held.tags == {"one": first}
	with pytest.raises(RuntimeError):
		version_control_remote_py_module.push(branches={"review": first}, tags={})
	with pytest.raises(ValueError):
		version_control_remote_py_module.push(branches={"review": "0" * 40}, tags={})
	with pytest.raises(ValueError):
		version_control_remote_py_module.push(branches={"review:other": second}, tags={})
	version_control_remote_py_module.push(branches={}, tags={})
	assert version_control_remote_py_module.remote_names() == held
	version_control_remote_py_module.follow_branch("review", tag="one")
	assert version_control_branch_py_module.branch_commit("review") == second


def test_one_address_is_used_for_each_transfer_in_the_folder_that_asked(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	bare = _remote(grove)
	other = grove.with_name("other")
	_git("clone", "-q", str(bare), str(other), root=grove)
	# Only this second folder knows where the address leads.
	address = "https://example.invalid/owner/book.git"
	_git("config", f"url.{bare}.insteadOf", address, root=other)
	access = version_control_remote_py_module.Access(address=address, username="writer", password="secret")
	basic = base64.b64encode(b"writer:secret").decode()
	assert "secret" not in repr(access)
	asked = []
	run = subprocess.run

	def observe(args: list[str], **options: object) -> subprocess.CompletedProcess:
		if args[3] in ("ls-remote", "push", "fetch"):
			assert args[2] == str(other)
			assert address in args
			if args[3] == "push":
				assert args[4:7] == ["--no-follow-tags", "--", address]
				assert args[7:] == [f"{approved}:refs/heads/book", f"{approved}:refs/tags/v1"]
			assert not any("secret" in arg or basic in arg for arg in args)
			env = options["env"]
			assert env["GIT_TERMINAL_PROMPT"] == "0"
			assert env["GIT_CONFIG_KEY_0"] == f"http.{address}.extraheader"
			assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: Basic {basic}"
			assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("credential.helper", "")
			asked.append(args[3])
		return run(args, **options)

	monkeypatch.setattr(subprocess, "run", observe)
	approved = _commit(other, message="approved")
	version_control_remote_py_module.push(branches={"book": approved}, tags={"v1": approved}, access=access, root=other)
	held = version_control_remote_py_module.remote_names(access=access, root=other)
	assert held.branches["book"] == held.tags["v1"] == approved
	assert version_control_py_module.tags(root=other) == {}
	version_control_remote_py_module.follow_branch("book", tag="v1", access=access, root=other)
	assert version_control_branch_py_module.branch_commit("book", root=other) == approved
	assert version_control_py_module.tags(root=other) == {"v1": approved}
	assert version_control_py_module.tags(root=grove) == {}
	assert asked == ["push", "ls-remote", "fetch"]


def test_a_remote_tag_cannot_be_moved_onto_a_later_commit(grove: Path) -> None:
	_remote(grove)
	first = version_control_py_module.current_commit()
	version_control_remote_py_module.push(branches={}, tags={"v1": first})
	later = _commit(grove, message="later")
	with pytest.raises(RuntimeError):
		version_control_remote_py_module.push(branches={}, tags={"v1": later})
	assert version_control_remote_py_module.remote_names().tags == {"v1": first}
	assert not version_control_py_module.tags()


def test_a_refusal_can_repeat_the_header_the_password_and_an_address_without_showing_any_sign_in(grove: Path) -> None:
	bare = _remote(grove)
	address = "https://example.invalid/owner/book.git"
	_git("config", f"url.{bare}.insteadOf", address, root=grove)
	access = version_control_remote_py_module.Access(address=address, username="reader", password="keep-private")
	hook = bare / "hooks" / "pre-receive"
	hook.parent.mkdir(exist_ok=True)
	hook.write_text(
		'#!/bin/sh\necho "no room for $GIT_CONFIG_VALUE_0 or keep-private https://one:p@ss@example.invalid/book" >&2\nexit 1\n',
		encoding="utf-8",
	)
	hook.chmod(0o755)
	with pytest.raises(RuntimeError) as refusal:
		version_control_remote_py_module.push(
			branches={"book": version_control_py_module.current_commit()}, tags={}, access=access
		)
	said = str(refusal.value)
	assert "no room for" in said and "https://example.invalid/book" in said
	assert "keep-private" not in said and "p@ss" not in said
	assert base64.b64encode(b"reader:keep-private").decode() not in said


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
