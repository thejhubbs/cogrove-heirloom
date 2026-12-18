from collections.abc import Callable
from pathlib import Path

import py_bootstrap
import create_a_grove_py_module
import install_what_arrived_py_module
import orchard_py_module
import py_lib_py_module
import stub_artifacts_py_module
import grove_version_control_py_module
import version_control_py_module


# Each `@Py Module` this one calls is imported above, so it is loaded before the
# `@Heirloom - Channel` moves. Once that has moved, the files on disk are the newer
# ones, and each `@Py Script` is run by a new process, which reads those.

_REMOTE = version_control_py_module.REMOTE_NAME
_PY_SCRIPT = "sync_heirloom_py_script"
# A sync can bring months of history, so the remote is given longer than
# `@Bring Staging In` gives it.
_FETCH_SECONDS = 300
# How many names a sentence holds before it says how many more there are.
_NAMED = 10

_CHECK = "check_a_grove_py_script"
_CHECK_OK = "ok"


def sync_heirloom(*, run_in_grove: Callable[..., dict] | None = None) -> dict:
	run_in_grove = run_in_grove or create_a_grove_py_module.run_py_script
	elsewhere = _elsewhere()
	if elsewhere is not None:
		return elsewhere
	root = py_bootstrap.GROVE_FOLDER_ROOT
	version_control_branch = version_control_py_module.current_version_control_branch()
	head = _head()
	base: dict = {"heirloom": str(root), "version_control_branch": version_control_branch, "head": head}
	if version_control_branch not in orchard_py_module.HEIRLOOM_CHANNELS:
		on = f"on `{version_control_branch}`" if version_control_branch else "on no `@Version Control Branch`"
		return _refused(
			base,
			status="no_heirloom_channel",
			reason=(
				f"This `@Heirloom` is {on}, and an `@Heirloom` follows the `@Main Branch` or the "
				"`@Staging Branch`, so there is no `@Heirloom - Channel` to bring up to date. Nothing changed. "
				"`@Install a Grove` puts an `@Heirloom` on its `@Heirloom - Channel`."
			),
		)
	if not version_control_py_module.has_remote():
		return _refused(
			base,
			status="no_remote",
			reason=(
				f"This `@Heirloom` has no remote named `{_REMOTE}`, so there is nothing for it to "
				"follow. An `@Heirloom` is a clone of the official remote. Nothing changed."
			),
		)
	tracking = f"refs/remotes/{_REMOTE}/{version_control_branch}"
	said = version_control_py_module.fetch(
		f"refs/heads/{version_control_branch}:{tracking}", seconds=_FETCH_SECONDS
	)
	if said is not None:
		return _refused(
			base,
			status="unreachable",
			reason=(
				f"The official remote gave nothing for `{version_control_branch}`, so nothing changed: {said}"
			),
		)
	remote = version_control_py_module.commit_of(tracking)
	if remote is None:
		raise RuntimeError(f"the fetch left no commit at {tracking}, and nothing moved")
	base["remote"] = remote

	parted = _not_as_cloned(base, head=head, remote=remote)
	if parted is not None:
		return parted
	if remote == head:
		return {**base, "ok": True, "status": "current"}
	blocked = _in_the_way(base, old=head, new=remote)
	if blocked is not None:
		return blocked

	# Read before the `@Heirloom - Channel` moves, while the code that reads it and the
	# files it reads are still the same commit.
	before = _check(run_in_grove, root=root)
	moved = version_control_py_module.run_git_raw(
		"merge", "--ff-only", "--no-overwrite-ignore", "-q", remote
	)
	if moved.returncode != 0:
		raise RuntimeError(
			"git did not move the `@Heirloom - Channel`, and nothing changed: "
			f"{' '.join((moved.stderr or moved.stdout).split())}"
		)
	try:
		return _carried(
			base,
			old=head,
			before=before,
			run_in_grove=run_in_grove,
		)
	except Exception as exc:
		raise RuntimeError(
			f"The `@Heirloom` moved from {head} to {remote} on `{version_control_branch}`, and what followed "
			f"the move stopped: {type(exc).__name__}: {exc}"
		) from exc


# ---------------------------------------------------------------------------
# Before the Move
# ---------------------------------------------------------------------------

def _elsewhere() -> dict | None:
	folder = py_lib_py_module.primary_grove_folder()
	place, orchard = orchard_py_module.orchard_place()
	in_work_grove = py_lib_py_module.is_work_grove()
	if place == orchard_py_module.HEIRLOOM_GROVE and not in_work_grove:
		return None
	if place == orchard_py_module.HEIRLOOM_GROVE:
		reason = (
			f"{py_bootstrap.GROVE_FOLDER_ROOT} is a `@Work Grove`, and a sync moves the `@Heirloom`'s own "
			f'folder alone: {folder}. Nothing changed. Run it there: pycli -C "{folder}" {_PY_SCRIPT}'
		)
	elif place == orchard_py_module.INSIDE_GROVES:
		heirloom = orchard_py_module.heirloom_folder(orchard)
		reason = (
			f"{folder.name} is a `@Grove` where work is made, and "
			"`@Sync Heirloom` moves the `@Heirloom` of an `@Orchard` alone. A `@Grove` takes in its own work with "
			"`@Bring Staging In`. Nothing changed. To bring the `@Heirloom` of this `@Orchard` up to date, run it "
			f'there: pycli -C "{heirloom}" {_PY_SCRIPT}'
		)
	else:
		reason = (
			f"{folder} sits in no `@Orchard`, so it is no `@Heirloom`, and `@Sync Heirloom` moves an "
			"`@Heirloom` alone. Nothing changed."
		)
	return _refused({}, status="not_a_heirloom", reason=reason)


def _not_as_cloned(base: dict, *, head: str, remote: str) -> dict | None:
	heirloom_channel = base["version_control_branch"]
	changed = version_control_py_module.run_git_list("diff", "HEAD", "--name-only", "--no-renames", "-z")
	commits = []
	if not version_control_py_module.is_ancestor(ancestor=head, descendant=remote):
		commits = _commits(f"{remote}..{head}")
	merge_open = version_control_py_module.merge_in_progress()
	if not (changed or commits or merge_open):
		return None
	found = []
	if commits:
		titles = [f"{commit['commit'][:8]} \"{commit['name']}\"" for commit in commits]
		found.append(
			f"`{heirloom_channel}` holds {_count(len(commits), noun='commit')} the official remote lacks: "
			f"{_named(titles)}."
		)
	if changed:
		found.append(f"These tracked files are changed: {_named(changed)}.")
	if merge_open:
		found.append("A merge is open in the folder.")
	return _refused(
		base,
		status="not_as_cloned",
		reason=(
			"This `@Heirloom` was not left as cloned, so nothing moved. "
			+ " ".join(found)
			+ " No work is made in an `@Heirloom`: what was made here is for `@The User` to carry to "
			"a `@Grove` of their own, or to drop."
		),
		commits=commits,
		changed=changed,
	)


def _in_the_way(base: dict, *, old: str, new: str) -> dict | None:
	# Git writes a tracked file over an ignored one without a word, and
	# refuses over an untracked one. Neither is ever touched here, so each is
	# named before anything moves.
	in_the_way = version_control_py_module.untracked_in_the_way(old=old, new=new)
	if not in_the_way:
		return None
	return _refused(
		base,
		status="blocked",
		reason=(
			f"The newer `@Heirloom` tracks {_count(len(in_the_way), noun='file')} at a path where this "
			"folder holds a file git does not track, and a file git does not track is never "
			f"touched, so nothing moved: {_named(in_the_way)}. Move each aside, and run again."
		),
		in_the_way=in_the_way,
	)


# ---------------------------------------------------------------------------
# After the Move
# ---------------------------------------------------------------------------

def _carried(
	base: dict,
	*,
	old: str,
	before: dict | None,
	run_in_grove: Callable[..., dict],
) -> dict:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	head = _head()
	changed = version_control_py_module.run_git_list("diff", "--name-only", "--no-renames", "-z", old, head)
	report = {
		**base,
		"was": old,
		"head": head,
		"commits": int(version_control_py_module.run_git("rev-list", "--count", f"{old}..{head}").strip()),
		"files": len(changed),
		"landings": grove_version_control_py_module.landings(since=old, until=head),
		"versions": _versions(old=old, new=head),
		"stranded_artifacts": grove_version_control_py_module.stranded_artifacts(
			old_head=old, head=head
		),
		**_artifacts_wanted(root),
	}
	arrived = install_what_arrived_py_module.install_what_arrived(root=root, run_in_grove=run_in_grove)
	report.update(
		steps=arrived["steps"],
		findings=_new_findings(before=before, after=arrived["findings"]),
		# A tracked file a step wrote, which the next sync would refuse over.
		left_changed=version_control_py_module.run_git_list("diff", "HEAD", "--name-only", "--no-renames", "-z"),
	)
	if arrived["ok"]:
		return {**report, "ok": True, "status": "synced"}
	return _refused(
		report,
		status="unfinished",
		reason=f"The `@Heirloom` moved to {head[:8]} on `{base['version_control_branch']}`. {arrived['reason']}",
	)


def _versions(*, old: str, new: str) -> list[str]:
	numbered = grove_version_control_py_module.numbered_releases(
		grove_version_control_py_module.release_tags()
	)
	passed = [
		number
		for number, commit in numbered.items()
		if commit is not None
		and version_control_py_module.is_ancestor(ancestor=commit, descendant=new)
		and not version_control_py_module.is_ancestor(ancestor=commit, descendant=old)
	]
	return [grove_version_control_py_module.release_tag(number) for number in sorted(passed)]


def _artifacts_wanted(root: Path) -> dict:
	# Read from the templates that arrived. A template the reader turns back
	# is the gate's to report, and costs the sync nothing else.
	try:
		named = stub_artifacts_py_module.named_artifacts(root=root)
	except Exception as exc:  # noqa: BLE001 - reported, and the rest of the report stands
		return {"artifacts_wanted": [], "artifacts_error": f"{type(exc).__name__}: {exc}"}
	return {"artifacts_wanted": [rel for rel in named if not (root / rel).is_file()]}


def _check(run_in_grove: Callable[..., dict], *, root: Path) -> dict | None:
	# What the folder lacks, by the `@Grove`'s own account of it. A check that
	# cannot run answers nothing, and holds up nothing.
	try:
		report = run_in_grove(_CHECK, root=root)
	except RuntimeError:
		return None
	return {check["name"]: check for check in report.get("checks", [])}


def _new_findings(*, before: dict | None, after: list[dict]) -> list[dict]:
	# What the folder lacked before the `@Heirloom - Channel` moved is no news, and stays
	# with `@The User` as it was. Only what the newer `@Heirloom` asks for is reported.
	found = []
	for check in after:
		was = (before or {}).get(check["name"])
		if was is None or (was["status"], was["detail"]) != (check["status"], check["detail"]):
			found.append({"name": check["name"], "status": check["status"], "detail": check["detail"]})
	return found


# ---------------------------------------------------------------------------
# Reading and Saying
# ---------------------------------------------------------------------------

def _refused(base: dict, *, status: str, reason: str, **extra: object) -> dict:
	return {**base, "ok": False, "status": status, "reason": reason, **extra}


def _head() -> str:
	return version_control_py_module.run_git("rev-parse", "HEAD").strip()


def _commits(span: str) -> list[dict]:
	listed = version_control_py_module.run_git("log", "--format=%H%x00%s", span)
	commits = []
	for line in listed.splitlines():
		sha, _, subject = line.partition("\0")
		commits.append({"commit": sha, "name": subject})
	return commits


def _count(number: int, *, noun: str) -> str:
	return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _named(names: list[str]) -> str:
	if len(names) <= _NAMED:
		return ", ".join(names)
	return f"{', '.join(names[:_NAMED])}, and {len(names) - _NAMED} more"
