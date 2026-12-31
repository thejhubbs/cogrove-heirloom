import py_bootstrap
import forge_pull_request_py_module
import version_control_forge_py_module
import remote_repository_py_module
import py_cli_py_module
import py_lib_py_module
import quality_gate_py_module
import readme_py_module
from mdai_file_py_module import MdaiError
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module
import work_grove_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_VERSION_CONTROL_BRANCHES = (
	grove_version_control_py_module.MAIN_BRANCH,
	grove_version_control_py_module.STAGING_BRANCH,
	grove_version_control_py_module.DEV_BRANCH,
)
_INSTALL = "install_dependencies_py_script"


def make_a_landing(
	*, name: str | None = None, title: str | None = None, summary: str | None = None
) -> dict:
	head = version_control_py_module.current_commit()
	staging_branch = grove_version_control_py_module.staging_branch_commit()
	if staging_branch is None:
		raise RuntimeError("this `@Grove` has no `@Staging Branch`")
	base = {
		"version_control_branch": version_control_branch_py_module.current_version_control_branch(),
		"staging_branch": staging_branch,
		"head": head,
		"waiting": _waiting(staging_branch=staging_branch, head=head),
	}
	if work_grove_py_module.is_trial_work_grove_branch(base["version_control_branch"]):
		return py_lib_py_module.refused(
			base,
			reason=(
				"This folder is a `@Trial Work Grove`, and a trial makes no `@Landing`, so the `@Staging Branch` did not move. "
				"Write what it proved in the folder your work belongs in, and `@Commit a Writeset` it there."
			),
		)
	if py_bootstrap.CALL_COMMIT is not None and py_bootstrap.CALL_COMMIT != head:
		return py_lib_py_module.refused(
			base, status="changed",
			reason="The commit changed before the review began. Run `@Make a Landing` again.",
		)
	in_the_way = _in_the_way(base)
	if in_the_way is not None:
		return in_the_way
	staging_changeset = _staging_changeset(base, name=name, title=title, summary=summary)
	if not staging_changeset["ok"]:
		return staging_changeset
	# Asked before the install and the gate run, and of this `@Machine` alone, so a `@Grove` that
	# cannot open a `@Staging Pull Request` learns it at once and nothing is pushed.
	remote = None
	try:
		has_remote = version_control_remote_py_module.has_remote()
	except RuntimeError as exc:
		return py_lib_py_module.refused(base, reason=f"Could not tell where to land. Nothing moved. {exc}")
	if has_remote:
		try:
			remote = remote_repository_py_module.open_remote()
		except version_control_forge_py_module.SignInRequired as exc:
			return py_lib_py_module.refused(
				base,
				reason=(
					f"You have {_count(base)} to land, and this `@Grove` has a "
					f"remote and no token to open a `@Staging Pull Request` with: {exc}. Nothing was pushed."
				),
			)
		except version_control_forge_py_module.UnsupportedHost as exc:
			return py_lib_py_module.refused(
				base,
				reason=(
					f"You have {_count(base)} to land, and the remote of this "
					f"`@Grove` takes no `@Staging Pull Request` from here: {exc}. Nothing was pushed."
				),
			)
		except RuntimeError as exc:
			return py_lib_py_module.refused(base, reason=f"Could not read the remote address. Nothing was pushed. {exc}")

	not_installed = _install(base)
	if not_installed is not None:
		return not_installed

	try:
		changed = readme_py_module.write()
	except (MdaiError, ValueError, OSError, RuntimeError) as exc:
		return py_lib_py_module.refused(base, status="readme_failed", reason=f"Writing README.md failed before the `@Quality Gate`: {exc}")
	if changed:
		return py_lib_py_module.refused(
			base,
			status="readme_changed",
			reason="The application changed README.md. `@Commit a Writeset` it and run `@Make a Landing` again.",
			uncommitted=["README.md"],
		)

	gate = quality_gate_py_module.run()
	if gate.get("commit") != head or gate.get("tier") != "full":
		return py_lib_py_module.refused(
			base, status="changed",
			reason="The full `@Quality Gate` has no verdict for this commit. Run `@Make a Landing` again.",
		)
	if not gate["ok"]:
		return py_lib_py_module.refused(
			base,
			status="red",
			reason="The `@Quality Gate` is red, so the `@Staging Branch` did not move.",
			findings=[finding for finding in gate["findings"] if finding["severity"] == "error"],
		)
	uncommitted = version_control_py_module.uncommitted_paths()
	if version_control_py_module.current_commit() != head or uncommitted or version_control_py_module.merge_in_progress():
		return py_lib_py_module.refused(
			base,
			status="changed",
			reason=(
				"The folder changed while the `@Quality Gate` ran, so it no longer speaks for "
				"the folder and the `@Staging Branch` did not move. Run `@Make a Landing` again."
			),
			uncommitted=uncommitted,
		)
	if remote is not None:
		return _land_on_remote(base, staging_changeset=staging_changeset, remote=remote)

	try:
		landing = version_control_branch_py_module.integrate_branch(
			_STAGING_BRANCH,
			expected=staging_branch,
			commit=head,
			title=staging_changeset["title"],
			summary=staging_changeset["summary"],
		)
	except RuntimeError as exc:
		return py_lib_py_module.refused(base, status="staging_branch_refused", reason=f"The `@Staging Branch` did not move. {exc}")
	return {**base, "ok": True, "status": "landed", "staging_branch": landing, "name": staging_changeset["name"]}


def _land_on_remote(
	base: dict, *, staging_changeset: dict, remote: version_control_forge_py_module.Remote
) -> dict:
	head = base["head"]
	name = staging_changeset["name"]
	try:
		remote_repository_py_module.publish_names(remote, branches={name: head}, tags={})
	except version_control_forge_py_module.Refused as exc:
		return py_lib_py_module.refused(
			base,
			status="not_pushed",
			reason=(
				f"The `@Staging Changeset` was not pushed to the remote as `{name}`, so no `@Staging Pull Request` "
				f"was opened and the `@Staging Branch` did not move: {exc}"
			),
			name=name,
		)
	opened: dict = {"name": name}
	try:
		if not remote_repository_py_module.includes_staging(remote, commit=head):
			return _moved(base, opened=opened)
		staging_pull_request = remote_repository_py_module.open_staging_pull_request(
			remote, name=name, title=staging_changeset["title"], summary=staging_changeset["summary"]
		)
		opened["staging_pull_request"] = staging_pull_request["address"]
		remote_quality_gate = remote_repository_py_module.wait_for_remote_quality_gate(
			remote, staging_pull_request=staging_pull_request, commit=head
		)
		opened.update(retried=remote_quality_gate["retried"], run=remote_quality_gate["run"])
		held = _held_by_remote_quality_gate(base, opened=opened, remote_quality_gate=remote_quality_gate)
		if held is not None:
			return held
		# Asked again, since another `@Landing` can be made while the `@Remote Quality Gate` runs.
		if not remote_repository_py_module.includes_staging(remote, commit=head):
			return _moved(base, opened=opened)
	except version_control_forge_py_module.Refused as exc:
		return py_lib_py_module.refused(
			base,
			reason=f"The forge stopped `@Make a Landing`, and the `@Staging Branch` did not move. {exc}",
			**opened,
		)
	try:
		landing = forge_pull_request_py_module.merge(
			remote,
			pull_request=staging_pull_request,
			commit=head,
			title=staging_changeset["title"],
			message=staging_changeset["summary"],
		)
	except version_control_forge_py_module.Refused as exc:
		return py_lib_py_module.refused(
			base,
			reason=(
				"The `@Remote Quality Gate` is green and the forge refused the merge, so the "
				f"`@Staging Branch` did not move. {exc}"
			),
			**opened,
		)
	landed = {**base, "ok": True, "status": "landed", "staging_branch": landing, **opened}
	# The `@Landing` is made on the `@Remote Repository`, and the `@Staging Branch` on this
	# `@Machine` follows it. A fetch that fails takes nothing back.
	try:
		remote_repository_py_module.follow_staging_branch(remote)
	except version_control_forge_py_module.Refused as exc:
		return {
			**landed,
			"fetched": False,
			"fetch_error": (
				"The `@Staging Changeset` landed on the remote, and the `@Staging Branch` on this "
				f"`@Machine` did not follow it: {exc}"
			),
		}
	return {**landed, "fetched": True}


def _install(base: dict) -> dict | None:
	# In a process of its own, since the install can replace the `.venv` this one runs in.
	try:
		py_cli_py_module.run_py_script(_INSTALL, root=py_bootstrap.GROVE_FOLDER_ROOT)
	except (RuntimeError, OSError) as exc:
		said = " ".join(py_lib_py_module.said(exc).split())
		return py_lib_py_module.refused(
			base,
			status="install_failed",
			reason=(
				f"You have {_count(base)} to land, and `@Install Dependencies` failed, so the "
				f"`@Quality Gate` did not run and the `@Staging Branch` did not move: {said}"
			),
		)
	# Nothing was uncommitted before the install, so each file listed now is one the
	# install wrote from the declarations the `@Staging Changeset` holds.
	uncommitted = version_control_py_module.uncommitted_paths()
	if not uncommitted:
		return None
	return py_lib_py_module.refused(
		base,
		status="install_changed",
		reason=(
			f"You have {_count(base)} to land, and `@Install Dependencies` changed files the "
			"`@Staging Changeset` does not hold, so the `@Quality Gate` did not run and the "
			"`@Staging Branch` did not move. `@Commit a Writeset` them, then run `@Make a Landing` again: "
			+ ", ".join(uncommitted)
		),
		uncommitted=uncommitted,
	)


def _held_by_remote_quality_gate(base: dict, *, opened: dict, remote_quality_gate: dict) -> dict | None:
	state = remote_quality_gate["state"]
	if state == "green":
		return None
	if state == "red":
		steps = [
			f"{step['job']}, {step['step']}" if step["step"] else f"{step['job']}, in no step"
			for step in remote_quality_gate["failed_steps"]
		]
		named = (
			"It failed in " + "; ".join(steps) + "."
			if steps
			else "The forge named no failed step."
		)
		return py_lib_py_module.refused(
			base,
			status="remote_quality_gate_red",
			reason=(
				f"The `@Remote Quality Gate` ended in `{remote_quality_gate['conclusion']}`, so the "
				f"`@Staging Branch` did not move. {named}"
			),
			conclusion=remote_quality_gate["conclusion"],
			failed_steps=remote_quality_gate["failed_steps"],
			**opened,
		)
	if state == "not_started":
		tried = (
			"A second request for a run also went unanswered."
			if remote_quality_gate["retried"]
			else "No run came for its commit."
		)
		return py_lib_py_module.refused(
			base,
			reason=f"The `@Remote Quality Gate` has not started, so the `@Staging Branch` did not move. {tried}",
			**opened,
		)
	return py_lib_py_module.refused(
		base,
		status="remote_quality_gate_running",
		reason=(
			"The `@Remote Quality Gate` was still running when the wait ended, so the "
			"`@Staging Branch` did not move. Run `@Make a Landing` again to read it."
		),
		**opened,
	)


def _moved(base: dict, *, opened: dict) -> dict:
	return py_lib_py_module.refused(
		base,
		status="behind",
		reason=(
			f"You have {_count(base)} to land, and the `@Staging Branch` moved on the "
			"remote, so this folder no longer holds it. Run `@Bring Staging In` first."
		),
		**opened,
	)


def _staging_changeset(base: dict, *, name: str | None, title: str | None, summary: str | None) -> dict:
	# The `@Staging Changeset` of a `@Work Grove` is named by the `@Work Grove - Branch`. The
	# `@Dev Branch` is shared by each one made in the `@Grove`, so each is given its name.
	version_control_branch = base["version_control_branch"]
	name = (name or "").strip()
	title = (title or "").strip()
	summary = (summary or "").strip()
	if py_lib_py_module.is_work_grove() and version_control_branch is not None:
		if name and name != version_control_branch:
			return _unnamed(
				base,
				said=f"is named by the `@Work Grove - Branch`, `{version_control_branch}`, since this folder is a `@Work Grove`. Run again without a name",
			)
		name = version_control_branch
	elif not name:
		return _unnamed(base, said="has no name. Run again with a name, a title and a summary")
	elif name in _VERSION_CONTROL_BRANCHES or not version_control_branch_py_module.valid_branch_name(name):
		return _unnamed(
			base,
			said=f"cannot be named `{name}`: its name must suit a `@Version Control Branch`, and none of "
			f"{', '.join(f'`{version_control_branch}`' for version_control_branch in _VERSION_CONTROL_BRANCHES)}. Run again with another name",
		)
	if not title:
		return _unnamed(base, said="has no title. Run again with one")
	fault = grove_version_control_py_module.title_fault(title)
	if fault is not None:
		return _unnamed(base, said=f"has a title that does not fit: {fault}. Run again with another")
	if not summary:
		return _unnamed(base, said="has no summary. Run again with one")
	return {"ok": True, "name": name, "title": title, "summary": summary}


def _unnamed(base: dict, *, said: str) -> dict:
	return py_lib_py_module.refused(
		base,
		status="unnamed",
		reason=f"You have {_count(base)} to land, and the `@Staging Changeset` {said}.",
	)


def _in_the_way(base: dict) -> dict | None:
	head = base["head"]
	staging_branch = base["staging_branch"]
	if not base["waiting"]:
		return {**base, "ok": True, "status": "nothing_waiting"}
	if version_control_py_module.merge_in_progress():
		return py_lib_py_module.refused(
			base,
			reason=(
				f"You have {_count(base)} to land, and a merge is open in "
				"this folder. Conclude or abort it first."
			),
		)
	if not version_control_py_module.is_ancestor(ancestor=staging_branch, descendant=head):
		return py_lib_py_module.refused(
			base,
			status="behind",
			reason=(
				f"You have {_count(base)} to land, and the `@Version Control Branch` this `@Grove` is on "
				"lacks something the `@Staging Branch` holds. Run `@Bring Staging In` first."
			),
		)
	uncommitted = version_control_py_module.uncommitted_paths()
	if uncommitted:
		return py_lib_py_module.refused(
			base,
			reason=(
				f"You have {_count(base)} to land, and these files are "
				"uncommitted. `@Commit a Writeset` them first: " + ", ".join(uncommitted)
			),
			uncommitted=uncommitted,
		)
	return None


def _count(base: dict) -> str:
	count = len(base["waiting"])
	return f"{count} commit{'' if count == 1 else 's'}"


def _waiting(*, staging_branch: str, head: str) -> list[dict]:
	return [
		{"sha": commit, "subject": title}
		for commit, title in version_control_py_module.commits(since=staging_branch, until=head)
	]
