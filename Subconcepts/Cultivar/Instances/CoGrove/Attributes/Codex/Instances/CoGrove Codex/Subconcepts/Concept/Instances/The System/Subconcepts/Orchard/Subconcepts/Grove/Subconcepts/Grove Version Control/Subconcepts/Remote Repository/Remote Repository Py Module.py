import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import github_forge_py_module
import grove_version_control_py_module
import orchard_py_module
import version_control_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_REMOTE = version_control_py_module.REMOTE_NAME
# The file of the `@Remote Quality Gate`, at the place `@GitHub Forge - Check File` fixes for it.
_REMOTE_QUALITY_GATE_FILE = ".github/workflows/quality-gate.yml"
# The token is the one `gh` holds for its login on this `@Machine`.
_GH = "gh"
# A push of a file under `.github/workflows/` needs the `workflow` scope.
LOGIN_LINE = "gh auth login --scopes workflow"
_GH_SECONDS = 20

# The first push of a `@Grove` carries its whole history.
_FIRST_PUSH_SECONDS = 600

# The `@Remote Quality Gate` is given 15 minutes by its own file, so the wait is no longer.
_WAIT_SECONDS = 15 * 60
_ASK_EVERY_SECONDS = 10
# A run has appeared within 15 seconds of a `@Staging Pull Request` opening. One that
# has not come in a minute is taken as not started.
_REOPEN_AFTER_SECONDS = 60
_GIVE_UP_AFTER_REOPEN_SECONDS = 120

_VISIBLE = re.compile(r"^[\x21-\x7e]+$")
# What `@Remote Repository - How It Is Set` asks of a remote.
_MERGE_SETTINGS = {
	"allow_merge_commit": True,
	"allow_squash_merge": False,
	"allow_rebase_merge": False,
	"delete_branch_on_merge": True,
}
# Each thing `@Make a Landing` reads from the remote, by what the forge calls it.
_MAKE_A_LANDING_READS = (
	("any `@Staging Pull Request`", "pull requests"),
	("the runs of the `@Remote Quality Gate`", "check runs"),
)

_sleep = time.sleep
_now = time.monotonic


class NoToken(github_forge_py_module.Refused):
	pass


class NotGitHub(github_forge_py_module.Refused):
	pass


# ---------------------------------------------------------------------------
# The remote and its sign-in
# ---------------------------------------------------------------------------

def open_remote() -> github_forge_py_module.Remote:
	# The address as it is written. `git remote get-url` gives it rewritten
	# by any `insteadOf`, which can name another way to the same host.
	listed = version_control_py_module.run_git_raw("config", "--get", f"remote.{_REMOTE}.url")
	address = listed.stdout.strip() if listed.returncode == 0 else ""
	found = github_forge_py_module.repository_at(address)
	if found is None:
		raise NotGitHub(
			f"`{_REMOTE}` is not an address on {github_forge_py_module.HOST}, the one host a `@Remote Repository` "
			"is answered for"
		)
	owner, repo = found
	return github_forge_py_module.Remote(owner=owner, repo=repo, _token=_read_token())


def _read_token() -> str:
	if shutil.which(_GH) is None:
		raise NoToken(f"`{_GH}` is not on this `@Machine`; install it, then sign in with `{LOGIN_LINE}`")
	answer = _gh("auth", "token", "--hostname", github_forge_py_module.HOST)
	value = answer.stdout.strip() if answer is not None and answer.returncode == 0 else ""
	if _VISIBLE.match(value) is None:
		raise NoToken(f"`{_GH}` gives no token for {github_forge_py_module.HOST}; sign in with `{LOGIN_LINE}`")
	return value


def signed_in() -> bool:
	# `gh auth status` asks GitHub as well, so a login that no longer works is not signed in.
	answer = _gh("auth", "status", "--hostname", github_forge_py_module.HOST)
	return answer is not None and answer.returncode == 0


def _gh(*args: str) -> subprocess.CompletedProcess[str] | None:
	found = shutil.which(_GH)
	if found is None:
		return None
	try:
		return subprocess.run(
			[found, *args],
			capture_output=True,
			text=True,
			stdin=subprocess.DEVNULL,
			timeout=_GH_SECONDS,
		)
	except (OSError, subprocess.TimeoutExpired):
		return None


# ---------------------------------------------------------------------------
# A new remote
# ---------------------------------------------------------------------------

def create_repository(*, name: str) -> github_forge_py_module.Remote:
	return github_forge_py_module.create_repository(name=name, token=_read_token())


def set_merge_settings(remote: github_forge_py_module.Remote) -> bool:
	return github_forge_py_module.give_settings(remote, settings=_MERGE_SETTINGS)


def check_make_a_landing_access(remote: github_forge_py_module.Remote) -> list[dict]:
	checked = []
	for reads, of in _MAKE_A_LANDING_READS:
		refused = github_forge_py_module.refused_read(remote, of=of)
		if refused is None:
			checked.append({"reads": reads, "ok": True, "said": None, "permission": None})
		else:
			checked.append(
				{"reads": reads, "ok": False, "said": str(refused), "permission": refused.permission}
			)
	return checked


# ---------------------------------------------------------------------------
# What is pushed and what follows
# ---------------------------------------------------------------------------

def push_staging_changeset(remote: github_forge_py_module.Remote, *, commit: str, name: str) -> None:
	# The commit is pushed under the name of the `@Staging Changeset` in one step, so the `@Grove`
	# stays on the `@Version Control Branch` it is on. Nothing is forced: a name the
	# `@Remote Repository` holds with other commits is refused by git.
	github_forge_py_module.push(remote, refspecs=[f"{commit}:refs/heads/{name}"])


def push_refs(remote: github_forge_py_module.Remote, *, refs: list[str]) -> None:
	# Each ref goes under its own name, and nothing is forced: a ref the
	# remote holds with other commits is refused by git.
	github_forge_py_module.push(
		remote, refspecs=[f"{ref}:{ref}" for ref in refs], seconds=_FIRST_PUSH_SECONDS
	)


def follow_staging_branch(remote: github_forge_py_module.Remote) -> None:
	github_forge_py_module.fetch(remote, refspecs=[f"{_STAGING_BRANCH}:{_STAGING_BRANCH}"])


def follow_release(remote: github_forge_py_module.Remote, *, tag: str) -> None:
	# Neither is forced, so the `@Main Branch` moves only forward and the `@Version Control - Tag`
	# is taken only where this `@Machine` holds none of its name.
	github_forge_py_module.fetch(
		remote, refspecs=[f"{_MAIN_BRANCH}:{_MAIN_BRANCH}", f"refs/tags/{tag}:refs/tags/{tag}"]
	)


# ---------------------------------------------------------------------------
# `@Staging Pull Request`
# ---------------------------------------------------------------------------

def behind_by(remote: github_forge_py_module.Remote, *, commit: str) -> int:
	return github_forge_py_module.behind_by(remote, base=_STAGING_BRANCH, commit=commit)


def open_staging_pull_request(
	remote: github_forge_py_module.Remote, *, name: str, title: str, summary: str
) -> dict:
	return github_forge_py_module.open_pull_request(
		remote, head=name, base=_STAGING_BRANCH, title=title, body=summary
	)


# ---------------------------------------------------------------------------
# `@Remote Quality Gate`
# ---------------------------------------------------------------------------

def read_remote_quality_gate(remote: github_forge_py_module.Remote, *, commit: str) -> dict:
	# Read once and never waited for. A commit the `@Staging Branch` holds has the run
	# that its own push started.
	run = github_forge_py_module.newest_run(
		remote, commit=commit, event="push", file=_REMOTE_QUALITY_GATE_FILE
	)
	if run is None:
		return {"state": "missing", "run": None, "conclusion": None, "failed_steps": []}
	remote_quality_gate = {"run": run["address"], "conclusion": run["conclusion"], "failed_steps": []}
	if run["status"] != "completed":
		return {**remote_quality_gate, "state": "running"}
	return {**remote_quality_gate, **_ended(remote, run=run)}


def wait_for_remote_quality_gate(
	remote: github_forge_py_module.Remote, *, staging_pull_request: dict, commit: str
) -> dict:
	began = _now()
	reopened_at: float | None = None
	seen = False
	_progress(f"Waiting for the `@Remote Quality Gate` on {staging_pull_request['address']}")
	while True:
		run = github_forge_py_module.newest_run(
			remote, commit=commit, event="pull_request", file=_REMOTE_QUALITY_GATE_FILE
		)
		remote_quality_gate = {
			"reopened": reopened_at is not None,
			"run": run["address"] if run else None,
			"conclusion": run["conclusion"] if run else None,
			"failed_steps": [],
		}
		if run is not None and run["status"] == "completed":
			return {**remote_quality_gate, **_ended(remote, run=run)}
		if run is not None and not seen:
			seen = True
			_progress(f"The `@Remote Quality Gate` is running at {run['address']}")
		if run is None and reopened_at is None and _now() - began >= _REOPEN_AFTER_SECONDS:
			# Closing and reopening the `@Staging Pull Request` has started a `@Remote Quality Gate`
			# that had not started by itself. It is done once.
			_progress("No `@Remote Quality Gate` has started, so the `@Staging Pull Request` is closed and reopened once")
			github_forge_py_module.reopen(remote, pull_request=staging_pull_request)
			reopened_at = _now()
			remote_quality_gate["reopened"] = True
		elif (
			run is None
			and reopened_at is not None
			and _now() - reopened_at >= _GIVE_UP_AFTER_REOPEN_SECONDS
		):
			return {**remote_quality_gate, "state": "not_started"}
		if _now() - began >= _WAIT_SECONDS:
			return {**remote_quality_gate, "state": "running" if run else "not_started"}
		_sleep(_ASK_EVERY_SECONDS)


def _ended(remote: github_forge_py_module.Remote, *, run: dict) -> dict:
	if run["conclusion"] == "success":
		return {"state": "green"}
	return {"state": "red", "failed_steps": github_forge_py_module.failed_steps(remote, run_id=run["id"])}


def _progress(message: str) -> None:
	print(message, file=sys.stderr)


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	# Only a `@Grove` that lands on a `@Remote Repository` signs in to one. The `@Heirloom` is left as
	# cloned, and lands nothing.
	if _REMOTE not in version_control_py_module.run_git_raw("remote", root=root).stdout.split():
		return "ok", "no `@Remote Repository`, so nothing signs in to one"
	if orchard_py_module.orchard_place(root=root)[0] == orchard_py_module.HEIRLOOM_GROVE:
		return "ok", "`@Heirloom` lands nothing, so nothing signs in to its `@Remote Repository`"
	if not signed_in():
		return "warn", (
			"gh auth status fails, so nothing lands or releases on the `@Remote Repository`; "
			f"{LOGIN_LINE}"
		)
	return "ok", "gh auth status passes"
