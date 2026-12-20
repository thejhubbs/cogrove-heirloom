import re
import shutil
import subprocess

import github_forge_py_module
from version_control_forge_py_module import Refused, Remote, SignInRequired, UnsupportedHost


_ADDRESS = re.compile(
	r"^(?:https://(?:[^/@\s]+@)?github\.com/|git@github\.com:|ssh://git@(?:ssh\.)?github\.com(?::\d+)?/)"
	r"(?P<owner>[A-Za-z0-9][A-Za-z0-9_-]*)/(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?$",
	re.IGNORECASE,
)

# Each thing a token may or may not read, with the call that reads it.
_READS = {
	"pull requests": "/pulls?state=open&per_page=1",
	"check runs": "/actions/runs?per_page=1",
}

# Git's own words when a token may not push the file of a check.
_WORKFLOW_REFUSAL = "create or update workflow"
_WORKFLOW_PERMISSION = "Workflows at write"

# The token is the one `gh` holds for its login on this `@Machine`.
_GH = "gh"
# A push of a file under `.github/workflows/` needs the `workflow` scope.
LOGIN_LINE = "gh auth login --scopes workflow"
_GH_SECONDS = 20

_VISIBLE = re.compile(r"^[\x21-\x7e]+$")


def repository_at(address: str) -> tuple[str, str] | None:
	match = _ADDRESS.fullmatch(address)
	if match is None or match["repo"] in (".", ".."):
		return None
	return match["owner"], match["repo"]


def open_remote(address: str) -> Remote:
	found = repository_at(address)
	if found is None:
		raise UnsupportedHost("No supported forge recognizes the repository address")
	owner, repo = found
	return github_forge_py_module.remote(owner=owner, repo=repo, token=read_token())


def read_token() -> str:
	if shutil.which(_GH) is None:
		raise SignInRequired(f"`{_GH}` is not on this `@Machine`; install it, then sign in with `{LOGIN_LINE}`")
	answer = _gh("auth", "token", "--hostname", github_forge_py_module.HOST)
	value = answer.stdout.strip() if answer is not None and answer.returncode == 0 else ""
	if _VISIBLE.match(value) is None:
		raise SignInRequired(f"`{_GH}` gives no token for {github_forge_py_module.HOST}; sign in with `{LOGIN_LINE}`")
	return value


def signed_in() -> bool:
	# GitHub is asked directly. Some versions of `gh auth status` exit 0 even when
	# GitHub refuses the login or cannot be reached.
	try:
		account = github_forge_py_module.remote(owner="", repo="", token=read_token())
		answer, _ = github_forge_py_module.call(account, method="GET", path="/user", account=True)
	except Refused:
		return False
	return answer.status == 200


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


def refused_read(remote: Remote, *, of: str) -> Refused | None:
	try:
		github_forge_py_module.api(remote, method="GET", path=_READS[of])
	except Refused as exc:
		return exc
	return None


def transfer_refusal(reason: str) -> Refused:
	if _WORKFLOW_REFUSAL in reason:
		return Refused(
			f"{reason} (pushing a file under `.github/workflows/` takes {_WORKFLOW_PERMISSION})",
			permission=_WORKFLOW_PERMISSION,
		)
	return Refused(reason)
