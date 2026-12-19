import base64
import json
import os
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import github_forge_py_module
import orchard_py_module
import remote_repository_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A `@Grove` on the `@Dev Branch` holds one commit that the `@Staging Branch` lacks, the `@Staging Changeset` `two-letters`.
# Its `origin` is an address on GitHub, which git is told to find in a bare `@Version Control Repository`
# on this `@Machine`, and the `gh` of this `@Machine` is logged in. `gh` and GitHub itself are
# each a stand-in that answers from what the test wrote, so no test reaches the
# network.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# A `@Grove` with a remote and a token opens its remote.
def test_a_grove_with_a_remote_and_a_token_opens_its_remote(grove: Path) -> None:
	remote = remote_repository_py_module.open_remote()
	assert (remote.owner, remote.repo) == ("t", "grove")


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The remote's address is written in each form git takes for GitHub.
@pytest.mark.parametrize(
	"address",
	[
		"https://github.com/t/grove.git",
		"https://github.com/t/grove",
		"https://someone@github.com/t/grove.git",
		"git@github.com:t/grove.git",
		"ssh://git@github.com/t/grove.git",
	],
)
def test_the_owner_and_the_repo_come_from_origins_address(grove: Path, address: str) -> None:
	_git("remote", "set-url", "origin", address, root=grove)
	remote = remote_repository_py_module.open_remote()
	assert (remote.owner, remote.repo) == ("t", "grove")


# The remote is moved to a host nothing here answers for.
@pytest.mark.parametrize(
	"address", ["https://gitlab.com/t/grove.git", "/srv/git/grove.git", "https://github.com/t"]
)
def test_an_origin_that_is_no_address_on_github_is_refused(grove: Path, address: str) -> None:
	_git("remote", "set-url", "origin", address, root=grove)
	with pytest.raises(remote_repository_py_module.NotGitHub):
		remote_repository_py_module.open_remote()


# Each call is signed in with the token `gh` gives for github.com.
def test_the_token_is_the_one_gh_gives_for_github(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/compare", body={"behind_by": 0})
	remote_repository_py_module.behind_by(remote_repository_py_module.open_remote(), commit=_head(grove))
	assert github.asked[0]["headers"]["Authorization"] == f"Bearer {_TOKEN}"
	assert _gh_asked(grove) == ["auth token --hostname github.com"]


# `gh` is logged out on this `@Machine`, or answers with more than one token.
@pytest.mark.parametrize("token", [None, "", "two words"])
def test_a_machine_whose_gh_gives_no_token_is_refused_with_the_login_line(
	grove: Path, monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
	_gh_answering(grove, monkeypatch=monkeypatch, token=token)
	with pytest.raises(remote_repository_py_module.NoToken) as refusal:
		remote_repository_py_module.open_remote()
	assert str(refusal.value) == "`gh` gives no token for github.com; sign in with `gh auth login --scopes workflow`"


# This `@Machine` has no `gh`.
def test_a_machine_without_gh_is_refused_with_the_install(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setenv("PATH", str(grove.parent / "nothing"))
	with pytest.raises(remote_repository_py_module.NoToken) as refusal:
		remote_repository_py_module.create_repository(name="field-notes")
	assert "not on this `@Machine`; install it, then sign in with `gh auth login --scopes workflow`" in str(refusal.value)


# `gh auth status` passes where `gh` is logged in, and fails where it is logged out or absent.
def test_signed_in_follows_gh_auth_status(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	assert remote_repository_py_module.signed_in() is True
	assert _gh_asked(grove) == ["auth status --hostname github.com"]
	_gh_answering(grove, monkeypatch=monkeypatch, token=None)
	assert remote_repository_py_module.signed_in() is False
	monkeypatch.setenv("PATH", str(grove.parent / "nothing"))
	assert remote_repository_py_module.signed_in() is False


# The `@Staging Changeset` is pushed.
def test_a_staging_changeset_is_pushed_under_its_name_and_the_folder_stays_on_its_version_control_branch(
	grove: Path,
) -> None:
	head = _head(grove)
	_git("tag", "-a", "private", "-m", "stay here", root=grove)
	_git("config", "push.followTags", "true", root=grove)
	remote_repository_py_module.push_staging_changeset(
		remote_repository_py_module.open_remote(), commit=head, name=_NAME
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
	with pytest.raises(github_forge_py_module.Refused):
		remote_repository_py_module.push_staging_changeset(
			remote_repository_py_module.open_remote(), commit=_head(grove), name=_NAME
		)
	assert _head(bare, ref=f"refs/heads/{_NAME}") == other


# The `@Staging Branch` of the `@Remote Repository` moves on, as a merge on GitHub moves it.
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
	with pytest.raises(github_forge_py_module.Refused):
		remote_repository_py_module.follow_staging_branch(remote_repository_py_module.open_remote())
	assert _head(grove, ref="staging") == mine


# GitHub compares the `@Staging Changeset` with the `@Staging Branch`.
def test_a_staging_changeset_is_behind_by_what_github_counts(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/compare", body={"behind_by": 2, "ahead_by": 1})
	remote = remote_repository_py_module.open_remote()
	assert remote_repository_py_module.behind_by(remote, commit=_head(grove)) == 2
	assert github.asked[0]["url"].endswith(f"/repos/t/grove/compare/staging...{_head(grove)}")
	assert github.asked[0]["headers"]["User-Agent"] == "github-forge/1.0"


# No `@Staging Pull Request` is open for the `@Staging Changeset` yet.
def test_a_staging_pull_request_is_opened_with_its_title_and_its_summary(
	grove: Path, github: _GitHub
) -> None:
	github.answer("GET", path="/pulls", body=[])
	github.answer("POST", path="/pulls", status=201, body=_PULL_REQUEST)
	opened = remote_repository_py_module.open_staging_pull_request(
		remote_repository_py_module.open_remote(), name=_NAME, title=_TITLE, summary=_SUMMARY
	)
	assert opened == {"number": 7, "address": "https://github.com/t/grove/pull/7"}
	sent = json.loads(github.asked[1]["body"])
	assert (sent["title"], sent["head"], sent["base"]) == (_TITLE, _NAME, "staging")
	assert sent["body"] == _SUMMARY
	assert "head=t%3Atwo-letters" in github.asked[0]["url"]


# `@Make a Landing` runs a second time, and its `@Staging Pull Request` is still open.
def test_a_staging_pull_request_already_open_is_the_one_used(
	grove: Path, github: _GitHub
) -> None:
	github.answer("GET", path="/pulls", body=[{**_PULL_REQUEST, "title": "an older title", "body": ""}])
	github.answer("PATCH", path="/pulls/7", body=_PULL_REQUEST)
	opened = remote_repository_py_module.open_staging_pull_request(
		remote_repository_py_module.open_remote(), name=_NAME, title=_TITLE, summary=_SUMMARY
	)
	assert opened["number"] == 7
	assert [asked["method"] for asked in github.asked] == ["GET", "PATCH"]
	assert json.loads(github.asked[1]["body"])["title"] == _TITLE


# The `@Remote Quality Gate` runs, and ends green.
def test_a_remote_quality_gate_is_green_once_its_run_ends_in_success(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	github.answer("GET", path="/actions/runs", body={"workflow_runs": []})
	github.answer("GET", path="/actions/runs", body=_runs(head, status="in_progress"))
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="success"))
	remote_quality_gate = _wait(grove)
	assert remote_quality_gate["state"] == "green"
	assert remote_quality_gate["reopened"] is False
	assert remote_quality_gate["run"] == "https://github.com/t/grove/actions/runs/31"
	# Asked every 10 seconds.
	assert clock.slept == [10, 10]


# A run of another GitHub workflow, and one for another commit, are also listed.
def test_only_the_run_of_the_remote_quality_gate_for_the_commit_is_read(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	listed = [
		{**_run(head, status="completed", conclusion="failure"), "id": 40, "path": ".github/workflows/other.yml"},
		{**_run("c" * 40, status="completed", conclusion="failure"), "id": 41},
		_run(head, status="completed", conclusion="success"),
	]
	github.answer("GET", path="/actions/runs", body={"workflow_runs": listed})
	assert _wait(grove)["state"] == "green"
	assert f"head_sha={head}" in github.asked[0]["url"]


# The `@Remote Quality Gate` ends red, in its Quality Gate step.
def test_a_red_remote_quality_gate_names_each_failed_step_with_the_lines_of_its_log(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="failure"))
	github.answer("GET", path="/actions/runs/31/jobs", body={"jobs": [_JOB]})
	github.answer("GET", path="/actions/jobs/52/logs", status=302, headers={"Location": _LOG_ADDRESS})
	github.answer("GET", path=_LOG_ADDRESS, raw=_LOG.encode("utf-8"))
	remote_quality_gate = _wait(grove)
	assert remote_quality_gate["state"] == "red"
	assert remote_quality_gate["conclusion"] == "failure"
	assert remote_quality_gate["failed_steps"] == [
		{
			"job": "gate",
			"step": "Quality Gate",
			"lines": [
				"##[group]Run python py_entry.py quality_gate_py_script",
				'{"error": "file-title-mismatch in Broken.mdai"}',
				"##[error]Process completed with exit code 1.",
			],
		}
	]
	# The log's second address is sent no sign-in, which it refuses.
	log = github.asked[-1]
	assert log["url"] == _LOG_ADDRESS
	assert "Authorization" not in log["headers"]
	assert all(_TOKEN not in value for value in log["headers"].values())


# The log's address gives no second address.
def test_a_log_that_cannot_be_read_still_names_the_failed_step(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="failure"))
	github.answer("GET", path="/actions/runs/31/jobs", body={"jobs": [_JOB]})
	github.answer("GET", path="/actions/jobs/52/logs", status=404, body={"message": "Not Found"})
	(step,) = _wait(grove)["failed_steps"]
	assert (step["job"], step["step"], step["lines"]) == ("gate", "Quality Gate", [])
	assert "404" in step["log_error"]


# GitHub ends the job before any step runs.
def test_a_failed_job_with_no_step_is_named_with_no_step(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="failure"))
	github.answer("GET", path="/actions/runs/31/jobs", body={"jobs": [{**_JOB, "steps": []}]})
	github.answer("GET", path="/actions/jobs/52/logs", status=404, body={"message": "Not Found"})
	(step,) = _wait(grove)["failed_steps"]
	assert (step["job"], step["step"]) == ("gate", None)


# No run comes, and one comes once the `@Staging Pull Request` is reopened.
def test_a_remote_quality_gate_that_has_not_started_in_a_minute_is_started_by_reopening_once(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	for _ in range(7):
		github.answer("GET", path="/actions/runs", body={"workflow_runs": []})
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="success"))
	github.answer("PATCH", path="/pulls/7", body=_PULL_REQUEST)
	remote_quality_gate = _wait(grove)
	assert remote_quality_gate["state"] == "green"
	assert remote_quality_gate["reopened"] is True
	patches = [json.loads(asked["body"]) for asked in github.asked if asked["method"] == "PATCH"]
	assert patches == [{"state": "closed"}, {"state": "open"}]
	# Reopened once a minute passed with no run.
	assert clock.now == 70


# No run comes at all.
def test_a_remote_quality_gate_that_never_starts_is_reopened_once_and_then_given_up(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	github.answer("GET", path="/actions/runs", body={"workflow_runs": []})
	github.answer("PATCH", path="/pulls/7", body=_PULL_REQUEST)
	remote_quality_gate = _wait(grove)
	assert remote_quality_gate["state"] == "not_started"
	assert remote_quality_gate["reopened"] is True
	assert [asked["method"] for asked in github.asked].count("PATCH") == 2
	# A minute before the reopen, and two after it.
	assert clock.now == 180


# The run never ends.
def test_a_remote_quality_gate_is_waited_on_no_longer_than_fifteen_minutes(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	github.answer("GET", path="/actions/runs", body=_runs(_head(grove), status="in_progress"))
	remote_quality_gate = _wait(grove)
	assert remote_quality_gate["state"] == "running"
	assert clock.now == 15 * 60


# GitHub answers with something else than what its API gives.
@pytest.mark.parametrize(
	"body",
	[
		{},
		[],
		{"workflow_runs": {}},
		{"workflow_runs": [{"id": "31"}]},
		{"workflow_runs": [{"id": True, "status": "completed"}]},
		{"workflow_runs": ["a run"]},
	],
)
def test_an_answer_in_a_shape_not_expected_is_refused_with_its_reason(
	grove: Path, github: _GitHub, clock: _Clock, body: object
) -> None:
	github.answer("GET", path="/actions/runs", body=body)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		_wait(grove)
	assert "a shape that is not known here" in str(refusal.value)


# The commit the `@Staging Branch` holds has the run its own push started, and it ended green.
def test_a_remote_quality_gate_is_read_once_from_the_run_a_push_started(
	grove: Path, github: _GitHub, clock: _Clock
) -> None:
	head = _head(grove)
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="success"))
	remote_quality_gate = remote_repository_py_module.read_remote_quality_gate(remote_repository_py_module.open_remote(), commit=head)
	assert remote_quality_gate == {
		"state": "green",
		"run": "https://github.com/t/grove/actions/runs/31",
		"conclusion": "success",
		"failed_steps": [],
	}
	assert "event=push" in github.asked[0]["url"] and f"head_sha={head}" in github.asked[0]["url"]
	# Asked once, and never waited for.
	assert len(github.asked) == 1 and clock.slept == []


# The run has not ended, or none was ever started for the commit.
@pytest.mark.parametrize(
	("listed", "state"),
	[("in_progress", "running"), ("queued", "running"), (None, "missing")],
)
def test_a_remote_quality_gate_read_once_is_running_or_missing_and_is_not_waited_for(
	grove: Path, github: _GitHub, clock: _Clock, listed: str | None, state: str
) -> None:
	head = _head(grove)
	body = {"workflow_runs": []} if listed is None else _runs(head, status=listed)
	github.answer("GET", path="/actions/runs", body=body)
	remote_quality_gate = remote_repository_py_module.read_remote_quality_gate(remote_repository_py_module.open_remote(), commit=head)
	assert remote_quality_gate["state"] == state
	assert remote_quality_gate["failed_steps"] == []
	assert clock.slept == []


# The run ended red.
def test_a_remote_quality_gate_read_once_names_each_failed_step_when_it_is_red(
	grove: Path, github: _GitHub
) -> None:
	head = _head(grove)
	github.answer("GET", path="/actions/runs", body=_runs(head, status="completed", conclusion="failure"))
	github.answer("GET", path="/actions/runs/31/jobs", body={"jobs": [_JOB]})
	github.answer("GET", path="/actions/jobs/52/logs", status=302, headers={"Location": _LOG_ADDRESS})
	github.answer("GET", path=_LOG_ADDRESS, raw=_LOG.encode("utf-8"))
	remote_quality_gate = remote_repository_py_module.read_remote_quality_gate(remote_repository_py_module.open_remote(), commit=head)
	assert (remote_quality_gate["state"], remote_quality_gate["conclusion"]) == ("red", "failure")
	assert [(step["job"], step["step"]) for step in remote_quality_gate["failed_steps"]] == [("gate", "Quality Gate")]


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
	with pytest.raises(github_forge_py_module.Refused):
		remote_repository_py_module.follow_release(remote_repository_py_module.open_remote(), tag="v0.1")
	assert _head(grove, ref="main") == mine


# GitHub is asked for a new `@Version Control Repository` on the token's account, as a `@Grove`
# with no remote asks.
def test_a_repository_is_made_private_on_the_tokens_own_account(grove: Path, github: _GitHub) -> None:
	github.answer("POST", path=_MAKE, status=201, body=_MADE)
	remote = remote_repository_py_module.create_repository(name="field-notes")
	assert (remote.owner, remote.repo) == ("someone", "field-notes")
	assert remote.address == "https://github.com/someone/field-notes.git"
	assert github.asked[0]["url"] == _MAKE
	assert json.loads(github.asked[0]["body"]) == {"name": "field-notes", "private": True}
	assert github.asked[0]["headers"]["Authorization"] == f"Bearer {_TOKEN}"
	assert _TOKEN not in repr(remote)


# `gh` is logged out on this `@Machine`.
def test_no_repository_is_asked_for_without_a_token(
	grove: Path, github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
	_gh_answering(grove, monkeypatch=monkeypatch, token=None)
	with pytest.raises(remote_repository_py_module.NoToken):
		remote_repository_py_module.create_repository(name="field-notes")
	assert github.asked == []


# The `@Staging Branch` has moved on this `@Machine`, and a tag was made.
def test_refs_are_pushed_under_their_own_names(grove: Path) -> None:
	_git("branch", "-f", "staging", "HEAD", root=grove)
	_git("tag", "v0.0", "main", root=grove)
	remote_repository_py_module.publish_names(
		remote_repository_py_module.open_remote(), branches=["staging"], tags=["v0.0"]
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
	with pytest.raises(github_forge_py_module.Refused):
		remote_repository_py_module.publish_names(
			remote_repository_py_module.open_remote(), branches=["staging"], tags=[]
		)
	assert _head(bare, ref="refs/heads/staging") == theirs


# A new `@Version Control Repository` allows every way to merge, and deletes no `@Version Control Branch`.
def test_the_merge_settings_are_set_and_read_back(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="", body=_AS_MADE)
	github.answer("PATCH", path="", body=_AS_SET)
	assert remote_repository_py_module.set_merge_settings(remote_repository_py_module.open_remote()) is True
	assert json.loads(github.asked[1]["body"]) == {
		"allow_merge_commit": True,
		"allow_squash_merge": False,
		"allow_rebase_merge": False,
		"delete_branch_on_merge": True,
	}
	assert github.asked[1]["url"] == "https://api.github.com/repos/t/grove"


# The `@Remote Repository` was set by an earlier run.
def test_merge_settings_already_made_are_left_alone(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="", body=_AS_SET)
	assert remote_repository_py_module.set_merge_settings(remote_repository_py_module.open_remote()) is False
	assert [asked["method"] for asked in github.asked] == ["GET"]


# GitHub answers the change with the `@Remote Repository` as it was.
def test_merge_settings_github_did_not_take_are_refused(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="", body=_AS_MADE)
	github.answer("PATCH", path="", body=_AS_MADE)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		remote_repository_py_module.set_merge_settings(remote_repository_py_module.open_remote())
	assert "does not read as the settings it was sent" in str(refusal.value)


# The token reads each `@Staging Pull Request`, and may not read the runs of the `@Remote Quality Gate`.
def test_each_thing_make_a_landing_reads_is_asked_for_and_a_refusal_names_its_permission(
	grove: Path, github: _GitHub
) -> None:
	github.answer("GET", path="/pulls", body=[])
	github.answer(
		"GET",
		path="/actions/runs",
		status=403,
		body={"message": "Resource not accessible by personal access token"},
		headers={"X-Accepted-GitHub-Permissions": "actions=read"},
	)
	checked = remote_repository_py_module.check_make_a_landing_access(remote_repository_py_module.open_remote())
	assert checked[0] == {"reads": "any `@Staging Pull Request`", "ok": True, "said": None, "permission": None}
	assert (checked[1]["reads"], checked[1]["ok"]) == ("the runs of the `@Remote Quality Gate`", False)
	assert checked[1]["permission"] == "Actions at read"
	assert checked[1]["said"].startswith("GitHub answered 403: Resource not accessible")
	assert [asked["method"] for asked in github.asked] == ["GET", "GET"]


def test_a_grove_with_a_remote_checks_its_login(grove: Path, monkeypatch) -> None:
	_gh_answering(grove, monkeypatch=monkeypatch, token=None)
	status, detail = remote_repository_py_module.check_grove(root=grove, environ={})
	assert status == "warn"
	assert detail.startswith("gh auth status fails")
	assert detail.endswith("; gh auth login --scopes workflow")
	assert _gh_asked(grove) == ["auth status --hostname github.com"]
	_gh_answering(grove, monkeypatch=monkeypatch, token=_TOKEN)
	assert remote_repository_py_module.check_grove(root=grove, environ={}) == ("ok", "gh auth status passes")


def test_a_grove_without_a_remote_needs_no_login(grove: Path) -> None:
	_git("remote", "remove", "origin", root=grove)
	assert remote_repository_py_module.check_grove(root=grove, environ={}) == (
		"ok", "no `@Remote Repository`, so nothing signs in to one",
	)
	assert _gh_asked(grove) == []


def test_an_heirloom_needs_no_login_even_with_a_remote(grove: Path, stage_orchard) -> None:
	orchard = stage_orchard(grove.parent / "Orchard", ())
	heirloom = orchard_py_module.heirloom_folder(orchard)
	_git("init", "-q", root=heirloom)
	_git("remote", "add", "origin", "https://github.com/t/grove.git", root=heirloom)
	assert remote_repository_py_module.check_grove(root=heirloom, environ={}) == (
		"ok", "`@Heirloom` lands nothing, so nothing signs in to its `@Remote Repository`",
	)
	assert _gh_asked(grove) == []


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None: `@Remote Repository Py Module` is built from git and from `@GitHub Forge Py Module`,
# and carves nothing out for another `@Concept`.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "github_pat_STANDIN0123456789"
_BASIC = base64.b64encode(f"x-access-token:{_TOKEN}".encode()).decode()
_NAME = "two-letters"
_SUMMARY = "Adds a and b.\n\nEach is one letter long."
_TITLE = "Add two letters"
_PULL_REQUEST = {
	"number": 7,
	"html_url": "https://github.com/t/grove/pull/7",
	"state": "open",
	"title": _NAME,
	"body": f"{_SUMMARY}\n\n- aaaaaaaa write a.txt",
	"head": {"ref": _NAME},
}
_OPENED = {"number": 7, "address": "https://github.com/t/grove/pull/7"}
_MAKE = "https://api.github.com/user/repos"
_AS_MADE = {
	"allow_merge_commit": True,
	"allow_squash_merge": True,
	"allow_rebase_merge": True,
	"delete_branch_on_merge": False,
}
_AS_SET = {
	"allow_merge_commit": True,
	"allow_squash_merge": False,
	"allow_rebase_merge": False,
	"delete_branch_on_merge": True,
}
_MADE = {
	"name": "field-notes",
	"owner": {"login": "someone"},
	"private": True,
	"html_url": "https://github.com/someone/field-notes",
	**_AS_MADE,
}
_LOG_ADDRESS = "https://logs.example.invalid/job/52?sig=abc"
_JOB = {
	"id": 52,
	"name": "gate",
	"status": "completed",
	"conclusion": "failure",
	"steps": [
		{
			"name": "Install",
			"conclusion": "success",
			"started_at": "2026-11-24T18:00:01.000Z",
			"completed_at": "2026-11-24T18:00:20.000Z",
		},
		{
			"name": "Quality Gate",
			"conclusion": "failure",
			"started_at": "2026-11-24T18:00:21.000Z",
			"completed_at": "2026-11-24T18:01:57.000Z",
		},
	],
}
_LOG = "\n".join(
	[
		"﻿2026-11-24T18:00:01.1000000Z ##[group]Run npm ci",
		"2026-11-24T18:00:19.5000000Z added 212 packages",
		"2026-11-24T18:00:21.2000000Z ##[group]Run python py_entry.py quality_gate_py_script",
		'2026-11-24T18:01:57.3000000Z {"error": "file-title-mismatch in Broken.mdai"}',
		"2026-11-24T18:01:57.9000000Z ##[error]Process completed with exit code 1.",
		"2026-11-24T18:01:58.4000000Z Post job cleanup.",
	]
)


def _run(head: str, *, status: str, conclusion: str | None = None) -> dict:
	return {
		"id": 31,
		"status": status,
		"conclusion": conclusion,
		"head_sha": head,
		"path": ".github/workflows/quality-gate.yml",
		"html_url": "https://github.com/t/grove/actions/runs/31",
	}


def _runs(head: str, *, status: str, conclusion: str | None = None) -> dict:
	return {"workflow_runs": [_run(head, status=status, conclusion=conclusion)]}


def _wait(grove: Path) -> dict:
	return remote_repository_py_module.wait_for_remote_quality_gate(
		remote_repository_py_module.open_remote(), staging_pull_request=_OPENED, commit=_head(grove)
	)


class _GitHub:
	# Each call is answered from the list written for its method and path, in
	# order, and the last answer of a list is given again from then on.
	def __init__(self) -> None:
		self.asked: list[dict] = []
		self.answers: dict[tuple[str, str], list[github_forge_py_module._Answer]] = {}

	def answer(
		self,
		method: str,
		*,
		path: str,
		status: int = 200,
		body: object = None,
		raw: bytes | None = None,
		headers: dict[str, str] | None = None,
	) -> None:
		answer = github_forge_py_module._Answer(
			status=status,
			headers={key.lower(): value for key, value in (headers or {}).items()},
			body=raw if raw is not None else json.dumps(body).encode("utf-8"),
		)
		self.answers.setdefault((method, path), []).append(answer)

	def send(
		self, *, method: str, url: str, headers: dict[str, str], body: bytes | None, limit: int
	) -> github_forge_py_module._Answer:
		self.asked.append({"method": method, "url": url, "headers": headers, "body": body})
		path = url.removeprefix("https://api.github.com/repos/t/grove").partition("?")[0]
		if path.startswith("/compare/"):
			path = "/compare"
		listed = self.answers.get((method, url)) or self.answers[(method, path)]
		return listed.pop(0) if len(listed) > 1 else listed[0]


class _Clock:
	def __init__(self) -> None:
		self.now = 0
		self.slept: list[int] = []

	def sleep(self, seconds: int) -> None:
		self.slept.append(seconds)
		self.now += seconds


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
	def reached(**_: object) -> None:
		raise AssertionError("a test reached for the network")

	monkeypatch.setattr(github_forge_py_module, "_send", reached)
	# Git is left the one transport that stays on this `@Machine`.
	monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")


@pytest.fixture
def github(no_network: None, monkeypatch: pytest.MonkeyPatch) -> _GitHub:
	stand_in = _GitHub()
	monkeypatch.setattr(github_forge_py_module, "_send", stand_in.send)
	return stand_in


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
	_git("remote", "add", "origin", "https://github.com/t/grove.git", root=root)
	# GitHub's address is found on this `@Machine`, so a push and a fetch run
	# whole and reach nothing.
	_git(
		"config", f"url.{tmp_path / 'remote'}.insteadOf", "https://github.com/t/grove", root=root
	)
	_commit(root, rel="a.txt", text="a")
	_gh_answering(root, monkeypatch=monkeypatch, token=_TOKEN)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


def _bare(grove: Path) -> Path:
	return grove.parent / "remote.git"


def _gh_answering(grove: Path, *, monkeypatch: pytest.MonkeyPatch, token: str | None) -> None:
	# A `gh` of a few lines, ahead of the rest of PATH, which keeps what it was asked. It is
	# logged in where it has a token to give, and logged out where `token` is None.
	machine = grove.parent / "machine"
	machine.mkdir(exist_ok=True)
	gh = machine / "gh"
	given = "exit 1" if token is None else f"printf '%s\\n' '{token}'"
	gh.write_text(
		"#!/bin/sh\n"
		f'echo "$*" >> "{machine}/asked"\n'
		'case "$1 $2" in\n'
		f'"auth token") {given} ;;\n'
		f'"auth status") {"exit 1" if token is None else "exit 0"} ;;\n'
		"*) exit 2 ;;\n"
		"esac\n",
		encoding="utf-8",
	)
	gh.chmod(0o755)
	if not os.environ.get("PATH", "").startswith(f"{machine}{os.pathsep}"):
		monkeypatch.setenv("PATH", f"{machine}{os.pathsep}{os.environ.get('PATH', '')}")


def _gh_asked(grove: Path) -> list[str]:
	asked = grove.parent / "machine" / "asked"
	return asked.read_text(encoding="utf-8").splitlines() if asked.is_file() else []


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
