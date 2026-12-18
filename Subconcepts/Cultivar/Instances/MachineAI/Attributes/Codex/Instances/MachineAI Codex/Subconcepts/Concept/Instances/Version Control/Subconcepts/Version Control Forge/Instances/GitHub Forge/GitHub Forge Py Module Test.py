import base64
from collections.abc import Callable
import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import github_forge_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A repository is on a `@Version Control Branch` that holds one commit another lacks. Its
# address is on GitHub, which git is told to find in a bare one on this `@Machine`. GitHub
# itself is a stand-in that answers each call from a list the test wrote, so no test
# reaches the network.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A repository's address is written in each form git takes for GitHub, and in none.
@pytest.mark.parametrize(
	("address", "found"),
	[
		("https://github.com/t/grove.git", ("t", "grove")),
		("https://someone@github.com/t/grove", ("t", "grove")),
		("git@github.com:t/grove.git", ("t", "grove")),
		("ssh://git@github.com/t/grove.git", ("t", "grove")),
		("https://gitlab.com/t/grove.git", None),
		("/srv/git/grove.git", None),
		("https://github.com/t", None),
		("", None),
	],
)
def test_an_address_on_github_gives_its_owner_and_its_name(
	address: str, found: tuple[str, str] | None
) -> None:
	assert github_forge_py_module.repository_at(address) == found


# A `@Version Control Branch` is pushed under another name, and one the remote holds with other commits is not.
def test_a_push_is_never_forced(grove: Path) -> None:
	github_forge_py_module.push(_opened(), refspecs=[f"HEAD:refs/heads/{_NAME}"])
	assert _head(_bare(grove), ref=f"refs/heads/{_NAME}") == _head(grove)
	with pytest.raises(github_forge_py_module.Refused):
		github_forge_py_module.push(_opened(), refspecs=[f"{_START}:refs/heads/{_NAME}"])
	assert _head(_bare(grove), ref=f"refs/heads/{_NAME}") == _head(grove)


# The `@Version Control Branch` on the remote moves on, and then parts from the one here.
def test_a_fetch_moves_a_version_control_branch_forward_and_never_back(grove: Path) -> None:
	bare = _bare(grove)
	moved_on = _git("commit-tree", f"{_START}^{{tree}}", "-p", _START, "-m", "moved on", root=bare).strip()
	_git("update-ref", f"refs/heads/{_BASE}", moved_on, root=bare)
	github_forge_py_module.fetch(_opened(), refspecs=[f"{_BASE}:{_BASE}"])
	assert _head(grove, ref=_BASE) == moved_on
	_git("update-ref", f"refs/heads/{_BASE}", _head(bare, ref=_START), root=bare)
	with pytest.raises(github_forge_py_module.Refused):
		github_forge_py_module.fetch(_opened(), refspecs=[f"{_BASE}:{_BASE}"])
	assert _head(grove, ref=_BASE) == moved_on


# No pull request is open for the `@Version Control Branch` yet.
def test_a_pull_request_is_opened_where_none_is(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/pulls", body=[])
	github.answer("POST", path="/pulls", status=201, body=_PULL_REQUEST)
	opened = github_forge_py_module.open_pull_request(
		_opened(), head=_NAME, base=_BASE, title="a title", body="a body"
	)
	assert opened == _OPENED
	assert f"head=t%3A{_NAME}" in github.asked[0]["url"] and f"base={_BASE}" in github.asked[0]["url"]
	assert json.loads(github.asked[1]["body"]) == {
		"title": "a title", "head": _NAME, "base": _BASE, "body": "a body"
	}


# A pull request is open for the `@Version Control Branch`, and another for one of another name.
def test_a_pull_request_already_open_is_used_and_brought_up_to_date(
	grove: Path, github: _GitHub
) -> None:
	other = {**_PULL_REQUEST, "number": 8, "head": {"ref": "another"}}
	github.answer("GET", path="/pulls", body=[other, _PULL_REQUEST])
	github.answer("PATCH", path="/pulls/7", body=_PULL_REQUEST)
	opened = github_forge_py_module.open_pull_request(
		_opened(), head=_NAME, base=_BASE, title="a newer title", body="a body"
	)
	assert opened == _OPENED
	assert json.loads(github.asked[1]["body"]) == {"title": "a newer title", "body": "a body"}


# A pull request is closed and opened again.
def test_a_reopened_pull_request_is_closed_first(grove: Path, github: _GitHub) -> None:
	github.answer("PATCH", path="/pulls/7", body=_PULL_REQUEST)
	github_forge_py_module.reopen(_opened(), pull_request=_OPENED)
	assert [json.loads(asked["body"]) for asked in github.asked] == [{"state": "closed"}, {"state": "open"}]


# Runs of another file, of another commit, and an older one, are also listed.
def test_the_newest_run_of_the_file_for_the_commit_is_the_one_read(
	grove: Path, github: _GitHub
) -> None:
	head = _head(grove)
	listed = [
		{**_run(head, status="completed", conclusion="failure"), "id": 40, "path": ".github/workflows/other.yml"},
		{**_run("c" * 40, status="completed", conclusion="failure"), "id": 41},
		{**_run(head, status="completed", conclusion="failure"), "id": 30},
		_run(head, status="completed", conclusion="success"),
	]
	github.answer("GET", path="/actions/runs", body={"workflow_runs": listed})
	run = github_forge_py_module.newest_run(_opened(), commit=head, event="push", file=_FILE)
	assert run == {
		"id": 31,
		"status": "completed",
		"conclusion": "success",
		"address": "https://github.com/t/grove/actions/runs/31",
	}
	assert "event=push" in github.asked[0]["url"] and f"head_sha={head}" in github.asked[0]["url"]


# No run was started for the commit.
def test_a_commit_with_no_run_has_none(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/actions/runs", body={"workflow_runs": []})
	assert (
		github_forge_py_module.newest_run(_opened(), commit=_head(grove), event="push", file=_FILE) is None
	)


# A run ended red in one of its steps.
def test_each_failed_step_is_named_with_the_lines_of_its_log(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/actions/runs/31/jobs", body={"jobs": [_JOB]})
	github.answer("GET", path="/actions/jobs/52/logs", status=302, headers={"Location": _LOG_ADDRESS})
	github.answer("GET", path=_LOG_ADDRESS, raw=_LOG.encode("utf-8"))
	(step,) = github_forge_py_module.failed_steps(_opened(), run_id=31)
	assert (step["job"], step["step"]) == ("gate", "Quality Gate")
	assert step["lines"][-1] == "##[error]Process completed with exit code 1."
	# The log's second address is sent no sign-in, which it refuses.
	assert all(_TOKEN not in value for value in github.asked[-1]["headers"].values())


# A repository has the settings already, takes them, or does not.
def test_settings_are_sent_only_where_they_differ_and_are_read_back(
	grove: Path, github: _GitHub
) -> None:
	github.answer("GET", path="", body={"one": True, "two": False})
	assert github_forge_py_module.give_settings(_opened(), settings={"one": True}) is False
	github.answer("PATCH", path="", body={"one": True, "two": True})
	assert github_forge_py_module.give_settings(_opened(), settings={"two": True}) is True
	with pytest.raises(github_forge_py_module.Refused, match="does not read as the settings"):
		github_forge_py_module.give_settings(_opened(), settings={"one": False})


# The token reads one thing and may not read the other.
def test_a_read_the_token_may_not_make_is_given_back_and_not_raised(
	grove: Path, github: _GitHub
) -> None:
	github.answer("GET", path="/pulls", body=[])
	github.answer(
		"GET",
		path="/actions/runs",
		status=403,
		body={"message": "Forbidden"},
		headers={"X-Accepted-GitHub-Permissions": "actions=read"},
	)
	assert github_forge_py_module.refused_read(_opened(), of="pull requests") is None
	refused = github_forge_py_module.refused_read(_opened(), of="check runs")
	assert refused is not None and refused.permission == "Actions at read"


# The remote is printed, as a traceback or a log would print it.
def test_the_token_is_left_out_of_the_remotes_printed_form(grove: Path) -> None:
	assert _TOKEN not in repr(_opened())


# Each git `@Command - Line` of the push is read, with the environment it ran in.
def test_the_token_reaches_git_by_its_environment_and_never_its_command_line(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	ran: list[dict] = []
	run = subprocess.run

	def noted(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
		ran.append({"args": args, "env": kwargs.get("env")})
		return run(args, **kwargs)

	remote = _opened()
	head = _head(grove)
	monkeypatch.setattr(github_forge_py_module.subprocess, "run", noted)
	github_forge_py_module.push(remote, refspecs=[f"{head}:refs/heads/{_NAME}"])
	(push,) = ran
	assert not any(_TOKEN in arg or _BASIC in arg for arg in push["args"])
	assert push["env"]["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
	assert push["env"]["GIT_CONFIG_VALUE_0"] == f"Authorization: Basic {_BASIC}"
	assert (push["env"]["GIT_CONFIG_KEY_1"], push["env"]["GIT_CONFIG_VALUE_1"]) == (
		"credential.helper",
		"",
	)
	assert push["env"]["GIT_TERMINAL_PROMPT"] == "0"


# The remote refuses the push, and its reason repeats the sign-in it was sent.
def test_a_push_git_refuses_gives_gits_reason_without_the_token(grove: Path) -> None:
	hook = _bare(grove) / "hooks" / "pre-receive"
	hook.parent.mkdir(exist_ok=True)
	hook.write_text(
		'#!/bin/sh\necho "no room for $GIT_CONFIG_VALUE_0 or ' + _TOKEN + '" >&2\nexit 1\n',
		encoding="utf-8",
	)
	hook.chmod(0o755)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.push(_opened(), refspecs=[f"{_head(grove)}:refs/heads/{_NAME}"])
	said = str(refusal.value)
	assert "no room for" in said
	assert _TOKEN not in said and _BASIC not in said


# A pull request is merged.
def test_a_merge_names_the_commit_it_expects_and_is_a_merge_commit(
	grove: Path, github: _GitHub
) -> None:
	github.answer("PUT", path="/pulls/7/merge", body={"merged": True, "sha": "b" * 40, "message": "ok"})
	merged = github_forge_py_module.merge(
		_opened(),
		pull_request=_OPENED,
		commit="a" * 40,
		title=_NAME,
		message=_SUMMARY,
	)
	assert merged == "b" * 40
	assert json.loads(github.asked[0]["body"]) == {
		"commit_title": _NAME,
		"commit_message": _SUMMARY,
		"sha": "a" * 40,
		"merge_method": "merge",
	}


# The `@Version Control Branch` holds another commit than the one the merge names.
def test_a_merge_github_refuses_gives_what_github_said(grove: Path, github: _GitHub) -> None:
	github.answer(
		"PUT",
		path="/pulls/7/merge",
		status=409,
		body={"message": "Head branch was modified. Review and try the merge again."},
	)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.merge(
			_opened(),
			pull_request=_OPENED,
			commit="a" * 40,
			title=_NAME,
			message=_SUMMARY,
		)
	assert "409" in str(refusal.value)
	assert "Head branch was modified" in str(refusal.value)


# GitHub answers a page that is no JSON, as a proxy in between would.
def test_an_answer_that_is_no_json_is_refused(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/compare", raw=b"<html>busy</html>")
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.behind_by(_opened(), base=_BASE, commit="a" * 40)
	assert "not JSON" in str(refusal.value)


# GitHub refuses a call, and its reason repeats the token it was sent.
def test_what_github_said_is_given_without_the_token(grove: Path, github: _GitHub) -> None:
	github.answer(
		"GET",
		path="/compare",
		status=403,
		body={"message": f"Resource not accessible by {_TOKEN}", "errors": [{"message": _BASIC}]},
	)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.behind_by(_opened(), base=_BASE, commit="a" * 40)
	said = str(refusal.value)
	assert said.startswith("GitHub answered 403: Resource not accessible by <token>")
	assert _TOKEN not in said and _BASIC not in said


# The `@Machine` is offline.
def test_a_github_that_cannot_be_reached_is_said_so(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	def offline(**_: object) -> None:
		raise OSError("Temporary failure in name resolution")

	monkeypatch.setattr(github_forge_py_module, "_send", offline)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.behind_by(_opened(), base=_BASE, commit="a" * 40)
	assert "could not be reached" in str(refusal.value)
	assert "name resolution" in str(refusal.value)


# A `@Version Control Branch` is read from the remote.
def test_the_commit_of_a_version_control_branch_is_read_from_its_ref(grove: Path, github: _GitHub) -> None:
	github.answer(
		"GET",
		path=f"/git/ref/heads/{_BASE}",
		body={"ref": f"refs/heads/{_BASE}", "object": {"sha": "a" * 40, "type": "commit"}},
	)
	remote = _opened()
	assert github_forge_py_module.version_control_branch_commit(remote, version_control_branch=_BASE) == "a" * 40


# GitHub answers with another ref, or with something that is no object id.
@pytest.mark.parametrize(
	"body",
	[
		lambda ref: {"ref": f"{ref}-2", "object": {"sha": "a" * 40}},
		lambda ref: {"ref": ref, "object": {"sha": "abc"}},
		lambda ref: {"ref": ref},
		lambda ref: [{"ref": ref, "object": {"sha": "a" * 40}}],
	],
)
def test_a_ref_in_a_shape_not_expected_is_refused(
	grove: Path, github: _GitHub, body: Callable[[str], object]
) -> None:
	github.answer("GET", path=f"/git/ref/heads/{_BASE}", body=body(f"refs/heads/{_BASE}"))
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.version_control_branch_commit(_opened(), version_control_branch=_BASE)
	assert "a shape that is not known here" in str(refusal.value)


# The remote holds more tags than GitHub lists in one answer.
def test_each_tag_is_listed_with_what_it_holds_across_every_page(
	grove: Path, github: _GitHub
) -> None:
	first = [
		{"ref": f"refs/tags/v{number}", "object": {"sha": f"{number:040x}", "type": "commit"}}
		for number in range(100)
	]
	second = [{"ref": "refs/tags/v100", "object": {"sha": "b" * 40, "type": "tag"}}]
	github.answer("GET", path="/git/matching-refs/tags/v", body=first)
	github.answer("GET", path="/git/matching-refs/tags/v", body=second)
	held = github_forge_py_module.tags(_opened(), prefix="v")
	assert len(held) == 101
	assert (held["v7"], held["v100"]) == (f"{7:040x}", "b" * 40)
	assert ["page=1" in github.asked[0]["url"], "page=2" in github.asked[1]["url"]] == [True, True]


# The remote holds no tag at all.
def test_a_remote_with_no_tag_lists_none(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/git/matching-refs/tags/v", body=[])
	assert github_forge_py_module.tags(_opened(), prefix="v") == {}


# A `@Version Control Branch` is moved forward on the remote.
def test_a_version_control_branch_is_moved_forward_and_never_forced(grove: Path, github: _GitHub) -> None:
	github.answer(
		"PATCH",
		path=f"/git/refs/heads/{_START}",
		body={"ref": f"refs/heads/{_START}", "object": {"sha": "a" * 40, "type": "commit"}},
	)
	github_forge_py_module.move_forward(
		_opened(), version_control_branch=_START, commit="a" * 40
	)
	assert json.loads(github.asked[0]["body"]) == {"sha": "a" * 40, "force": False}


# The move would take the `@Version Control Branch` back, which GitHub refuses without force.
def test_a_move_that_is_no_fast_forward_gives_what_github_said(
	grove: Path, github: _GitHub
) -> None:
	github.answer(
		"PATCH",
		path=f"/git/refs/heads/{_START}",
		status=422,
		body={"message": "Update is not a fast forward"},
	)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.move_forward(
			_opened(), version_control_branch=_START, commit="a" * 40
		)
	assert "GitHub answered 422: Update is not a fast forward" in str(refusal.value)


# GitHub answers the move with the `@Version Control Branch` at another commit.
def test_a_version_control_branch_that_is_not_where_it_was_moved_to_is_refused(
	grove: Path, github: _GitHub
) -> None:
	github.answer(
		"PATCH",
		path=f"/git/refs/heads/{_START}",
		body={"ref": f"refs/heads/{_START}", "object": {"sha": "b" * 40, "type": "commit"}},
	)
	with pytest.raises(github_forge_py_module.Refused):
		github_forge_py_module.move_forward(
			_opened(), version_control_branch=_START, commit="a" * 40
		)


# A tag is made on the remote.
def test_a_tag_is_made_at_the_commit_it_is_given(grove: Path, github: _GitHub) -> None:
	github.answer(
		"POST",
		path="/git/refs",
		status=201,
		body={"ref": "refs/tags/v1", "object": {"sha": "a" * 40, "type": "commit"}},
	)
	github_forge_py_module.make_tag(_opened(), name="v1", commit="a" * 40)
	assert json.loads(github.asked[0]["body"]) == {"ref": "refs/tags/v1", "sha": "a" * 40}


# The remote already holds a tag of that name.
def test_a_tag_the_remote_already_holds_is_refused(grove: Path, github: _GitHub) -> None:
	github.answer("POST", path="/git/refs", status=422, body={"message": "Reference already exists"})
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.make_tag(
			_opened(), name="v1", commit="a" * 40
		)
	assert "Reference already exists" in str(refusal.value)


# A tag on the remote is given its page.
def test_a_release_page_is_made_for_the_tag_it_is_given(grove: Path, github: _GitHub) -> None:
	address = "https://github.com/t/grove/releases/tag/v1"
	github.answer("POST", path="/releases", status=201, body={"html_url": address})
	made = github_forge_py_module.make_release_page(_opened(), tag="v1", title="v1: A title", text="What is new.")
	assert made == address
	assert json.loads(github.asked[0]["body"]) == {"tag_name": "v1", "name": "v1: A title", "body": "What is new."}


# GitHub is asked for a new `@Version Control Repository` on the token's account, as a `@Grove`
# with no remote asks.
def test_a_repository_is_made_private_on_the_tokens_own_account(grove: Path, github: _GitHub) -> None:
	github.answer("POST", path=_MAKE, status=201, body=_MADE)
	remote = github_forge_py_module.create_repository(name="field-notes", token=_TOKEN)
	assert (remote.owner, remote.repo) == ("someone", "field-notes")
	assert remote.address == "https://github.com/someone/field-notes.git"
	assert github.asked[0]["url"] == _MAKE
	assert json.loads(github.asked[0]["body"]) == {"name": "field-notes", "private": True}
	assert github.asked[0]["headers"]["Authorization"] == f"Bearer {_TOKEN}"
	assert _TOKEN not in repr(remote)


# The account already holds a `@Version Control Repository` of that name.
def test_a_name_the_account_holds_is_refused_as_taken_in_githubs_words(
	grove: Path, github: _GitHub
) -> None:
	github.answer(
		"POST",
		path=_MAKE,
		status=422,
		body={
			"message": "Repository creation failed.",
			"errors": [
				{
					"resource": "Repository",
					"code": "custom",
					"field": "name",
					"message": "name already exists on this account",
				}
			],
		},
		headers={"X-Accepted-GitHub-Permissions": "administration=write"},
	)
	with pytest.raises(github_forge_py_module.NameTaken) as refusal:
		github_forge_py_module.create_repository(name="field-notes", token=_TOKEN)
	assert "name already exists on this account" in str(refusal.value)
	# What the call held was refused, so the permission is no part of why.
	assert refusal.value.permission is None


# GitHub refuses the `@Version Control Repository` for another reason than its name.
def test_another_refusal_to_make_a_repository_is_not_taken_for_a_name_held(
	grove: Path, github: _GitHub
) -> None:
	github.answer(
		"POST",
		path=_MAKE,
		status=422,
		body={"message": "Validation Failed", "errors": [{"field": "name", "message": "is too long"}]},
	)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.create_repository(name="field-notes", token=_TOKEN)
	assert not isinstance(refusal.value, github_forge_py_module.NameTaken)


# GitHub answers that it made the `@Version Control Repository`, and that it is public.
def test_a_repository_github_did_not_make_private_is_said_to_be_left_as_it_is(
	grove: Path, github: _GitHub
) -> None:
	github.answer("POST", path=_MAKE, status=201, body={**_MADE, "private": False})
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.create_repository(name="field-notes", token=_TOKEN)
	assert "did not make it private" in str(refusal.value)
	assert "left as it is" in str(refusal.value)


# GitHub answers that it made the `@Version Control Repository`, and does not say whose it is.
def test_a_new_repository_answered_in_a_shape_not_expected_is_still_said_to_be_made(
	grove: Path, github: _GitHub
) -> None:
	github.answer("POST", path=_MAKE, status=201, body={"name": "field-notes"})
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.create_repository(name="field-notes", token=_TOKEN)
	assert "GitHub made a repository named `field-notes`" in str(refusal.value)


# A name is checked before GitHub is asked for it.
@pytest.mark.parametrize(
	("name", "kept"),
	[
		("field-notes", True),
		("Orchard_Notes.2", True),
		("a" * 100, True),
		("a" * 101, False),
		("", False),
		("two words", False),
		("notes.git", False),
		("..", False),
		("caf\u00e9", False),
	],
)
def test_a_repository_name_is_one_github_keeps_as_it_is_given(name: str, kept: bool) -> None:
	assert github_forge_py_module.is_repository_name(name) is kept


# The token may not make the call, and GitHub names what the call takes.
@pytest.mark.parametrize(
	("header", "named"),
	[
		("administration=write", "Administration at write"),
		("pull_requests=write,contents=read", "Pull requests at write and Contents at read"),
		("issues=write; pull_requests=write", "Issues at write, or Pull requests at write"),
		("something GitHub has not written before", "something GitHub has not written before"),
	],
)
def test_a_refusal_names_the_permission_github_asked_for(
	grove: Path, github: _GitHub, header: str, named: str
) -> None:
	github.answer(
		"GET",
		path="/compare",
		status=403,
		body={"message": "Resource not accessible by personal access token"},
		headers={"X-Accepted-GitHub-Permissions": header},
	)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.behind_by(_opened(), base=_BASE, commit="a" * 40)
	assert refusal.value.permission == named
	assert str(refusal.value).endswith(f"(GitHub names the permission this call takes: {named})")


# GitHub refuses a call and names no permission.
def test_a_refusal_with_no_permission_named_carries_none(grove: Path, github: _GitHub) -> None:
	github.answer("GET", path="/compare", status=403, body={"message": "Forbidden"})
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.behind_by(_opened(), base=_BASE, commit="a" * 40)
	assert refusal.value.permission is None
	assert str(refusal.value) == "GitHub answered 403: Forbidden"


# The remote holds each `@Version Control Branch` it was cloned with.
def test_each_ref_the_remote_holds_is_listed_with_its_commit(grove: Path) -> None:
	bare = _bare(grove)
	held = github_forge_py_module.remote_refs(_opened())
	assert held == {
		f"refs/heads/{version_control_branch}": _head(bare, ref=f"refs/heads/{version_control_branch}")
		for version_control_branch in (_START, _BASE, _WORK)
	}


# GitHub refuses a push that carries the file of a check, in the words it uses.
def test_a_push_refused_for_a_workflow_file_names_the_workflows_permission(grove: Path) -> None:
	hook = _bare(grove) / "hooks" / "pre-receive"
	hook.parent.mkdir(exist_ok=True)
	hook.write_text(
		"#!/bin/sh\necho 'refusing to allow a Personal Access Token to create or update "
		"workflow `.github/workflows/quality-gate.yml` without `workflow` scope' >&2\nexit 1\n",
		encoding="utf-8",
	)
	hook.chmod(0o755)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.push(_opened(), refspecs=[f"refs/heads/{_WORK}:refs/heads/{_WORK}"])
	assert refusal.value.permission == "Workflows at write"
	assert "takes Workflows at write" in str(refusal.value)


# GitHub is asked whether it offers `@GitHub Forge - Branch Protection`, on each kind of account.
@pytest.mark.parametrize(
	("status", "message", "answered"),
	[
		(200, None, {"offered": True, "said": None}),
		(404, "Branch not protected", {"offered": True, "said": None}),
		(
			403,
			"Upgrade to GitHub Pro or make this repository public to enable this feature.",
			{
				"offered": False,
				"said": "Upgrade to GitHub Pro or make this repository public to enable this feature.",
			},
		),
	],
)
def test_whether_github_offers_github_forge_branch_protection_is_read_and_nothing_is_set(
	grove: Path, github: _GitHub, status: int, message: str | None, answered: dict
) -> None:
	body = {"url": "https://api.github.com/x"} if message is None else {"message": message}
	github.answer("GET", path=f"/branches/{_BASE}/protection", status=status, body=body)
	remote = _opened()
	assert github_forge_py_module.read_github_forge_branch_protection(remote, version_control_branch=_BASE) == answered
	assert [asked["method"] for asked in github.asked] == ["GET"]


# The `@Version Control Branch` is not on the remote, or GitHub fails.
@pytest.mark.parametrize(("status", "message"), [(404, "Branch not found"), (500, "Server Error")])
def test_an_answer_that_says_nothing_of_github_forge_branch_protection_is_refused(
	grove: Path, github: _GitHub, status: int, message: str
) -> None:
	github.answer(
		"GET", path=f"/branches/{_BASE}/protection", status=status, body={"message": message}
	)
	with pytest.raises(github_forge_py_module.Refused) as refusal:
		github_forge_py_module.read_github_forge_branch_protection(
			_opened(), version_control_branch=_BASE
		)
	assert message in str(refusal.value)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# A redirect is answered to the caller, so the sign-in never rides to a second address.
def test_no_redirect_is_followed_for_the_caller() -> None:
	handler = github_forge_py_module._NoRedirect()
	assert handler.redirect_request(None, None, 302, "Found", {}, _LOG_ADDRESS) is None
	assert any(
		isinstance(held, github_forge_py_module._NoRedirect)
		for held in github_forge_py_module._OPENER.handlers
	)


# A step's times cannot be read, so its lines cannot be told from the job's others.
def test_a_step_with_no_times_is_given_the_end_of_the_whole_log(grove: Path) -> None:
	lines = github_forge_py_module._step_lines(
		_LOG.splitlines(), step={"name": "Quality Gate"}, remote=_opened()
	)
	assert lines[0] == "##[group]Run npm ci"
	assert lines[-1] == "Post job cleanup."


# The job's cleanup shares the second a failed step ended in.
def test_a_failed_step_s_lines_end_at_its_error_and_leave_the_cleanup_out(grove: Path) -> None:
	log = [
		"2026-11-24T18:00:05.1000000Z ##[group]Run python py_entry.py quality_gate_py_script",
		"2026-11-24T18:00:07.0000000Z FAIL Pytest",
		"2026-11-24T18:00:07.2000000Z ##[error]Process completed with exit code 1.",
		"2026-11-24T18:00:07.5000000Z Post job cleanup.",
		"2026-11-24T18:00:07.6000000Z Cleaning up orphan processes",
	]
	lines = github_forge_py_module._step_lines(
		log,
		step={
			"name": "Quality Gate",
			"started_at": "2026-11-24T18:00:05Z",
			"completed_at": "2026-11-24T18:00:07Z",
		},
		remote=_opened(),
	)
	assert lines == [
		"##[group]Run python py_entry.py quality_gate_py_script",
		"FAIL Pytest",
		"##[error]Process completed with exit code 1.",
	]


# A log runs longer than what a report should carry.
def test_a_long_log_is_cut_to_its_last_lines(grove: Path) -> None:
	log = [f"2026-11-24T18:00:05.0000000Z line {index}" for index in range(500)]
	lines = github_forge_py_module._step_lines(
		log, step=None, remote=_opened()
	)
	assert len(lines) == 80
	assert lines[-1] == "line 499"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "github_pat_STANDIN0123456789"
_BASIC = base64.b64encode(f"x-access-token:{_TOKEN}".encode()).decode()
# The `@Version Control Branch` the repository starts on, the one a pull request goes into, and the one that is open.
_START = "book"
_BASE = "shelf"
_WORK = "page"
_NAME = "two-letters"
_FILE = ".github/workflows/quality-gate.yml"
_PULL_REQUEST = {
	"number": 7,
	"html_url": "https://github.com/t/grove/pull/7",
	"state": "open",
	"title": _NAME,
	"body": "a body",
	"head": {"ref": _NAME},
}
_OPENED = {"number": 7, "address": "https://github.com/t/grove/pull/7"}
_SUMMARY = "Adds a and b.\n\nEach is one letter long."
_MAKE = "https://api.github.com/user/repos"
_MADE = {
	"name": "field-notes",
	"owner": {"login": "someone"},
	"private": True,
	"html_url": "https://github.com/someone/field-notes",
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


def _opened() -> github_forge_py_module.Remote:
	return github_forge_py_module.Remote(owner="t", repo="grove", _token=_TOKEN)


def _run(head: str, *, status: str, conclusion: str | None = None) -> dict:
	return {
		"id": 31,
		"status": status,
		"conclusion": conclusion,
		"head_sha": head,
		"path": ".github/workflows/quality-gate.yml",
		"html_url": "https://github.com/t/grove/actions/runs/31",
	}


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
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "-b", _START, root=root)
	_commit(root, rel="first.txt", text="first")
	_git("branch", _BASE, root=root)
	_git("switch", "-q", "-c", _WORK, root=root)
	_git("clone", "-q", "--bare", str(root), str(tmp_path / "remote.git"), root=root)
	_git("remote", "add", "origin", "https://github.com/t/grove.git", root=root)
	# GitHub's address is found on this `@Machine`, so a push and a fetch run
	# whole and reach nothing.
	_git(
		"config", f"url.{tmp_path / 'remote'}.insteadOf", "https://github.com/t/grove", root=root
	)
	_commit(root, rel="a.txt", text="a")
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
