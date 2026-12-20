from pathlib import Path
from unittest.mock import Mock

import pytest

import forge_authentication_py_module
import github_forge_py_module
from version_control_forge_py_module import Refused, SignInRequired, UnsupportedHost


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The host of a repository is checked before asking the login on this
# machine for access. A stand-in answers for that login.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Each address can be recognized on its own.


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
		("https://github.com/t/..", None),
		("https://github.com/t/.", None),
		("", None),
	],
)
def test_an_address_on_github_gives_its_owner_and_its_name(
	address: str, found: tuple[str, str] | None
) -> None:
	assert forge_authentication_py_module.repository_at(address) == found


def test_another_host_is_refused_before_reading_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(forge_authentication_py_module, "read_token", lambda: pytest.fail("asked for a token"))
	with pytest.raises(UnsupportedHost):
		forge_authentication_py_module.open_remote("https://other.invalid/t/grove.git")


def test_access_is_for_the_recognized_repository_and_keeps_its_secret_out_of_reports(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	login = tmp_path / "gh"
	login.write_text('#!/bin/sh\nprintf "stand-in\\n"\n', encoding="utf-8")
	login.chmod(0o755)
	monkeypatch.setenv("PATH", str(tmp_path))
	assert forge_authentication_py_module.signed_in()
	remote = forge_authentication_py_module.open_remote("git@github.com:t/grove.git")
	assert remote.address == "https://github.com/t/grove.git"
	assert remote.access.password == "stand-in"
	assert "stand-in" not in repr(remote) and "stand-in" not in repr(remote.access)
	login.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
	assert not forge_authentication_py_module.signed_in()
	with pytest.raises(SignInRequired):
		forge_authentication_py_module.open_remote(remote.address)


# A missing or unusable login gives the user a way to sign in.
@pytest.mark.parametrize("answer", [None, "", "two words", "two\nlines"])
def test_an_unavailable_login_never_reaches_the_host(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str | None
) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	if answer is not None:
		login = tmp_path / "gh"
		login.write_text(f"#!/bin/sh\nprintf '%s' '{answer}'\n", encoding="utf-8")
		login.chmod(0o755)
	with pytest.raises(SignInRequired, match="gh auth login --scopes workflow") as refusal:
		forge_authentication_py_module.open_remote("https://github.com/t/grove.git")
	if answer is None:
		assert "install it" in str(refusal.value)
		assert not forge_authentication_py_module.signed_in()


# The login on this machine also holds a token for another host.
def test_sign_in_and_reads_use_the_same_host(monkeypatch: pytest.MonkeyPatch) -> None:
	login = Mock(return_value=Mock(stdout="private\n", returncode=0))
	monkeypatch.setattr(forge_authentication_py_module, "_gh", login)
	assert forge_authentication_py_module.signed_in()
	assert login.call_args.args == ("auth", "status", "--hostname", "github.com")
	remote = forge_authentication_py_module.open_remote("git@github.com:t/grove.git")
	assert login.call_args.args == ("auth", "token", "--hostname", "github.com")
	send = Mock(return_value=github_forge_py_module.Answer(status=200, headers={}, body=b"[]"))
	monkeypatch.setattr(github_forge_py_module, "_send", send)
	assert forge_authentication_py_module.refused_read(remote, of="pull requests") is None
	assert send.call_args.kwargs["headers"]["Authorization"] == "Bearer private"
	assert send.call_args.kwargs["url"].startswith("https://api.github.com/repos/t/grove/pulls?")


def test_a_refused_read_says_which_permission_was_missing(monkeypatch: pytest.MonkeyPatch) -> None:
	remote = github_forge_py_module.remote(owner="t", repo="grove", token="secret")

	def answer(*args: object, path: str, **kwargs: object) -> list:
		if path.startswith("/pulls"):
			return []
		raise Refused("no access", permission="Actions at read")

	monkeypatch.setattr(github_forge_py_module, "api", answer)
	assert forge_authentication_py_module.refused_read(remote, of="pull requests") is None
	refused = forge_authentication_py_module.refused_read(remote, of="check runs")
	assert refused is not None and refused.permission == "Actions at read"


def test_a_workflow_file_that_cannot_be_pushed_names_the_missing_access() -> None:
	reason = "refusing to allow a Personal Access Token to create or update workflow"
	refusal = forge_authentication_py_module.transfer_refusal(reason)
	assert refusal.permission == "Workflows at write"
	assert "takes Workflows at write" in str(refusal)
	assert forge_authentication_py_module.transfer_refusal("not permitted").permission is None


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The sign-in tests exercise the command through the public calls.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The same sign-in serves each caller.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# Each test supplies its own login and replies.
