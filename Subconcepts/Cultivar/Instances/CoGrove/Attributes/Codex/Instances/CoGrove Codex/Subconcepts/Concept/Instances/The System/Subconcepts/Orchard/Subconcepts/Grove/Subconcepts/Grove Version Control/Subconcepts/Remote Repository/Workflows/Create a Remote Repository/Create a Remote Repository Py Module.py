from collections.abc import Callable
from dataclasses import dataclass, field

import forge_check_py_module
import forge_repository_py_module
import version_control_repository_py_module
import version_control_forge_py_module
import orchard_py_module
import remote_repository_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module


_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_PENDING_REMOTE = "create-a-remote-repository.made"
_REMOTE = version_control_remote_py_module.REMOTE_NAME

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
	"branch_protection": ("what the account refuses is read", "what the account refuses is not read"),
}

# Each `@Version Control Branch` a `@Remote Repository` is given, as a refusal names it.
_VERSION_CONTROL_BRANCHES = {_MAIN_BRANCH: "`@Main Branch`", _STAGING_BRANCH: "`@Staging Branch`"}

_CHECKS = (
	"The `@Remote Quality Gate` runs for each `@Staging Pull Request` and each push to "
	f"the `@Staging Branch`, including the first. {forge_check_py_module.USAGE}"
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
	remote: version_control_forge_py_module.Remote
	states: dict[str, str]
	pushed: dict = field(default_factory=dict)
	branch_protection: dict | None = None
	notes: list[str] = field(default_factory=list)
	_held: version_control_remote_py_module.RemoteNames | None = None

	def held(self) -> version_control_remote_py_module.RemoteNames:
		# Asked of the remote once, so a run pushes only what it lacks.
		if self._held is None:
			self._held = remote_repository_py_module.published_names(self.remote)
		return self._held


def create_a_remote_repository(*, name: str | None = None) -> dict:
	grove = py_lib_py_module.primary_grove_folder()
	base: dict = {"grove": grove.name}
	asked = (name or "").strip() or None
	if orchard_py_module.is_heirloom():
		return py_lib_py_module.refused(
			base,
			status="heirloom",
			reason=(
				"This folder is the `@Heirloom` of the `@Orchard`, and it is left as cloned: its remote is "
				"the official one, and it is given no other. Nothing was made."
			),
		)
	made = version_control_repository_py_module.local_setting(_PENDING_REMOTE)
	if made is None and version_control_remote_py_module.has_remote():
		return py_lib_py_module.refused(
			base,
			status="has_remote",
			reason=(
				f"This `@Grove` already has a remote named `{_REMOTE}`. "
				"Nothing was made."
			),
		)
	missing = [version_control_branch for version_control_branch in (_MAIN_BRANCH, _STAGING_BRANCH) if version_control_branch_py_module.branch_commit(version_control_branch) is None]
	if missing:
		named = " and no ".join(_VERSION_CONTROL_BRANCHES[version_control_branch] for version_control_branch in missing)
		return py_lib_py_module.refused(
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
	problem = forge_repository_py_module.name_problem(name)
	if problem is not None:
		return py_lib_py_module.refused(
			base,
			status="bad_name",
			reason=f"{problem} Give another name with `--name`. Nothing was made.",
		)
	try:
		remote = forge_repository_py_module.create_repository(name=name)
	except version_control_forge_py_module.SignInRequired as exc:
		return py_lib_py_module.refused(
			base,
			status="no_token",
			reason=(
				f"This `@Grove` has no token to make a repository with: {exc}. "
				"Nothing was made."
			),
		)
	except version_control_forge_py_module.NameTaken as exc:
		return py_lib_py_module.refused(
			base,
			status="name_taken",
			reason=(
				f"The forge made no repository named `{name}`. {exc}. Give another name with `--name`. "
				"Nothing was made."
			),
		)
	except version_control_forge_py_module.Refused as exc:
		return py_lib_py_module.refused(
			base,
			status="forge_refused",
			reason=f"The `@Grove` was given no remote, and nothing was pushed. {exc}",
			permission=exc.permission,
		)
	run = _Run(remote=remote, states={"repository": _DONE})
	result = {**base, **_named(remote), "private": True}
	# Written before anything else is tried, so a run that is cut off after
	# this line is still found by the next.
	try:
		version_control_repository_py_module.set_local_setting(_PENDING_REMOTE, value=remote.address)
	except RuntimeError as exc:
		return py_lib_py_module.refused(
			result,
			status="unfinished",
			reason=(
				f"The forge made the repository at {result['address']}, and this `@Machine` could not write "
				"it to the local settings of the `@Grove`, so nothing else was done and a run made "
				f"again will not find it. The repository is left as it is. {exc}"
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
	if not version_control_remote_py_module.has_remote():
		added = _add_origin(made)
		if added is not None:
			return py_lib_py_module.refused(
				base,
				status="unfinished",
				reason=(
					f"An earlier run made the repository at {version_control_remote_py_module.display_address(made)}, and `{_REMOTE}` "
					f"could not be added for it: {added}"
				),
			)
		states["origin"] = _DONE
	else:
		states["origin"] = _ALREADY
	try:
		remote = remote_repository_py_module.open_remote()
	except version_control_forge_py_module.SignInRequired as exc:
		return py_lib_py_module.refused(
			base,
			status="no_token",
			reason=(
				f"This `@Grove` has no token to finish its remote with: {exc}. Nothing "
				"more was done."
			),
		)
	except version_control_forge_py_module.UnsupportedHost:
		remote = None
	if remote is None or remote.address.lower() != made.lower():
		return py_lib_py_module.refused(
			base,
			status="has_remote",
			reason=(
				f"An earlier run made the repository at {version_control_remote_py_module.display_address(made)} and did not finish "
				f"it, and `{_REMOTE}` now names another place, so this run touches neither. "
				"Nothing was pushed."
			),
		)
	result = {**base, **_named(remote)}
	if asked is not None and asked != remote.repo:
		return py_lib_py_module.refused(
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
		"branch_protection": _read_branch_protection,
	}
	for step, act in acts.items():
		try:
			run.states[step] = act(run)
		except version_control_forge_py_module.Refused as exc:
			return _unfinished(
				result, run=run, step=step, halted=_Halted(str(exc), permission=exc.permission)
			)
		except _Halted as halted:
			return _unfinished(result, run=run, step=step, halted=halted)
	# Nothing is left, so the next run is told that this `@Grove` has a remote.
	try:
		version_control_repository_py_module.set_local_setting(_PENDING_REMOTE, value=None)
	except RuntimeError as exc:
		run.notes.append(f"The remote is ready but this `@Machine` still marks setup as unfinished. {exc}")
	run.notes.append(_CHECKS)
	return {
		**result,
		"ok": True,
		"status": status,
		"steps": _listed(run.states),
		"pushed": run.pushed,
		"branch_protection": run.branch_protection,
		"notes": run.notes,
	}


def _push_version_control_branch(run: _Run, *, step: str, version_control_branch: str) -> str:
	# The `@Main Branch` goes first and alone, so it becomes the default of the `@Remote Repository`.
	commit = version_control_branch_py_module.branch_commit(version_control_branch)
	if commit is None:
		raise _Halted(f"{version_control_branch} is no longer here")
	state = _ALREADY
	if run.held().branches.get(version_control_branch) != commit:
		remote_repository_py_module.publish_names(run.remote, branches={version_control_branch: commit}, tags={}, first_push=True)
		state = _DONE
	run.pushed[step] = commit
	return state


def _push_tags(run: _Run) -> str:
	local = version_control_py_module.tags()
	lacking = sorted(name for name, held in local.items() if run.held().tags.get(name) != held)
	if lacking:
		remote_repository_py_module.publish_names(run.remote, branches={}, tags=dict.fromkeys(lacking), first_push=True)
	run.pushed["tags"] = sorted(local)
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


def _read_branch_protection(run: _Run) -> str:
	run.branch_protection = forge_repository_py_module.branch_protection(run.remote, version_control_branch=_STAGING_BRANCH)
	if run.branch_protection["offered"]:
		run.notes.append(
			"The forge offers `@Forge Repository - Branch Protection` for this repository on this account. "
			"`@Create a Remote Repository` sets no protection."
		)
	else:
		run.notes.append(
			"The forge offers no `@Forge Repository - Branch Protection` for this repository on this account. It said: "
			f"\"{run.branch_protection['said']}\" Nothing on the forge holds a `@Staging Pull Request` back, so the "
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
	return py_lib_py_module.refused(
		result,
		status="unfinished",
		reason=(
			f"The repository at {result['address']} is left as it is. Done: {'; '.join(done)}. "
			f"Not done: {'; '.join(left)}. Run `@Create a Remote Repository Py Script Wrapper` again to finish what is left, once "
			f"what stopped it is put right. It stopped where {_STEPS[step][1]}: {halted}"
		),
		steps=steps,
		pushed=run.pushed,
		branch_protection=run.branch_protection,
		notes=run.notes,
	)


def _listed(states: dict[str, str]) -> list[dict]:
	return [{"step": step, "state": states.get(step, _WAITING)} for step in _STEPS]


def _named(remote: version_control_forge_py_module.Remote) -> dict:
	return {
		"name": remote.repo,
		"repository": f"{remote.owner}/{remote.repo}",
		"address": version_control_remote_py_module.display_address(remote.address),
	}


def _add_origin(address: str) -> str | None:
	try:
		version_control_remote_py_module.add_remote(_REMOTE, address=address)
	except RuntimeError as exc:
		return str(exc)
	return None
