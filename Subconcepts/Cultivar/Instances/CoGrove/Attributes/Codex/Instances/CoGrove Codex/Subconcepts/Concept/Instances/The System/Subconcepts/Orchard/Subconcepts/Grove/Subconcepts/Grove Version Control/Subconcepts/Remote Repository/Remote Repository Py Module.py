import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import forge_authentication_py_module
import forge_check_py_module
import forge_pull_request_py_module
import forge_repository_py_module
import grove_version_control_py_module
import version_control_forge_py_module
import version_control_py_module
import orchard_py_module
import version_control_remote_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_REMOTE = version_control_remote_py_module.REMOTE_NAME
_CHECK = "quality-gate"

# The first push of a `@Grove` carries its whole history.
_FIRST_PUSH_SECONDS = 600

# The `@Remote Quality Gate` is given 15 minutes by its own file, so the wait is no longer.
_WAIT_SECONDS = 15 * 60
_ASK_EVERY_SECONDS = 10
# A run has appeared within 15 seconds of a `@Staging Pull Request` opening. One that
# has not come in a minute is taken as not started.
_RETRY_AFTER_SECONDS = 60
_GIVE_UP_AFTER_RETRY_SECONDS = 120

# Each thing `@Make a Landing` reads from the remote, by the access it takes.
_MAKE_A_LANDING_READS = (
	("any `@Staging Pull Request`", "pull requests"),
	("the runs of the `@Remote Quality Gate`", "check runs"),
)

_sleep = time.sleep
_now = time.monotonic


# ---------------------------------------------------------------------------
# The remote and its sign-in
# ---------------------------------------------------------------------------

def open_remote() -> version_control_forge_py_module.Remote:
	address = version_control_remote_py_module.remote_address(_REMOTE, as_written=True)
	if address is None:
		raise RuntimeError(f"No address was found for `{_REMOTE}`.")
	return forge_authentication_py_module.open_remote(address)


# ---------------------------------------------------------------------------
# A new remote
# ---------------------------------------------------------------------------

def set_merge_settings(remote: version_control_forge_py_module.Remote) -> bool:
	return forge_repository_py_module.configure_merges(remote, delete_branch=True)


def check_make_a_landing_access(remote: version_control_forge_py_module.Remote) -> list[dict]:
	checked = []
	for reads, of in _MAKE_A_LANDING_READS:
		refused = forge_authentication_py_module.refused_read(remote, of=of)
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

@contextmanager
def _transfer() -> Iterator[None]:
	try:
		yield
	except RuntimeError as exc:
		raise forge_authentication_py_module.transfer_refusal(str(exc)) from None


def published_names(remote: version_control_forge_py_module.Remote) -> version_control_remote_py_module.RemoteNames:
	with _transfer():
		return version_control_remote_py_module.remote_names(access=remote.access)


def publish_names(
	remote: version_control_forge_py_module.Remote,
	*,
	branches: dict[str, str | None],
	tags: dict[str, str | None],
	first_push: bool = False,
) -> None:
	with _transfer():
		version_control_remote_py_module.push(
			branches=branches, tags=tags, access=remote.access, seconds=_FIRST_PUSH_SECONDS if first_push else 120
		)


def follow_staging_branch(remote: version_control_forge_py_module.Remote) -> None:
	with _transfer():
		version_control_remote_py_module.follow_branch(_STAGING_BRANCH, access=remote.access)


def follow_release(remote: version_control_forge_py_module.Remote, *, tag: str) -> None:
	with _transfer():
		version_control_remote_py_module.follow_branch(_MAIN_BRANCH, tag=tag, access=remote.access)


# ---------------------------------------------------------------------------
# `@Staging Pull Request`
# ---------------------------------------------------------------------------

def includes_staging(remote: version_control_forge_py_module.Remote, *, commit: str) -> bool:
	staging = published_names(remote).branches.get(_STAGING_BRANCH)
	if staging is None:
		raise version_control_forge_py_module.Refused("The remote has no `@Staging Branch`.")
	# If another writer just landed work this folder has never seen, our
	# commit cannot include it.
	with _transfer():
		return version_control_py_module.commit_of(staging, id_only=True) is not None and (
			version_control_py_module.is_ancestor(ancestor=staging, descendant=commit)
		)


def open_staging_pull_request(
	remote: version_control_forge_py_module.Remote, *, name: str, title: str, summary: str
) -> dict:
	return forge_pull_request_py_module.open_pull_request(
		remote, head=name, base=_STAGING_BRANCH, title=title, body=summary
	)


# ---------------------------------------------------------------------------
# `@Remote Quality Gate`
# ---------------------------------------------------------------------------

def read_remote_quality_gate(remote: version_control_forge_py_module.Remote, *, commit: str) -> dict:
	return forge_check_py_module.read(remote, name=_CHECK, commit=commit, pull_request=False)


def wait_for_remote_quality_gate(
	remote: version_control_forge_py_module.Remote, *, staging_pull_request: dict, commit: str
) -> dict:
	began = _now()
	retried_at: float | None = None
	seen = False
	_progress(f"Waiting for the `@Remote Quality Gate` on {staging_pull_request['address']}")
	while True:
		run = forge_check_py_module.read(remote, name=_CHECK, commit=commit, pull_request=True)
		report = {**run, "retried": retried_at is not None}
		if run["state"] in ("green", "red"):
			return report
		if run["state"] == "running" and not seen:
			seen = True
			_progress(f"The `@Remote Quality Gate` is running at {run['run']}")
		if run["state"] == "missing":
			if retried_at is None and _now() - began >= _RETRY_AFTER_SECONDS:
				_progress("No `@Remote Quality Gate` has started. Asking for one more run.")
				forge_pull_request_py_module.retry_checks(remote, pull_request=staging_pull_request)
				retried_at = _now()
				report["retried"] = True
			elif retried_at is not None and _now() - retried_at >= _GIVE_UP_AFTER_RETRY_SECONDS:
				return {**report, "state": "not_started"}
		if _now() - began >= _WAIT_SECONDS:
			return {**report, "state": "running" if run["run"] else "not_started"}
		_sleep(_ASK_EVERY_SECONDS)


def _progress(message: str) -> None:
	print(message, file=sys.stderr)


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	# Only a `@Grove` that lands on a `@Remote Repository` signs in to one. The `@Heirloom` is left as
	# cloned, and lands nothing.
	if not version_control_remote_py_module.has_remote(root=root):
		return "ok", "no `@Remote Repository`, so nothing signs in to one"
	if orchard_py_module.orchard_place(root=root)[0] == orchard_py_module.HEIRLOOM_GROVE:
		return "ok", "`@Heirloom` lands nothing, so nothing signs in to its `@Remote Repository`"
	address = version_control_remote_py_module.remote_address(_REMOTE, as_written=True, root=root)
	if not address or forge_authentication_py_module.repository_at(address) is None:
		return "warn", "No supported forge recognizes the repository address."
	if not forge_authentication_py_module.signed_in():
		return "warn", (
			"Sign in to land or release on the `@Remote Repository`. "
			f"{forge_authentication_py_module.LOGIN_LINE}"
		)
	return "ok", "signed in to the forge"
