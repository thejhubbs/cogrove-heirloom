import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import pytest

import forge_authentication_py_module
import forge_check_py_module
import forge_pull_request_py_module
import forge_repository_py_module
import orchard_py_module
import py_bootstrap
import remote_repository_py_module
from version_control_forge_py_module import Refused, Remote, UnsupportedHost
from version_control_remote_py_module import Access


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The author has one change on the `@Dev Branch`. The forge recognizes
# the address of `origin` and supplies access to a repository on disk.
# The checks on the proposal can take longer than the author can wait.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Opening the repository uses the address as written, even where this
# `@Machine` rewrites it for transfers.
def test_the_forge_sees_the_original_address(grove: Path) -> None:
	remote = remote_repository_py_module.open_remote()
	assert (remote.owner, remote.repo, remote.address) == ("t", "grove", _ADDRESS)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A different host has no sign-in here.
def test_no_other_host_is_tried(grove: Path) -> None:
	_git("remote", "set-url", "origin", "https://other.invalid/t/grove", root=grove)
	with pytest.raises(UnsupportedHost):
		remote_repository_py_module.open_remote()


# The `@Staging Changeset` is pushed.
def test_a_staging_changeset_is_pushed_under_its_name_and_the_folder_stays_on_its_version_control_branch(
	grove: Path,
) -> None:
	head = _head(grove)
	_git("tag", "-a", "private", "-m", "stay here", root=grove)
	_git("config", "push.followTags", "true", root=grove)
	remote_repository_py_module.publish_names(
		remote_repository_py_module.open_remote(), branches={_NAME: head}, tags={}
	)
	assert _git("tag", "--list", "private", root=_bare(grove)) == ""
	assert _head(_bare(grove), ref=f"refs/heads/{_NAME}") == head
	assert _git("symbolic-ref", "--short", "HEAD", root=grove).strip() == "dev"
	assert _git("branch", "--list", _NAME, root=grove) == ""


# The remote already holds its name, with a commit the `@Staging Changeset` lacks.
def test_a_name_the_remote_holds_with_other_commits_is_not_forced(grove: Path) -> None:
	bare = _bare(grove)
	other = _git(
		"commit-tree", "staging^{tree}", "-p", "staging", "-m", "someone else's", root=bare
	).strip()
	_git("update-ref", f"refs/heads/{_NAME}", other, root=bare)
	with pytest.raises(Refused):
		remote_repository_py_module.publish_names(
			remote_repository_py_module.open_remote(), branches={_NAME: _head(grove)}, tags={}
		)
	assert _head(bare, ref=f"refs/heads/{_NAME}") == other


# The `@Staging Branch` of the `@Remote Repository` moves on after a merge.
def test_the_local_staging_branch_follows_the_remotes(grove: Path) -> None:
	bare = _bare(grove)
	landed = _git(
		"commit-tree", "staging^{tree}", "-p", "staging", "-m", "landed", root=bare
	).strip()
	_git("update-ref", "refs/heads/staging", landed, root=bare)
	remote_repository_py_module.follow_staging_branch(remote_repository_py_module.open_remote())
	assert _head(grove, ref="staging") == landed


# The `@Staging Branch` on this `@Machine` parts from that of the `@Remote Repository`, so it cannot follow.
def test_a_staging_branch_that_parted_from_the_remotes_is_not_forced(grove: Path) -> None:
	bare = _bare(grove)
	theirs = _git(
		"commit-tree", "staging^{tree}", "-p", "staging", "-m", "theirs", root=bare
	).strip()
	_git("update-ref", "refs/heads/staging", theirs, root=bare)
	mine = _head(grove)
	_git("branch", "-f", "staging", mine, root=grove)
	with pytest.raises(Refused):
		remote_repository_py_module.follow_staging_branch(remote_repository_py_module.open_remote())
	assert _head(grove, ref="staging") == mine


# Another writer lands work that this folder has never seen.
def test_staging_is_read_from_the_remote_before_and_after_the_check(grove: Path) -> None:
	remote = remote_repository_py_module.open_remote()
	assert remote_repository_py_module.includes_staging(remote, commit=_head(grove))
	bare = _bare(grove)
	incoming = _git("commit-tree", "staging^{tree}", "-p", "staging", "-m", "elsewhere", root=bare).strip()
	_git("update-ref", "refs/heads/staging", incoming, root=bare)
	assert not remote_repository_py_module.includes_staging(remote, commit=_head(grove))


# The `@Staging Changeset` has a name, a title and a summary.
def test_a_proposal_asks_to_merge_the_named_work_into_staging(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	remote = remote_repository_py_module.open_remote()
	propose = Mock(return_value=_OPENED)
	monkeypatch.setattr(forge_pull_request_py_module, "open_pull_request", propose)
	assert remote_repository_py_module.open_staging_pull_request(
		remote, name=_NAME, title="Two letters", summary="Add a and b."
	) == _OPENED
	propose.assert_called_once_with(remote, head=_NAME, base="staging", title="Two letters", body="Add a and b.")


# A run appears and succeeds.
def test_the_proposed_commit_is_checked_every_ten_seconds(grove: Path, clock: _Clock, check: Mock) -> None:
	check.side_effect = [_report("missing"), _report("running"), _report("green")]
	assert _wait(grove) == {**_report("green"), "retried": False}
	assert clock.slept == [10, 10]
	check.assert_called_with(
		remote_repository_py_module.open_remote(), name="quality-gate", commit=_head(grove), pull_request=True
	)


# The first request never started. The next one does.
def test_a_missing_run_is_retried_after_one_minute(grove: Path, clock: _Clock, check: Mock, retry: Mock) -> None:
	check.side_effect = [_report("missing")] * 7 + [_report("green")]
	assert _wait(grove) == {**_report("green"), "retried": True}
	retry.assert_called_once_with(remote_repository_py_module.open_remote(), pull_request=_OPENED)
	assert clock.now == 70


# The second request also goes unanswered.
def test_a_missing_run_is_given_two_minutes_after_its_only_retry(
	grove: Path, clock: _Clock, check: Mock, retry: Mock
) -> None:
	check.return_value = _report("missing")
	assert _wait(grove) == {**_report("missing"), "state": "not_started", "retried": True}
	assert retry.call_count == 1
	assert clock.now == 180


# The run never ends.
def test_a_started_run_is_given_fifteen_minutes_without_a_retry(
	grove: Path, clock: _Clock, check: Mock, retry: Mock
) -> None:
	check.return_value = _report("running")
	assert _wait(grove) == {**_report("running"), "retried": False}
	assert clock.now == 15 * 60
	retry.assert_not_called()


# A failed step comes back with details the author can act on.
def test_a_failed_run_ends_the_wait_and_passes_on_its_log(grove: Path, clock: _Clock, check: Mock) -> None:
	check.return_value = _report("red")
	assert _wait(grove) == {**_report("red"), "retried": False}
	assert not clock.slept


# A release report takes the current answer for the shared version.
@pytest.mark.parametrize("state", ["missing", "running", "red", "green"])
def test_a_release_reads_the_push_check_once_without_waiting(
	grove: Path, clock: _Clock, check: Mock, state: str
) -> None:
	check.return_value = _report(state)
	remote = remote_repository_py_module.open_remote()
	head = _head(grove, ref="staging")
	assert remote_repository_py_module.read_remote_quality_gate(remote, commit=head) == _report(state)
	check.assert_called_once_with(remote, name="quality-gate", commit=head, pull_request=False)
	assert not clock.slept


# A `@Release - Remote Release` was made: the `@Main Branch` moved forward to what the `@Staging Branch` holds, and was tagged.
def test_the_local_main_branch_and_the_tag_follow_a_release(grove: Path) -> None:
	bare = _bare(grove)
	landed = _git(
		"commit-tree", "staging^{tree}", "-p", "staging", "-m", "landed", root=bare
	).strip()
	for ref in ("refs/heads/staging", "refs/heads/main", "refs/tags/v0.1"):
		_git("update-ref", ref, landed, root=bare)
	staging_branch = _head(grove, ref="staging")
	remote_repository_py_module.follow_release(remote_repository_py_module.open_remote(), tag="v0.1")
	assert _head(grove, ref="main") == landed
	assert _head(grove, ref="refs/tags/v0.1") == landed
	# Moving the `@Staging Branch` is left to `@Staging Branch - Following the Remote`.
	assert _head(grove, ref="staging") == staging_branch


# The `@Main Branch` on this `@Machine` parted from that of the `@Remote Repository`, so it cannot follow.
def test_a_main_branch_that_parted_from_the_remotes_is_not_forced(grove: Path) -> None:
	bare = _bare(grove)
	theirs = _git("commit-tree", "main^{tree}", "-p", "main", "-m", "theirs", root=bare).strip()
	for ref in ("refs/heads/main", "refs/tags/v0.1"):
		_git("update-ref", ref, theirs, root=bare)
	mine = _head(grove)
	_git("branch", "-f", "main", mine, root=grove)
	with pytest.raises(Refused):
		remote_repository_py_module.follow_release(remote_repository_py_module.open_remote(), tag="v0.1")
	assert _head(grove, ref="main") == mine


# The `@Staging Branch` has moved on this `@Machine`, and a tag was made.
def test_refs_are_pushed_under_their_own_names(grove: Path) -> None:
	_git("branch", "-f", "staging", "HEAD", root=grove)
	_git("tag", "v0.0", "main", root=grove)
	remote_repository_py_module.publish_names(
		remote_repository_py_module.open_remote(), branches={"staging": None}, tags={"v0.0": None}
	)
	bare = _bare(grove)
	assert _head(bare, ref="refs/heads/staging") == _head(grove)
	assert _head(bare, ref="refs/tags/v0.0") == _head(grove, ref="main")


# The `@Staging Branch` of the `@Remote Repository` holds a commit that the one on this `@Machine` lacks.
def test_a_ref_the_remote_holds_with_other_commits_is_not_forced(grove: Path) -> None:
	bare = _bare(grove)
	theirs = _git(
		"commit-tree", "staging^{tree}", "-p", "staging", "-m", "theirs", root=bare
	).strip()
	_git("update-ref", "refs/heads/staging", theirs, root=bare)
	_git("branch", "-f", "staging", "HEAD", root=grove)
	with pytest.raises(Refused):
		remote_repository_py_module.publish_names(
			remote_repository_py_module.open_remote(), branches={"staging": None}, tags={}
		)
	assert _head(bare, ref="refs/heads/staging") == theirs


# A merged proposal frees its name.
@pytest.mark.parametrize("changed", [True, False])
def test_merge_settings_ask_to_delete_the_source_after_a_merge(
	grove: Path, monkeypatch: pytest.MonkeyPatch, changed: bool
) -> None:
	configure = Mock(return_value=changed)
	monkeypatch.setattr(forge_repository_py_module, "configure_merges", configure)
	remote = remote_repository_py_module.open_remote()
	assert remote_repository_py_module.set_merge_settings(remote) is changed
	configure.assert_called_once_with(remote, delete_branch=True)


# Reading proposals is allowed. Reading runs takes another permission.
def test_both_reads_needed_to_land_are_checked(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	remote = remote_repository_py_module.open_remote()
	denied = Refused("Access denied", permission="Read checks")
	read = Mock(side_effect=lambda remote, *, of: denied if of == "check runs" else None)
	monkeypatch.setattr(forge_authentication_py_module, "refused_read", read)
	checked = remote_repository_py_module.check_make_a_landing_access(remote)
	assert read.call_args_list == [call(remote, of="pull requests"), call(remote, of="check runs")]
	assert checked[0] == {"reads": "any `@Staging Pull Request`", "ok": True, "said": None, "permission": None}
	assert checked[1] == {
		"reads": "the runs of the `@Remote Quality Gate`", "ok": False, "said": "Access denied", "permission": "Read checks",
	}


# The author signs in after seeing a warning.
def test_a_grove_with_a_remote_checks_its_login(grove: Path, login: Mock) -> None:
	login.side_effect = [False, True]
	status, detail = remote_repository_py_module.check_grove(root=grove, environ={})
	assert status == "warn"
	assert detail.startswith("Sign in to land or release") and detail.endswith(forge_authentication_py_module.LOGIN_LINE)
	assert remote_repository_py_module.check_grove(root=grove, environ={}) == ("ok", "signed in to the forge")


# There is no matching host for this address.
def test_an_unrecognized_address_is_not_reported_as_signed_in(grove: Path, login: Mock) -> None:
	_git("remote", "set-url", "origin", "https://other.invalid/t/grove", root=grove)
	status, detail = remote_repository_py_module.check_grove(root=grove, environ={})
	assert status == "warn" and "address" in detail
	login.assert_not_called()



def test_a_grove_without_a_remote_needs_no_login(grove: Path, login: Mock) -> None:
	_git("remote", "remove", "origin", root=grove)
	assert remote_repository_py_module.check_grove(root=grove, environ={}) == (
		"ok", "no `@Remote Repository`, so nothing signs in to one",
	)
	login.assert_not_called()


def test_an_heirloom_needs_no_login_even_with_a_remote(grove: Path, login: Mock, stage_orchard) -> None:
	orchard = stage_orchard(grove.parent / "Orchard", ())
	heirloom = orchard_py_module.heirloom_folder(orchard)
	_git("init", "-q", root=heirloom)
	_git("remote", "add", "origin", _ADDRESS, root=heirloom)
	assert remote_repository_py_module.check_grove(root=heirloom, environ={}) == (
		"ok", "`@Heirloom` lands nothing, so nothing signs in to its `@Remote Repository`",
	)
	login.assert_not_called()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The public tests cover the wait and the transfer refusals.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# No other concept gets a separate treatment here.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_ADDRESS = "https://host.invalid/t/grove.git"
_NAME = "two-letters"
_OPENED = {"number": 7, "address": "https://host.invalid/t/grove/proposal/7"}


def _open(address: str) -> Remote:
	if address != _ADDRESS:
		raise UnsupportedHost("Unknown repository address")
	access = Access(address=address, username="author", password="private")
	return Remote(owner="t", repo="grove", access=access)


def _report(state: str) -> dict:
	return {
		"state": state,
		"run": None if state == "missing" else "https://host.invalid/run/31",
		"conclusion": {"red": "failure", "green": "success"}.get(state),
		"failed_steps": [{"job": "gate", "step": "Read", "lines": ["Missing file"]}] if state == "red" else [],
	}


@pytest.fixture
def login(monkeypatch: pytest.MonkeyPatch) -> Mock:
	login = Mock()
	monkeypatch.setattr(forge_authentication_py_module, "signed_in", login)
	return login


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> Mock:
	check = Mock()
	monkeypatch.setattr(forge_check_py_module, "read", check)
	return check


@pytest.fixture
def retry(monkeypatch: pytest.MonkeyPatch) -> Mock:
	retry = Mock()
	monkeypatch.setattr(forge_pull_request_py_module, "retry_checks", retry)
	return retry


def _wait(grove: Path) -> dict:
	return remote_repository_py_module.wait_for_remote_quality_gate(
		remote_repository_py_module.open_remote(), staging_pull_request=_OPENED, commit=_head(grove)
	)


class _Clock:
	def __init__(self) -> None:
		self.now = 0
		self.slept: list[int] = []

	def sleep(self, seconds: int) -> None:
		self.slept.append(seconds)
		self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
	stand_in = _Clock()
	monkeypatch.setattr(remote_repository_py_module, "_sleep", stand_in.sleep)
	monkeypatch.setattr(remote_repository_py_module, "_now", lambda: stand_in.now)
	return stand_in


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "-b", "main", root=root)
	_commit(root, rel=".gitignore", text=".env\n")
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	_git("clone", "-q", "--bare", str(root), str(tmp_path / "remote.git"), root=root)
	_git("remote", "add", "origin", _ADDRESS, root=root)
	_git("config", f"url.{_bare(root)}.insteadOf", _ADDRESS, root=root)
	_commit(root, rel="a.txt", text="a")
	monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
	monkeypatch.setattr(forge_authentication_py_module, "open_remote", _open)
	monkeypatch.setattr(forge_authentication_py_module, "repository_at", lambda address: ("t", "grove") if address == _ADDRESS else None)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


def _bare(grove: Path) -> Path:
	return grove.parent / "remote.git"


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()


def _commit(root: Path, *, rel: str, text: str) -> None:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	_git("add", rel, root=root)
	_git("commit", "-q", "-m", f"write {rel}", root=root)
