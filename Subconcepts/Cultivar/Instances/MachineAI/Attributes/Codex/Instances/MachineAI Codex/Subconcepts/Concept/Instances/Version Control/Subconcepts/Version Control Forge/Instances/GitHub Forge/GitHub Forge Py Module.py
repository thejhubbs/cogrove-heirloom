import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from version_control_forge_py_module import Refused, Remote
import version_control_remote_py_module


HOST = "github.com"
_API = "https://api.github.com"
# A generic name, so GitHub learns nothing of who calls from it.
_USER_AGENT = "github-forge/1.0"

_CALL_SECONDS = 30
_ANSWER_LIMIT = 4 * 1024 * 1024
_LOG_LIMIT = 32 * 1024 * 1024
_SAID_LIMIT = 500

# GitHub names the permission a call takes in this header of its answer.
_PERMISSION_HEADER = "x-accepted-github-permissions"
# The answers GitHub gives a token that may not make the call. Any other
# refusal is of what the call held, and the permission is no part of why.
_PERMISSION_STATUSES = (401, 403, 404)
# The answers GitHub gives at the old address of a repository that was renamed
# or handed to another account.
_MOVED_STATUSES = (301, 302, 307, 308)
_PERMISSION = re.compile(r"^([a-z][a-z_]*)=([a-z]+)$")


def remote(*, owner: str, repo: str, token: str) -> Remote:
	access = version_control_remote_py_module.Access(
		address=f"https://{HOST}/{owner}/{repo}.git", username="x-access-token", password=token
	)
	return Remote(owner=owner, repo=repo, access=access)


def scrubbed(text: str, *, remote: Remote) -> str:
	return version_control_remote_py_module.without_sign_in(text, access=remote.access)


def brief(text: str, *, remote: Remote) -> str:
	return " ".join(scrubbed(text, remote=remote).split())[:_SAID_LIMIT]


def job_log(remote: Remote, *, job_id: int) -> tuple[list[str], str | None]:
	# The log's address answers with a second address. The second one
	# refuses a request that carries a sign-in, so it is sent none.
	try:
		first = _ask(
			remote,
			method="GET",
			url=f"{_API}/repos/{remote.owner}/{remote.repo}/actions/jobs/{job_id}/logs",
			headers=_signed(remote),
		)
		location = first.headers.get("location", "")
		if first.status not in (301, 302, 303, 307, 308) or not location.startswith("https://"):
			return [], f"GitHub gave no address for the log: it answered {first.status}"
		second = _ask(
			remote,
			method="GET",
			url=location,
			headers={"User-Agent": _USER_AGENT},
			limit=_LOG_LIMIT,
		)
	except Refused as exc:
		return [], f"The log could not be read: {exc}"
	if second.status != 200:
		return [], f"The log could not be read: its address answered {second.status}"
	return second.body.decode("utf-8", errors="replace").splitlines(), None


# ---------------------------------------------------------------------------
# GitHub's API
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Answer:
	status: int
	headers: dict[str, str]
	body: bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
	# A redirect is never followed for the caller: urllib would carry the
	# sign-in on to the second address.
	def redirect_request(self, req, fp, code, msg, headers, newurl) -> None:
		return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _send(
	*, method: str, url: str, headers: dict[str, str], body: bytes | None, limit: int
) -> Answer:
	request = urllib.request.Request(url, data=body, method=method, headers=headers)
	try:
		with _OPENER.open(request, timeout=_CALL_SECONDS) as response:
			return Answer(
				status=response.status,
				headers=_lowered(response.headers),
				body=response.read(limit),
			)
	except urllib.error.HTTPError as exc:
		with exc:
			return Answer(status=exc.code, headers=_lowered(exc.headers), body=exc.read(limit))


def _lowered(headers: object) -> dict[str, str]:
	return {key.lower(): value for key, value in headers.items()}


def _ask(
	remote: Remote,
	*,
	method: str,
	url: str,
	headers: dict[str, str],
	body: bytes | None = None,
	limit: int = _ANSWER_LIMIT,
) -> Answer:
	try:
		return _send(method=method, url=url, headers=headers, body=body, limit=limit)
	except (OSError, http.client.HTTPException) as exc:
		said = brief(str(getattr(exc, "reason", "") or exc) or type(exc).__name__, remote=remote)
		raise Refused(f"GitHub could not be reached: {said}") from None


def _signed(remote: Remote) -> dict[str, str]:
	return {
		"Authorization": f"Bearer {remote.access.password}",
		"Accept": "application/vnd.github+json",
		"X-GitHub-Api-Version": "2022-11-28",
		"User-Agent": _USER_AGENT,
	}


def api(
	remote: Remote,
	*,
	method: str,
	path: str,
	body: dict | None = None,
	expect: tuple[int, ...] = (200,),
) -> object:
	answer, parsed = call(remote, method=method, path=path, body=body)
	if answer.status not in expect:
		raise refusal(answer, parsed=parsed, remote=remote)
	if parsed is None:
		raise unknown(f"its answer to {method} is not JSON")
	return parsed


def call(
	remote: Remote,
	*,
	method: str,
	path: str,
	body: dict | None = None,
	account: bool = False,
) -> tuple[Answer, object]:
	# Some requests are about the account that owns the token, as the one for a new repository is.
	headers = _signed(remote)
	if body is not None:
		headers["Content-Type"] = "application/json"
	under = _API if account else f"{_API}/repos/{remote.owner}/{remote.repo}"
	answer = _ask(
		remote,
		method=method,
		url=f"{under}{path}",
		headers=headers,
		body=None if body is None else json.dumps(body).encode("utf-8"),
	)
	try:
		parsed = json.loads(answer.body.decode("utf-8"))
	except ValueError:
		parsed = None
	return answer, parsed


def refusal(
	answer: Answer, *, parsed: object, remote: Remote, kind: type[Refused] = Refused
) -> Refused:
	said = f"GitHub answered {answer.status}: {github_said(parsed, remote=remote)}"
	if answer.status in _MOVED_STATUSES:
		return kind(f"{said}. The repository has moved, and each remote that names it needs its new address")
	permission = _permission(answer, remote=remote)
	if permission is None:
		return kind(said)
	return kind(
		f"{said} (GitHub names the permission this call takes: {permission})",
		permission=permission,
	)


def _permission(answer: Answer, *, remote: Remote) -> str | None:
	# The header reads as `contents=write`, with a comma between permissions
	# a call takes together and a semicolon between sets that each do. It is
	# given in plain words, or as GitHub wrote it where it reads otherwise.
	header = answer.headers.get(_PERMISSION_HEADER, "").strip()
	if not header or answer.status not in _PERMISSION_STATUSES:
		return None
	sets = []
	for alternative in header.split(";"):
		named = []
		for permission in alternative.split(","):
			match = _PERMISSION.match(permission.strip())
			if match is None:
				return brief(header, remote=remote)
			named.append(f"{match[1].replace('_', ' ').capitalize()} at {match[2]}")
		sets.append(" and ".join(named))
	return ", or ".join(sets)


def github_said(parsed: object, *, remote: Remote) -> str:
	if not isinstance(parsed, dict) or not isinstance(parsed.get("message"), str):
		return "it gave no reason"
	said = [parsed["message"]]
	errors = parsed.get("errors")
	for error in errors if isinstance(errors, list) else []:
		if isinstance(error, dict) and isinstance(error.get("message"), str):
			said.append(error["message"])
		elif isinstance(error, str):
			said.append(error)
	return brief(" ".join(said), remote=remote)


def value(
	answer: object, *, key: str, kind: type | tuple[type, ...], what: str
) -> object:
	value = answer.get(key) if isinstance(answer, dict) else None
	# A bool is an int to Python, and never a count or an id from GitHub.
	if (
		not isinstance(answer, dict)
		or key not in answer
		or not isinstance(value, kind)
		or (isinstance(value, bool) and kind is not bool)
	):
		raise unknown(f"{what} has no `{key}` of the kind expected")
	return value


def unknown(said: str) -> Refused:
	return Refused(f"GitHub answered in a shape that is not known here: {said}")
