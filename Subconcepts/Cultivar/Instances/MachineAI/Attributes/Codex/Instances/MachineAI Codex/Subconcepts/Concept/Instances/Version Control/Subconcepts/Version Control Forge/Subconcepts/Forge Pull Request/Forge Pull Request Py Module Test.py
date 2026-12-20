import json
from unittest.mock import Mock

import pytest

import forge_pull_request_py_module
import github_forge_py_module
from version_control_forge_py_module import Refused, Remote


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The author asks to merge the commit that passed the check. The
# repository may already hold a request for this same work.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# No pull request is open for the `@Version Control Branch` yet.
def test_a_pull_request_is_opened_where_none_is(github: Mock) -> None:
	github.side_effect = [_answer([]), _answer(_PULL_REQUEST, status=201)]
	opened = forge_pull_request_py_module.open_pull_request(
		_opened(), head=_NAME, base=_BASE, title="a title", body="a body"
	)
	assert opened == _OPENED
	query = github.call_args_list[0].kwargs["url"]
	assert f"head=t%3A{_NAME}" in query and f"base={_BASE}" in query
	assert json.loads(github.call_args_list[1].kwargs["body"]) == {
		"title": "a title", "head": _NAME, "base": _BASE, "body": "a body"
	}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A pull request is open for the `@Version Control Branch`, and another for one of another name.
def test_a_pull_request_already_open_is_used_and_brought_up_to_date(github: Mock) -> None:
	other = {**_PULL_REQUEST, "number": 8, "head": {"ref": "another"}}
	github.side_effect = [_answer([other, _PULL_REQUEST]), _answer(_PULL_REQUEST)]
	opened = forge_pull_request_py_module.open_pull_request(
		_opened(), head=_NAME, base=_BASE, title="a newer title", body="a body"
	)
	assert opened == _OPENED
	assert json.loads(github.call_args_list[1].kwargs["body"]) == {"title": "a newer title", "body": "a body"}


# A pull request is closed and opened again.
def test_a_reopened_pull_request_is_closed_first(github: Mock) -> None:
	github.return_value = _answer(_PULL_REQUEST)
	forge_pull_request_py_module.retry_checks(_opened(), pull_request=_OPENED)
	assert [json.loads(call.kwargs["body"]) for call in github.call_args_list] == [{"state": "closed"}, {"state": "open"}]


# A pull request is merged.
def test_a_merge_names_the_commit_it_expects_and_is_a_merge_commit(github: Mock) -> None:
	github.return_value = _answer({"merged": True, "sha": "b" * 40, "message": "ok"})
	merged = forge_pull_request_py_module.merge(
		_opened(),
		pull_request=_OPENED,
		commit="a" * 40,
		title=_NAME,
		message=_SUMMARY,
	)
	assert merged == "b" * 40
	assert json.loads(github.call_args_list[0].kwargs["body"]) == {
		"commit_title": f"{_NAME} (#7)",
		"commit_message": _SUMMARY,
		"sha": "a" * 40,
		"merge_method": "merge",
	}


# The `@Version Control Branch` holds another commit than the one the merge names.
def test_a_merge_github_refuses_gives_what_github_said(github: Mock) -> None:
	github.return_value = _answer(
		status=409,
		body={"message": "Head branch was modified. Review and try the merge again."},
	)
	with pytest.raises(Refused) as refusal:
		forge_pull_request_py_module.merge(
			_opened(),
			pull_request=_OPENED,
			commit="a" * 40,
			title=_NAME,
			message=_SUMMARY,
		)
	assert "409" in str(refusal.value)
	assert "Head branch was modified" in str(refusal.value)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Opening and updating a proposal cover the reply parser.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The proposal has no rules specific to one caller.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "secret"
_BASE = "shelf"
_NAME = "two-letters"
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


def _opened() -> Remote:
	return github_forge_py_module.remote(owner="t", repo="grove", token=_TOKEN)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Mock:
	send = Mock()
	monkeypatch.setattr(github_forge_py_module, "_send", send)
	return send


def _answer(body: object, *, status: int = 200) -> github_forge_py_module.Answer:
	return github_forge_py_module.Answer(status=status, headers={}, body=json.dumps(body).encode())
