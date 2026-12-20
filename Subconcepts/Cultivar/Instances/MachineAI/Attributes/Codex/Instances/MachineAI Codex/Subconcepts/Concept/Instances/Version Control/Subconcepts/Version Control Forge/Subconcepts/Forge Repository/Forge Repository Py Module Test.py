import json
from unittest.mock import Mock

import pytest

import forge_authentication_py_module
import forge_repository_py_module
import github_forge_py_module
from version_control_forge_py_module import NameTaken, Refused, Remote


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# An account is making its first private repository for this project.
# Each reply describes what the host actually made or refused.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# GitHub is asked for a new `@Version Control Repository` on the token's account, as a `@Grove`
# with no remote asks.
def test_a_repository_is_made_private_on_the_tokens_own_account(github: Mock) -> None:
	github.return_value = _answer(status=201, body=_MADE)
	remote = forge_repository_py_module.create_repository(name="field-notes")
	assert (remote.owner, remote.repo) == ("someone", "field-notes")
	assert remote.address == "https://github.com/someone/field-notes.git"
	assert github.call_args.kwargs["url"] == _MAKE
	assert json.loads(github.call_args.kwargs["body"]) == {"name": "field-notes", "private": True}
	assert github.call_args.kwargs["headers"]["Authorization"] == f"Bearer {_TOKEN}"
	assert _TOKEN not in repr(remote)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The account already holds a `@Version Control Repository` of that name.
def test_a_name_the_account_holds_is_refused_as_taken_in_githubs_words(github: Mock) -> None:
	github.return_value = _answer(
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
	with pytest.raises(NameTaken) as refusal:
		forge_repository_py_module.create_repository(name="field-notes")
	assert "name already exists on this account" in str(refusal.value)
	# What the call held was refused, so the permission is no part of why.
	assert refusal.value.permission is None


# GitHub refuses the `@Version Control Repository` for another reason than its name.
def test_another_refusal_to_make_a_repository_is_not_taken_for_a_name_held(github: Mock) -> None:
	github.return_value = _answer(
		status=422,
		body={"message": "Validation Failed", "errors": [{"field": "name", "message": "is too long"}]},
	)
	with pytest.raises(Refused) as refusal:
		forge_repository_py_module.create_repository(name="field-notes")
	assert not isinstance(refusal.value, NameTaken)


# GitHub answers that it made the `@Version Control Repository`, and that it is public.
def test_a_repository_github_did_not_make_private_is_said_to_be_left_as_it_is(github: Mock) -> None:
	github.return_value = _answer(status=201, body={**_MADE, "private": False})
	with pytest.raises(Refused) as refusal:
		forge_repository_py_module.create_repository(name="field-notes")
	assert "did not make it private" in str(refusal.value)
	assert "left as it is" in str(refusal.value)


# The account reports a different name. The caller must never push to it.
def test_a_different_name_is_not_returned_as_the_requested_repository(github: Mock) -> None:
	github.return_value = _answer(status=201, body={**_MADE, "name": "other-notes"})
	with pytest.raises(Refused) as refusal:
		forge_repository_py_module.create_repository(name="field-notes")
	assert "someone/other-notes" in str(refusal.value)
	assert "field-notes" in str(refusal.value)
	assert "Nothing was pushed" in str(refusal.value)
	assert github.call_count == 1


# GitHub answers that it made the `@Version Control Repository`, and does not say whose it is.
def test_a_new_repository_answered_in_a_shape_not_expected_is_still_said_to_be_made(github: Mock) -> None:
	github.return_value = _answer(status=201, body={"name": "field-notes"})
	with pytest.raises(Refused) as refusal:
		forge_repository_py_module.create_repository(name="field-notes")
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
		("notes\n", False),
		("notes.git", False),
		("..", False),
		("caf\u00e9", False),
	],
)
def test_a_repository_name_is_one_github_keeps_as_it_is_given(name: str, kept: bool) -> None:
	assert (forge_repository_py_module.name_problem(name) is None) is kept


def test_merge_settings_preserve_lineage_and_are_verified(monkeypatch: pytest.MonkeyPatch) -> None:
	settings = {
		"allow_merge_commit": True, "allow_rebase_merge": False,
		"allow_squash_merge": False, "delete_branch_on_merge": True,
	}
	api = Mock(side_effect=[settings, {}, settings, {}, {}])
	monkeypatch.setattr(github_forge_py_module, "api", api)
	assert not forge_repository_py_module.configure_merges(_opened(), delete_branch=True)
	assert api.call_count == 1
	assert forge_repository_py_module.configure_merges(_opened(), delete_branch=True)
	assert api.call_args.kwargs["body"] == settings
	with pytest.raises(Refused, match="does not read as the settings"):
		forge_repository_py_module.configure_merges(_opened(), delete_branch=True)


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
def test_checking_for_branch_protection_sets_nothing(
	github: Mock, status: int, message: str | None, answered: dict
) -> None:
	body = {"url": "https://api.github.com/x"} if message is None else {"message": message}
	github.return_value = _answer(status=status, body=body)
	remote = _opened()
	assert forge_repository_py_module.branch_protection(remote, version_control_branch=_BASE) == answered
	assert [call.kwargs["method"] for call in github.call_args_list] == ["GET"]


# The `@Version Control Branch` is not on the remote, or GitHub fails.
@pytest.mark.parametrize(("status", "message"), [(404, "Branch not found"), (500, "Server Error")])
def test_a_missing_branch_or_failed_read_is_not_an_answer_about_protection(
	github: Mock, status: int, message: str
) -> None:
	github.return_value = _answer(status=status, body={"message": message})
	with pytest.raises(Refused) as refusal:
		forge_repository_py_module.branch_protection(
			_opened(), version_control_branch=_BASE
		)
	assert message in str(refusal.value)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The creation and settings tests cover both internal checks.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The same repository settings serve each caller.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "stand-in"
_BASE = "shelf"
_MAKE = "https://api.github.com/user/repos"
_MADE = {
	"name": "field-notes",
	"owner": {"login": "someone"},
	"private": True,
	"html_url": "https://github.com/someone/field-notes",
}


def _opened() -> Remote:
	return github_forge_py_module.remote(owner="t", repo="grove", token=_TOKEN)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Mock:
	monkeypatch.setattr(forge_authentication_py_module, "read_token", lambda: _TOKEN)
	send = Mock()
	monkeypatch.setattr(github_forge_py_module, "_send", send)
	return send


def _answer(*, status: int, body: object, headers: dict | None = None) -> github_forge_py_module.Answer:
	return github_forge_py_module.Answer(
		status=status, headers={key.lower(): value for key, value in (headers or {}).items()},
		body=json.dumps(body).encode(),
	)
