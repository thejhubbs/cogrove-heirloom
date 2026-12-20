import base64
import json

import pytest

import github_forge_py_module
from version_control_forge_py_module import Refused, Remote


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# One signed-in caller gets a reply from the host or an explanation
# of why the request failed. The replies here stay on this machine.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The replies are supplied by the tests.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# GitHub answers a page that is no JSON, as a proxy in between would.
def test_an_answer_that_is_no_json_is_refused(github: _GitHub) -> None:
	github.answer("GET", path="/pulls", raw=b"<html>busy</html>")
	with pytest.raises(Refused) as refusal:
		github_forge_py_module.api(_opened(), method="GET", path="/pulls")
	assert "not JSON" in str(refusal.value)


# GitHub refuses a call, and its reason repeats the token it was sent.
def test_what_github_said_is_given_without_the_token(github: _GitHub) -> None:
	github.answer(
		"GET",
		path="/pulls",
		status=403,
		body={"message": f"Resource not accessible by {_TOKEN}", "errors": [{"message": _BASIC}]},
	)
	with pytest.raises(Refused) as refusal:
		github_forge_py_module.api(_opened(), method="GET", path="/pulls")
	said = str(refusal.value)
	assert said.startswith("GitHub answered 403: Resource not accessible by <token>")
	assert _TOKEN not in said and _BASIC not in said


# The `@Machine` is offline.
def test_a_github_that_cannot_be_reached_is_said_so(
	monkeypatch: pytest.MonkeyPatch
) -> None:
	def offline(**_: object) -> None:
		raise OSError("Temporary failure in name resolution")

	monkeypatch.setattr(github_forge_py_module, "_send", offline)
	with pytest.raises(Refused) as refusal:
		github_forge_py_module.api(_opened(), method="GET", path="/pulls")
	assert "could not be reached" in str(refusal.value)
	assert "name resolution" in str(refusal.value)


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
	github: _GitHub, header: str, named: str
) -> None:
	github.answer(
		"GET",
		path="/pulls",
		status=403,
		body={"message": "Resource not accessible by personal access token"},
		headers={"X-Accepted-GitHub-Permissions": header},
	)
	with pytest.raises(Refused) as refusal:
		github_forge_py_module.api(_opened(), method="GET", path="/pulls")
	assert refusal.value.permission == named
	assert str(refusal.value).endswith(f"(GitHub names the permission this call takes: {named})")


# GitHub refuses a call and names no permission.
def test_a_refusal_with_no_permission_named_carries_none(github: _GitHub) -> None:
	github.answer("GET", path="/pulls", status=403, body={"message": "Forbidden"})
	with pytest.raises(Refused) as refusal:
		github_forge_py_module.api(_opened(), method="GET", path="/pulls")
	assert refusal.value.permission is None
	assert str(refusal.value) == "GitHub answered 403: Forbidden"


# The repository was renamed on the host, and this machine still has its old address.
@pytest.mark.parametrize(("method", "status"), [("GET", 301), ("POST", 307)])
def test_a_repository_that_moved_asks_for_its_new_address(github: _GitHub, method: str, status: int) -> None:
	github.answer(method, path="/pulls", status=status, body={"message": "Moved Permanently"})
	with pytest.raises(Refused) as refusal:
		github_forge_py_module.api(_opened(), method=method, path="/pulls")
	said = str(refusal.value)
	assert "has moved" in said and "new address" in said
	assert _TOKEN not in said


# An error can contain a second sign-in besides the one sent on the call.
def test_a_password_that_holds_an_at_sign_is_kept_out_of_the_report() -> None:
	detail = "refused https://owner:pa@ss@other.invalid/project.git"
	assert github_forge_py_module.brief(detail, remote=_opened()) == "refused https://other.invalid/project.git"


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


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The client handles the same requests for all features.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "github_pat_STANDIN0123456789"
_BASIC = base64.b64encode(f"x-access-token:{_TOKEN}".encode()).decode()
_LOG_ADDRESS = "https://logs.example.invalid/job/52?sig=abc"


def _opened() -> Remote:
	return github_forge_py_module.remote(owner="t", repo="grove", token=_TOKEN)


class _GitHub:
	# Each call is answered from the list written for its method and path, in
	# order, and the last answer of a list is given again from then on.
	def __init__(self) -> None:
		self.asked: list[dict] = []
		self.answers: dict[tuple[str, str], list[github_forge_py_module.Answer]] = {}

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
		answer = github_forge_py_module.Answer(
			status=status,
			headers={key.lower(): value for key, value in (headers or {}).items()},
			body=raw if raw is not None else json.dumps(body).encode("utf-8"),
		)
		self.answers.setdefault((method, path), []).append(answer)

	def send(
		self, *, method: str, url: str, headers: dict[str, str], body: bytes | None, limit: int
	) -> github_forge_py_module.Answer:
		self.asked.append({"method": method, "url": url, "headers": headers, "body": body})
		path = url.removeprefix("https://api.github.com/repos/t/grove").partition("?")[0]
		listed = self.answers.get((method, url)) or self.answers[(method, path)]
		return listed.pop(0) if len(listed) > 1 else listed[0]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
	def reached(**_: object) -> None:
		raise AssertionError("a test reached for the network")

	monkeypatch.setattr(github_forge_py_module, "_send", reached)


@pytest.fixture
def github(no_network: None, monkeypatch: pytest.MonkeyPatch) -> _GitHub:
	stand_in = _GitHub()
	monkeypatch.setattr(github_forge_py_module, "_send", stand_in.send)
	return stand_in
