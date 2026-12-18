import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field

import github_forge_py_module
import orchard_py_module
import remote_repository_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_py_module


_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_REMOTE = version_control_py_module.REMOTE_NAME
# Where the `@Grove`'s own git config keeps the address of a `@Remote Repository`
# that a run made and has not finished. It is what tells a later run that `origin` is
# the one made here, and it is removed once nothing is left to do.
_MADE_KEY = "create-a-remote-repository.made"

_DONE = "done"
_ALREADY = "already"
_FAILED = "failed"
_WAITING = "waiting"

# Each step in the order it is taken, with how it reads once it is done and
# while it is not.
_STEPS = {
	"repository": ("the repository is made", "the repository is not made"),
	"origin": ("`origin` names it", "`origin` is not added"),
	"main_branch": ("the `@Main Branch` is pushed", "the `@Main Branch` is not pushed"),
	"staging_branch": ("the `@Staging Branch` is pushed", "the `@Staging Branch` is not pushed"),
	"tags": ("each tag is pushed", "the tags are not pushed"),
	"settings": ("its merge settings are set", "its merge settings are not set"),
	"token": (
		"the token is checked for what `@Make a Landing` reads",
		"the token is not checked for what `@Make a Landing` reads",
	),
	"github_forge_branch_protection": ("what the account refuses is read", "what the account refuses is not read"),
}

# Each `@Version Control Branch` a `@Remote Repository` is given, as a refusal names it.
_VERSION_CONTROL_BRANCHES = {_MAIN_BRANCH: "`@Main Branch`", _STAGING_BRANCH: "`@Staging Branch`"}

_MINUTES = (
	"The `@Remote Quality Gate` runs on GitHub for each `@Staging Pull Request` and for each push to "
	"the `@Staging Branch`, the first push included, and every run draws on this account's own "
	"allowance of minutes."
)
_TOKEN_READS = (
	"The token read each `@Staging Pull Request` of this repository and the runs of the `@Remote Quality Gate`. Whether it "
	"may also open and merge one shows only at the first `@Landing`, since only a write shows it."
)


class _Halted(RuntimeError):
	def __init__(self, reason: str, *, permission: str | None = None) -> None:
		super().__init__(reason)
		self.permission = permission


@dataclass
class _Run:
	remote: github_forge_py_module.Remote
	states: dict[str, str]
	pushed: dict = field(default_factory=dict)
	github_forge_branch_protection: dict | None = None
	notes: list[str] = field(default_factory=list)
	_held: dict[str, str] | None = None

	def held(self) -> dict[str, str]:
		# Asked of the remote once, so a run pushes only what it lacks.
		if self._held is None:
			self._held = github_forge_py_module.remote_refs(self.remote)
		return self._held


def create_a_remote_repository(*, name: str | None = None) -> dict:
	grove = py_lib_py_module.primary_grove_folder()
	base: dict = {"grove": grove.name}
	asked = (name or "").strip() or None
	if orchard_py_module.orchard_place()[0] == orchard_py_module.HEIRLOOM_GROVE:
		return _refused(
			base,
			status="heirloom",
			reason=(
				"This folder is the `@Heirloom` of the `@Orchard`, and it is left as cloned: its remote is "
				"the official one, and it is given no other. Nothing was made."
			),
		)
	made = _made()
	if made is None and version_control_py_module.has_remote():
		return _refused(
			base,
			status="has_remote",
			reason=(
				f"This `@Grove` already has a remote: git holds one named `{_REMOTE}`. "
				"Nothing was made."
			),
		)
	missing = [version_control_branch for version_control_branch in (_MAIN_BRANCH, _STAGING_BRANCH) if _commit(f"refs/heads/{version_control_branch}") is None]
	if missing:
		named = " and no ".join(_VERSION_CONTROL_BRANCHES[version_control_branch] for version_control_branch in missing)
		return _refused(
			base,
			status="version_control_branch_missing",
			reason=(
				f"This folder has no {named}, and a remote is given both the `@Main Branch` and the "
				"`@Staging Branch`. Nothing was made."
			),
			missing=missing,
		)
	if made is not None:
		return _finish(base, made=made, asked=asked)
	return _create(base, grove=grove.name, asked=asked)


def _create(base: dict, *, grove: str, asked: str | None) -> dict:
	name = asked or py_lib_py_module.url_name_from_concept(grove)
	if not github_forge_py_module.is_repository_name(name):
		return _refused(
			base,
			status="bad_name",
			reason=(
				f"`{name}` is no name GitHub keeps as it is given: a repository's name is 1 to 100 "
				"letters, digits, hyphens, underscores and periods, and does not end in `.git`. "
				"Give one with `--name`. Nothing was made."
			),
		)
	try:
		remote = remote_repository_py_module.create_repository(name=name)
	except remote_repository_py_module.NoToken as exc:
		return _refused(
			base,
			status="no_token",
			reason=(
				f"This `@Grove` has no token to make a repository with: {exc}. "
				"Nothing was made."
			),
		)
	except github_forge_py_module.NameTaken as exc:
		return _refused(
			base,
			status="name_taken",
			reason=(
				f"GitHub made no repository named `{name}`. {exc}. Give another name with `--name`. "
				"Nothing was made."
			),
		)
	except github_forge_py_module.Refused as exc:
		return _refused(
			base,
			status="github_refused",
			reason=f"The `@Grove` was given no remote, and nothing was pushed. {exc}",
			permission=exc.permission,
		)
	run = _Run(remote=remote, states={"repository": _DONE})
	result = {**base, **_named(remote), "private": True}
	# Written before anything else is tried, so a run that is cut off after
	# this line is still found by the next.
	kept = version_control_py_module.run_git_raw("config", "--local", _MADE_KEY, remote.address)
	if kept.returncode != 0:
		return _refused(
			result,
			status="unfinished",
			reason=(
				f"GitHub made the repository at {result['address']}, and this `@Machine` could not write "
				"it to the git config of the `@Grove`, so nothing else was done and a run made "
				f"again will not find it. The repository is left as it is. {_git_said(kept)}"
			),
			steps=_listed(run.states),
		)
	added = _add_origin(remote.address)
	if added is not None:
		return _unfinished(result, run=run, step="origin", halted=_Halted(added))
	run.states["origin"] = _DONE
	return _carry_out(result, run=run, status="created")


def _finish(base: dict, *, made: str, asked: str | None) -> dict:
	# An earlier run made a `@Remote Repository` and was stopped. This one takes up the same
	# one, and makes none.
	states = {"repository": _ALREADY}
	if not version_control_py_module.has_remote():
		added = _add_origin(made)
		if added is not None:
			return _refused(
				base,
				status="unfinished",
				reason=(
					f"An earlier run made the repository at {made.removesuffix('.git')}, and `{_REMOTE}` "
					f"could not be added for it: {added}"
				),
			)
		states["origin"] = _DONE
	else:
		states["origin"] = _ALREADY
	try:
		remote = remote_repository_py_module.open_remote()
	except remote_repository_py_module.NoToken as exc:
		return _refused(
			base,
			status="no_token",
			reason=(
				f"This `@Grove` has no token to finish its remote with: {exc}. Nothing "
				"more was done."
			),
		)
	except remote_repository_py_module.NotGitHub:
		remote = None
	if remote is None or remote.address.lower() != made.lower():
		return _refused(
			base,
			status="has_remote",
			reason=(
				f"An earlier run made the repository at {made.removesuffix('.git')} and did not finish "
				f"it, and `{_REMOTE}` now names another place, so this run touches neither. "
				"Nothing was pushed."
			),
		)
	result = {**base, **_named(remote)}
	if asked is not None and asked != remote.repo:
		return _refused(
			result,
			status="bad_name",
			reason=(
				f"An earlier run made `{remote.repo}` for this `@Grove` and did not finish it. "
				"This run finishes that repository and makes no other, so it takes no other name. Run "
				"it again without `--name`."
			),
		)
	return _carry_out(result, run=_Run(remote=remote, states=states), status="finished")


def _carry_out(result: dict, *, run: _Run, status: str) -> dict:
	acts: dict[str, Callable[[_Run], str]] = {
		"main_branch": lambda run: _push_version_control_branch(run, step="main_branch", version_control_branch=_MAIN_BRANCH),
		"staging_branch": lambda run: _push_version_control_branch(run, step="staging_branch", version_control_branch=_STAGING_BRANCH),
		"tags": _push_tags,
		"settings": _set_settings,
		"token": _check_token,
		"github_forge_branch_protection": _read_github_forge_branch_protection,
	}
	for step, act in acts.items():
		try:
			run.states[step] = act(run)
		except github_forge_py_module.Refused as exc:
			return _unfinished(
				result, run=run, step=step, halted=_Halted(str(exc), permission=exc.permission)
			)
		except _Halted as halted:
			return _unfinished(result, run=run, step=step, halted=halted)
	# Nothing is left, so the next run is told that this `@Grove` has a remote.
	version_control_py_module.run_git_raw("config", "--local", "--unset", _MADE_KEY)
	run.notes.append(_MINUTES)
	return {
		**result,
		"ok": True,
		"status": status,
		"steps": _listed(run.states),
		"pushed": run.pushed,
		"github_forge_branch_protection": run.github_forge_branch_protection,
		"notes": run.notes,
	}


def _push_version_control_branch(run: _Run, *, step: str, version_control_branch: str) -> str:
	# The `@Main Branch` goes first and alone, so GitHub takes it for the default of the `@Remote Repository`.
	ref = f"refs/heads/{version_control_branch}"
	commit = _commit(ref)
	state = _ALREADY
	if run.held().get(ref) != commit:
		remote_repository_py_module.push_refs(run.remote, refs=[ref])
		state = _DONE
	run.pushed[step] = commit
	return state


def _push_tags(run: _Run) -> str:
	listed = version_control_py_module.run_git("for-each-ref", "--format=%(objectname) %(refname)", "refs/tags")
	local = {}
	for line in listed.splitlines():
		held, _, ref = line.partition(" ")
		local[ref] = held
	lacking = sorted(ref for ref, held in local.items() if run.held().get(ref) != held)
	if lacking:
		remote_repository_py_module.push_refs(run.remote, refs=lacking)
	run.pushed["tags"] = sorted(ref.removeprefix("refs/tags/") for ref in local)
	return _DONE if lacking else _ALREADY


def _set_settings(run: _Run) -> str:
	return _DONE if remote_repository_py_module.set_merge_settings(run.remote) else _ALREADY


def _check_token(run: _Run) -> str:
	refused = [
		read for read in remote_repository_py_module.check_make_a_landing_access(run.remote) if not read["ok"]
	]
	if refused:
		permissions = [read["permission"] for read in refused if read["permission"]]
		raise _Halted(
			" ".join(
				f"The token could not read {read['reads']}, which `@Make a Landing` does: {read['said']}."
				for read in refused
			),
			permission=", ".join(permissions) or None,
		)
	run.notes.append(_TOKEN_READS)
	return _DONE


def _read_github_forge_branch_protection(run: _Run) -> str:
	run.github_forge_branch_protection = github_forge_py_module.read_github_forge_branch_protection(run.remote, version_control_branch=_STAGING_BRANCH)
	if run.github_forge_branch_protection["offered"]:
		run.notes.append(
			"GitHub offers `@GitHub Forge - Branch Protection` for this repository on this account. "
			"`@Create a Remote Repository` sets no protection."
		)
	else:
		run.notes.append(
			"GitHub offers no `@GitHub Forge - Branch Protection` for this repository on this account. It said: "
			f"\"{run.github_forge_branch_protection['said']}\" Nothing on GitHub holds a `@Staging Pull Request` back, so the "
			"wait of `@Make a Landing` for the `@Remote Quality Gate` is the only hold."
		)
	return _DONE


def _unfinished(result: dict, *, run: _Run, step: str, halted: _Halted) -> dict:
	run.states[step] = _FAILED
	done = [_STEPS[name][0] for name in _STEPS if run.states.get(name) in (_DONE, _ALREADY)]
	left = [_STEPS[name][1] for name in _STEPS if run.states.get(name) not in (_DONE, _ALREADY)]
	steps = _listed(run.states)
	failed = next(entry for entry in steps if entry["step"] == step)
	failed["reason"] = str(halted)
	failed["permission"] = halted.permission
	return _refused(
		result,
		status="unfinished",
		reason=(
			f"The repository at {result['address']} is left as it is. Done: {'; '.join(done)}. "
			f"Not done: {'; '.join(left)}. Run `@Create a Remote Repository Py Script Wrapper` again to finish what is left, once "
			f"what stopped it is put right. It stopped where {_STEPS[step][1]}: {halted}"
		),
		steps=steps,
		pushed=run.pushed,
		github_forge_branch_protection=run.github_forge_branch_protection,
		notes=run.notes,
	)


def _listed(states: dict[str, str]) -> list[dict]:
	return [{"step": step, "state": states.get(step, _WAITING)} for step in _STEPS]


def _named(remote: github_forge_py_module.Remote) -> dict:
	return {
		"name": remote.repo,
		"repository": f"{remote.owner}/{remote.repo}",
		"address": remote.address.removesuffix(".git"),
	}


def _add_origin(address: str) -> str | None:
	added = version_control_py_module.run_git_raw("remote", "add", _REMOTE, address)
	return None if added.returncode == 0 else _git_said(added)


def _git_said(result: subprocess.CompletedProcess[str]) -> str:
	return " ".join((result.stderr or result.stdout).split())


def _made() -> str | None:
	found = version_control_py_module.run_git_raw("config", "--local", "--get", _MADE_KEY)
	return (found.stdout.strip() or None) if found.returncode == 0 else None


def _refused(base: dict, *, status: str, reason: str, **extra: object) -> dict:
	return {**base, "ok": False, "status": status, "reason": reason, **extra}


def _commit(name: str) -> str | None:
	result = version_control_py_module.run_git_raw("rev-parse", "-q", "--verify", f"{name}^{{commit}}")
	return result.stdout.strip() if result.returncode == 0 else None
