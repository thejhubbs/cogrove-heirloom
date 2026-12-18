import base64
import http.client
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import py_bootstrap


HOST = "github.com"
_API = "https://api.github.com"
# A generic name, so GitHub learns nothing of who calls from it.
_USER_AGENT = "github-forge/1.0"

_CALL_SECONDS = 30
_ANSWER_LIMIT = 4 * 1024 * 1024
_LOG_LIMIT = 32 * 1024 * 1024
_SAID_LIMIT = 500

_LOG_LINES = 80
# GitHub's own mark for where a failed step ended.
_ERROR_MARK = "##[error]"
_LOG_LINE_LIMIT = 400

_ADDRESS = re.compile(
	r"^(?:https://(?:[^/@\s]+@)?github\.com/|git@github\.com:|ssh://git@github\.com(?::\d+)?/)"
	r"(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?$",
	re.IGNORECASE,
)
_SIGN_IN = re.compile(r"://[^/@\s]+@")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_STAMP = re.compile(r"^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z) ?")
_PASSED = (None, "success", "skipped")
# A name GitHub keeps as it is given. It rewrites any other character.
_REPOSITORY_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
# Each thing a token may or may not read, with the call that reads it.
_READS = {
	"pull requests": "/pulls?state=open&per_page=1",
	"check runs": "/actions/runs?per_page=1",
}
# GitHub names the permission a call takes in this header of its answer.
_PERMISSION_HEADER = "x-accepted-github-permissions"
# The answers GitHub gives a token that may not make the call. Any other
# refusal is of what the call held, and the permission is no part of why.
_PERMISSION_STATUSES = (401, 403, 404)
_PERMISSION = re.compile(r"^([a-z][a-z_]*)=([a-z]+)$")
# Git's own words when a token may not push the file of a check.
_WORKFLOW_REFUSAL = "create or update workflow"
_WORKFLOW_PERMISSION = "Workflows at write"
# GitHub lists at most this many of anything in one answer.
_PAGE = 100


class Refused(RuntimeError):
	def __init__(self, said: str, *, permission: str | None = None) -> None:
		super().__init__(said)
		# The permission GitHub names for the call, where it names one.
		self.permission = permission


class NameTaken(Refused):
	pass


@dataclass(frozen=True)
class Remote:
	owner: str
	repo: str
	# Kept out of the printed form, so no traceback or log shows it.
	_token: str = field(repr=False)

	@property
	def address(self) -> str:
		return f"https://{HOST}/{self.owner}/{self.repo}.git"


# ---------------------------------------------------------------------------
# A repository and its address
# ---------------------------------------------------------------------------

def repository_at(address: str) -> tuple[str, str] | None:
	match = _ADDRESS.match(address)
	return None if match is None else (match["owner"], match["repo"])


def is_repository_name(name: str) -> bool:
	return (
		_REPOSITORY_NAME.match(name) is not None
		and name not in (".", "..")
		and not name.lower().endswith(".git")
	)


def create_repository(*, name: str, token: str) -> Remote:
	# The account is the token's own, so the owner is read from the answer.
	asked = Remote(owner="", repo=name, _token=token)
	answer, parsed = _call(
		asked, method="POST", path="/user/repos", body={"name": name, "private": True}, root=_API
	)
	if answer.status != 201:
		taken = answer.status == 422 and _name_is_taken(parsed)
		raise _refusal(answer, parsed=parsed, remote=asked, kind=NameTaken if taken else Refused)
	# From here on GitHub holds a repository, which is left as it is whatever follows.
	try:
		owner = _value(parsed, key="owner", kind=dict, what="a new repository")
		login = _value(owner, key="login", kind=str, what="a new repository's owner")
		made = _value(parsed, key="name", kind=str, what="a new repository")
		private = _value(parsed, key="private", kind=bool, what="a new repository")
	except Refused as exc:
		raise Refused(
			f"GitHub made a repository named `{name}` and answered in a way that does not say whose "
			f"it is, so nothing was pushed to it. The repository is left as it is. {exc}"
		) from None
	if not private:
		raise Refused(
			f"GitHub made `{_said(f'{login}/{made}', remote=asked)}` and did not make it "
			"private, so nothing was pushed to it. The repository is left as it is."
		)
	return Remote(owner=login, repo=made, _token=asked._token)


def give_settings(remote: Remote, *, settings: dict[str, bool]) -> bool:
	found = _api(remote, method="GET", path="")
	if _has_settings(found, settings=settings):
		return False
	changed = _api(remote, method="PATCH", path="", body=dict(settings))
	if not _has_settings(changed, settings=settings):
		raise Refused(
			"GitHub took the change to the repository's merge settings, and its answer does not "
			"read as the settings it was sent"
		)
	return True


def refused_read(remote: Remote, *, of: str) -> Refused | None:
	try:
		_api(remote, method="GET", path=_READS[of])
	except Refused as exc:
		return exc
	return None


def read_github_forge_branch_protection(remote: Remote, *, version_control_branch: str) -> dict:
	# A read, so nothing is protected by asking. GitHub answers 404 where it offers
	# `@GitHub Forge - Branch Protection` and none is set, and 403 where it offers none.
	answer, parsed = _call(remote, method="GET", path=f"/branches/{version_control_branch}/protection")
	said = _github_said(parsed, remote=remote)
	if answer.status == 200 or (answer.status == 404 and "not protected" in said.lower()):
		return {"offered": True, "said": None}
	if answer.status == 403:
		return {"offered": False, "said": said}
	raise _refusal(answer, parsed=parsed, remote=remote)


def _name_is_taken(parsed: object) -> bool:
	errors = parsed.get("errors") if isinstance(parsed, dict) else None
	return any(
		isinstance(error, dict)
		and error.get("field") == "name"
		and "already exists" in str(error.get("message", "")).lower()
		for error in (errors if isinstance(errors, list) else [])
	)


def _has_settings(repository: object, *, settings: dict[str, bool]) -> bool:
	return isinstance(repository, dict) and all(
		repository.get(key) is value for key, value in settings.items()
	)


def _basic(remote: Remote) -> str:
	return base64.b64encode(f"x-access-token:{remote._token}".encode()).decode()


def _scrubbed(text: str, *, remote: Remote) -> str:
	for secret in (_basic(remote), remote._token):
		text = text.replace(secret, "<token>")
	return _SIGN_IN.sub("://", text)


def _said(text: str, *, remote: Remote) -> str:
	return " ".join(_scrubbed(text, remote=remote).split())[:_SAID_LIMIT]


# ---------------------------------------------------------------------------
# Git, signed in with the token
# ---------------------------------------------------------------------------

def push(remote: Remote, *, refspecs: list[str], seconds: int = 120) -> None:
	# Nothing is forced: git refuses a ref the repository holds with other commits.
	_git("push", remote.address, *refspecs, remote=remote, seconds=seconds)


def fetch(remote: Remote, *, refspecs: list[str]) -> None:
	_git("fetch", remote.address, *refspecs, remote=remote)


def remote_refs(remote: Remote) -> dict[str, str]:
	listed = _git("ls-remote", "--refs", remote.address, remote=remote)
	held = {}
	for line in listed.splitlines():
		commit, _, ref = line.partition("\t")
		if ref.strip():
			held[ref.strip()] = commit.strip()
	return held


def _git(*args: str, remote: Remote, seconds: int = 120) -> str:
	# The token reaches git through its environment, never its `@Command - Line`,
	# and no credential helper or prompt is asked for another sign-in.
	env = {
		**os.environ,
		"GIT_TERMINAL_PROMPT": "0",
		"GIT_CONFIG_COUNT": "2",
		"GIT_CONFIG_KEY_0": f"http.https://{HOST}/.extraheader",
		"GIT_CONFIG_VALUE_0": f"Authorization: Basic {_basic(remote)}",
		"GIT_CONFIG_KEY_1": "credential.helper",
		"GIT_CONFIG_VALUE_1": "",
	}
	try:
		result = subprocess.run(
			["git", "-C", str(py_bootstrap.GROVE_FOLDER_ROOT), *args],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			stdin=subprocess.DEVNULL,
			timeout=seconds,
			env=env,
		)
	except subprocess.TimeoutExpired:
		raise Refused(f"git {args[0]} gave no answer in {seconds} seconds") from None
	if result.returncode != 0:
		said = _git_refusal(result.stderr or result.stdout, remote=remote)
		if _WORKFLOW_REFUSAL in said:
			raise Refused(
				f"{said} (pushing a file under `.github/workflows/` takes {_WORKFLOW_PERMISSION})",
				permission=_WORKFLOW_PERMISSION,
			)
		raise Refused(said or f"git {args[0]} exited {result.returncode}")
	return result.stdout


def _git_refusal(output: str, *, remote: Remote) -> str:
	# Git says why on the lines it marks, and follows them with advice.
	lines = [line.strip() for line in output.splitlines() if line.strip()]
	marked = [line for line in lines if line.startswith(("fatal:", "error:", "!", "remote:"))]
	return _said(" ".join(marked or lines[:1]), remote=remote)


# ---------------------------------------------------------------------------
# `@Version Control Forge - Pull Request`
# ---------------------------------------------------------------------------

def behind_by(remote: Remote, *, base: str, commit: str) -> int:
	compared = _api(remote, method="GET", path=f"/compare/{base}...{commit}")
	return _value(compared, key="behind_by", kind=int, what="a comparison")


def open_pull_request(remote: Remote, *, head: str, base: str, title: str, body: str) -> dict:
	query = urllib.parse.urlencode({"state": "open", "head": f"{remote.owner}:{head}", "base": base})
	listed = _api(remote, method="GET", path=f"/pulls?{query}")
	if not isinstance(listed, list):
		raise _unknown("the list of open pull requests is no list")
	# A pull request already open from `head` is used again.
	for found in listed:
		held = _value(found, key="head", kind=dict, what="a pull request")
		if _value(held, key="ref", kind=str, what="the head of a pull request") != head:
			continue
		pull_request = _pull_request(found)
		if found.get("title") != title or found.get("body") != body:
			_api(
				remote,
				method="PATCH",
				path=f"/pulls/{pull_request['number']}",
				body={"title": title, "body": body},
			)
		return pull_request
	opened = _api(
		remote,
		method="POST",
		path="/pulls",
		body={"title": title, "head": head, "base": base, "body": body},
		expect=(201,),
	)
	return _pull_request(opened)


def merge(
	remote: Remote, *, pull_request: dict, commit: str, title: str, message: str
) -> str:
	# GitHub refuses the merge when the `@Version Control Branch` holds another commit
	# than the one named, so what merges is what the check ran on.
	merged = _api(
		remote,
		method="PUT",
		path=f"/pulls/{pull_request['number']}/merge",
		body={
			"commit_title": title,
			"commit_message": message,
			"sha": commit,
			"merge_method": "merge",
		},
	)
	if _value(merged, key="merged", kind=bool, what="a merge") is not True:
		raise Refused(f"GitHub did not merge it: {_said(str(merged.get('message', '')), remote=remote)}")
	sha = _value(merged, key="sha", kind=str, what="a merge")
	if _COMMIT.match(sha) is None:
		raise _unknown("a merge's `sha` is no commit id")
	return sha


def reopen(remote: Remote, *, pull_request: dict) -> None:
	for state in ("closed", "open"):
		_api(
			remote,
			method="PATCH",
			path=f"/pulls/{pull_request['number']}",
			body={"state": state},
		)


def _pull_request(answer: object) -> dict:
	number = _value(answer, key="number", kind=int, what="a pull request")
	address = _value(answer, key="html_url", kind=str, what="a pull request")
	return {"number": number, "address": address}


# ---------------------------------------------------------------------------
# A `@Version Control Branch` and a tag
# ---------------------------------------------------------------------------

def version_control_branch_commit(remote: Remote, *, version_control_branch: str) -> str:
	found = _api(remote, method="GET", path=f"/git/ref/heads/{version_control_branch}")
	return _ref_object(found, ref=f"refs/heads/{version_control_branch}")


def tags(remote: Remote, *, prefix: str) -> dict[str, str]:
	held: dict[str, str] = {}
	page = 1
	while True:
		query = urllib.parse.urlencode({"per_page": _PAGE, "page": page})
		listed = _api(remote, method="GET", path=f"/git/matching-refs/tags/{prefix}?{query}")
		if not isinstance(listed, list):
			raise _unknown("the list of tags is no list")
		for found in listed:
			ref = _value(found, key="ref", kind=str, what="a tag")
			held[ref.removeprefix("refs/tags/")] = _ref_object(found, ref=ref)
		if len(listed) < _PAGE:
			return held
		page += 1


def move_forward(remote: Remote, *, version_control_branch: str, commit: str) -> None:
	# Never forced, so GitHub refuses any move that is not a fast-forward, on a
	# `@Version Control Branch` without `@GitHub Forge - Branch Protection` as well.
	moved = _api(
		remote,
		method="PATCH",
		path=f"/git/refs/heads/{version_control_branch}",
		body={"sha": commit, "force": False},
	)
	if _ref_object(moved, ref=f"refs/heads/{version_control_branch}") != commit:
		raise _unknown(f"`{version_control_branch}` is not at the commit it was moved to")


def make_tag(remote: Remote, *, name: str, commit: str) -> None:
	_api(
		remote,
		method="POST",
		path="/git/refs",
		body={"ref": f"refs/tags/{name}", "sha": commit},
		expect=(201,),
	)


def make_release_page(remote: Remote, *, tag: str, title: str, text: str) -> str:
	made = _api(
		remote,
		method="POST",
		path="/releases",
		body={"tag_name": tag, "name": title, "body": text},
		expect=(201,),
	)
	return _value(made, key="html_url", kind=str, what="a release page")


def _ref_object(found: object, *, ref: str) -> str:
	if _value(found, key="ref", kind=str, what="a ref") != ref:
		raise _unknown(f"it gave another ref than `{ref}`")
	held = _value(found, key="object", kind=dict, what="a ref")
	sha = _value(held, key="sha", kind=str, what="a ref's object")
	if _COMMIT.match(sha) is None:
		raise _unknown("a ref's `sha` is no object id")
	return sha


# ---------------------------------------------------------------------------
# `@Version Control Forge - Check`
# ---------------------------------------------------------------------------

def newest_run(remote: Remote, *, commit: str, event: str, file: str) -> dict | None:
	# Read from the run of the file for the commit. The state of a pull request
	# itself reads `unstable` both while a check runs and after it failed.
	query = urllib.parse.urlencode({"head_sha": commit, "event": event, "per_page": _PAGE})
	listed = _api(remote, method="GET", path=f"/actions/runs?{query}")
	runs = []
	for workflow_run in _value(listed, key="workflow_runs", kind=list, what="the list of runs"):
		run = {
			"id": _value(workflow_run, key="id", kind=int, what="a run"),
			"status": _value(workflow_run, key="status", kind=str, what="a run"),
			"conclusion": _value(workflow_run, key="conclusion", kind=(str, type(None)), what="a run"),
			"address": _value(workflow_run, key="html_url", kind=str, what="a run"),
		}
		path = _value(workflow_run, key="path", kind=str, what="a run").partition("@")[0]
		if path == file and _value(workflow_run, key="head_sha", kind=str, what="a run") == commit:
			runs.append(run)
	# The newest run speaks: a reopened pull request starts a run of its own.
	return max(runs, key=lambda run: run["id"], default=None)


def failed_steps(remote: Remote, *, run_id: int) -> list[dict]:
	listed = _api(remote, method="GET", path=f"/actions/runs/{run_id}/jobs?per_page={_PAGE}")
	failed = []
	for job in _value(listed, key="jobs", kind=list, what="the list of jobs"):
		if _value(job, key="conclusion", kind=(str, type(None)), what="a job") in _PASSED:
			continue
		name = _value(job, key="name", kind=str, what="a job")
		steps = [
			step
			for step in job.get("steps") or []
			if _value(step, key="conclusion", kind=(str, type(None)), what="a step") not in _PASSED
		]
		lines, log_error = _job_log(remote, job_id=_value(job, key="id", kind=int, what="a job"))
		# A failed job with no failed step is one GitHub ended before a
		# step ran, and its entry names no step.
		for step in steps or [None]:
			entry = {
				"job": name,
				"step": _value(step, key="name", kind=str, what="a step") if step else None,
				"lines": _step_lines(lines, step=step, remote=remote),
			}
			if log_error is not None:
				entry["log_error"] = log_error
			failed.append(entry)
	return failed


def _job_log(remote: Remote, *, job_id: int) -> tuple[list[str], str | None]:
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


def _step_lines(lines: list[str], *, step: dict | None, remote: Remote) -> list[str]:
	# A job has one log for all its steps. Each line carries its time, and a
	# step its start and end, so a step's lines are the ones between the two.
	# Where the times cannot be read, the end of the whole log is given.
	window = _window(step)
	stamped = []
	inside = False
	for line in lines:
		match = _STAMP.match(line)
		if match is not None:
			at = _time(match[1])
			inside = window is None or at is None or window[0] <= at < window[1]
			line = line[match.end():]
		if inside or window is None:
			stamped.append(line)
	if not stamped:
		stamped = [_STAMP.sub("", line) for line in lines]
	if window is not None:
		# A failed step's last second also holds the job's cleanup, which would
		# crowd the reason out of the last lines, so the lines end at the mark.
		for index, line in enumerate(stamped):
			if _ERROR_MARK in line:
				stamped = stamped[: index + 1]
				break
	return [
		_scrubbed(line, remote=remote)[:_LOG_LINE_LIMIT]
		for line in stamped[-_LOG_LINES:]
	]


def _window(step: dict | None) -> tuple[datetime, datetime] | None:
	if step is None:
		return None
	began = _time(step.get("started_at"))
	ended = _time(step.get("completed_at"))
	if began is None or ended is None:
		return None
	# A step's times are whole seconds, and its last lines fall inside the
	# second it ended in.
	return began.replace(microsecond=0), ended.replace(microsecond=0) + timedelta(seconds=1)


def _time(text: object) -> datetime | None:
	if not isinstance(text, str):
		return None
	try:
		at = datetime.fromisoformat(text)
	except ValueError:
		return None
	return at if at.tzinfo is not None else None


# ---------------------------------------------------------------------------
# GitHub's API
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Answer:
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
) -> _Answer:
	request = urllib.request.Request(url, data=body, method=method, headers=headers)
	try:
		with _OPENER.open(request, timeout=_CALL_SECONDS) as response:
			return _Answer(
				status=response.status,
				headers=_lowered(response.headers),
				body=response.read(limit),
			)
	except urllib.error.HTTPError as exc:
		with exc:
			return _Answer(status=exc.code, headers=_lowered(exc.headers), body=exc.read(limit))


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
) -> _Answer:
	try:
		return _send(method=method, url=url, headers=headers, body=body, limit=limit)
	except (OSError, http.client.HTTPException) as exc:
		said = _said(str(getattr(exc, "reason", "") or exc) or type(exc).__name__, remote=remote)
		raise Refused(f"GitHub could not be reached: {said}") from None


def _signed(remote: Remote) -> dict[str, str]:
	return {
		"Authorization": f"Bearer {remote._token}",
		"Accept": "application/vnd.github+json",
		"X-GitHub-Api-Version": "2022-11-28",
		"User-Agent": _USER_AGENT,
	}


def _api(
	remote: Remote,
	*,
	method: str,
	path: str,
	body: dict | None = None,
	expect: tuple[int, ...] = (200,),
) -> object:
	answer, parsed = _call(remote, method=method, path=path, body=body)
	if answer.status not in expect:
		raise _refusal(answer, parsed=parsed, remote=remote)
	if parsed is None:
		raise _unknown(f"its answer to {method} is not JSON")
	return parsed


def _call(
	remote: Remote,
	*,
	method: str,
	path: str,
	body: dict | None = None,
	root: str | None = None,
) -> tuple[_Answer, object]:
	# A call is made under the address of the repository, unless `root` names another
	# place, as it does for the one call that is made before one exists.
	headers = _signed(remote)
	if body is not None:
		headers["Content-Type"] = "application/json"
	under = root or f"{_API}/repos/{remote.owner}/{remote.repo}"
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


def _refusal(
	answer: _Answer, *, parsed: object, remote: Remote, kind: type[Refused] = Refused
) -> Refused:
	said = f"GitHub answered {answer.status}: {_github_said(parsed, remote=remote)}"
	permission = _permission(answer, remote=remote)
	if permission is None:
		return kind(said)
	return kind(
		f"{said} (GitHub names the permission this call takes: {permission})",
		permission=permission,
	)


def _permission(answer: _Answer, *, remote: Remote) -> str | None:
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
				return _said(header, remote=remote)
			named.append(f"{match[1].replace('_', ' ').capitalize()} at {match[2]}")
		sets.append(" and ".join(named))
	return ", or ".join(sets)


def _github_said(parsed: object, *, remote: Remote) -> str:
	if not isinstance(parsed, dict) or not isinstance(parsed.get("message"), str):
		return "it gave no reason"
	said = [parsed["message"]]
	errors = parsed.get("errors")
	for error in errors if isinstance(errors, list) else []:
		if isinstance(error, dict) and isinstance(error.get("message"), str):
			said.append(error["message"])
		elif isinstance(error, str):
			said.append(error)
	return _said(" ".join(said), remote=remote)


def _value(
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
		raise _unknown(f"{what} has no `{key}` of the kind expected")
	return value


def _unknown(said: str) -> Refused:
	return Refused(f"GitHub answered in a shape that is not known here: {said}")
