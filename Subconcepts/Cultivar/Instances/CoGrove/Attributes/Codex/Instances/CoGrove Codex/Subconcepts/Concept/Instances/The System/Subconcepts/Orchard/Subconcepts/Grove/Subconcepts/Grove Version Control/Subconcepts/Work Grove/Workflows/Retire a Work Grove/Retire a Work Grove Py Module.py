import hashlib
import json
import os
from pathlib import Path

import artifact_history_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_worktree_py_module
import work_grove_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_CHUNK = 1 << 20
_TOKEN_LENGTH = 16

_PRIMARY_GROVE_ONLY = "primary_grove_only"
_WORK_GROVE_ONLY = "work_grove_only"
_CHANGED = "changed"


class RetireAWorkGroveError(RuntimeError):
	pass


def _names(name: str, *, root: Path | None) -> dict:
	try:
		work_grove_branch = work_grove_py_module.work_grove_branch(name)
		folder = work_grove_py_module.work_grove_folder(name, root=root)
	except ValueError as exc:
		raise RetireAWorkGroveError(str(exc)) from exc
	return {
		"name": name,
		"work_grove_branch": work_grove_branch,
		"work_grove": str(folder),
		"primary_grove_folder": str(py_lib_py_module.primary_grove_folder(root=root)),
	}


def _refused(base: dict, *, status: str, reason: str, **extra) -> dict:
	return {**base, **extra, "ok": False, "status": status, "reason": reason}


# ---------------------------------------------------------------------------
# What differs between the two folders' @Artifacts
# ---------------------------------------------------------------------------

def _by_artifact(folder: Path) -> dict[str, list[str]]:
	held: dict[str, list[str]] = {}
	for path in work_grove_py_module.artifact_files(folder):
		_concept, artifact = work_grove_py_module.artifact_of(path)
		held.setdefault(artifact, []).append(path)
	return held


def _same_bytes(first: Path, *, second: Path) -> bool:
	# Contents alone decide: a copy keeps its timestamp, and an edit of the
	# same length can keep its size.
	if first.stat().st_size != second.stat().st_size:
		return False
	with first.open("rb") as one, second.open("rb") as other:
		while True:
			chunk = one.read(_CHUNK)
			if chunk != other.read(_CHUNK):
				return False
			if not chunk:
				return True


def _changed_files(*, grove: Path, folder: Path, grove_files: list[str], work_grove_files: list[str]) -> list[dict]:
	files: list[dict] = []
	for path in sorted(set(grove_files) | set(work_grove_files)):
		if path not in work_grove_files:
			files.append({"path": path, "differs": _PRIMARY_GROVE_ONLY})
		elif path not in grove_files:
			files.append({"path": path, "differs": _WORK_GROVE_ONLY})
		elif not _same_bytes(grove / path, second=folder / path):
			files.append({"path": path, "differs": _CHANGED})
	return files


def _differences(*, grove: Path, folder: Path) -> list[dict]:
	in_grove = _by_artifact(grove)
	in_work_grove = _by_artifact(folder)
	differences: list[dict] = []
	for artifact in sorted(set(in_grove) | set(in_work_grove)):
		if artifact not in in_work_grove:
			differences.append({"artifact": artifact, "differs": _PRIMARY_GROVE_ONLY})
		elif artifact not in in_grove:
			differences.append({"artifact": artifact, "differs": _WORK_GROVE_ONLY})
		else:
			files = _changed_files(
				grove=grove,
				folder=folder,
				grove_files=in_grove[artifact],
				work_grove_files=in_work_grove[artifact],
			)
			if files:
				differences.append({"artifact": artifact, "differs": _CHANGED, "files": files})
	return differences


def _file_digest(path: Path) -> str:
	digest = hashlib.sha256()
	with path.open("rb") as handle:
		for chunk in iter(lambda: handle.read(_CHUNK), b""):
			digest.update(chunk)
	return digest.hexdigest()


def _settled_token(differences: list[dict], *, grove: Path, folder: Path) -> str | None:
	# The token stands for this listing and the contents behind it, so an
	# edit made after the `@Agent` read the listing calls for a new reading.
	if not differences:
		return None
	digest = hashlib.sha256(json.dumps(differences, sort_keys=True).encode("utf-8"))
	for side in (grove, folder):
		for artifact in (each["artifact"] for each in differences):
			if not (side / artifact).exists():
				continue
			files = [artifact] if (side / artifact).is_file() else sorted(
				(Path(parent) / name).relative_to(side).as_posix()
				for parent, _children, names in os.walk(side / artifact)
				for name in names
			)
			for path in files:
				digest.update(f"{side == folder}\t{path}\t{_file_digest(side / path)}\n".encode("utf-8"))
	return digest.hexdigest()[:_TOKEN_LENGTH]


_NO_SNAPSHOT = (
	"This `@Work Grove` has no private snapshot, so nothing shows which copies were changed here. "
	"Treat each difference as unclear and ask `@The User` which copy holds the intended work."
)


def _snapshot(folder: Path) -> artifact_history_py_module.ArtifactSnapshot | None:
	try:
		return artifact_history_py_module.snapshot(root=folder)
	except artifact_history_py_module.NoSnapshot:
		return None


def _no_snapshot(folder: Path, *, differences: list[dict]) -> dict:
	# A `@Work Grove` planted before it kept a snapshot lists stale copies
	# beside edits. Nothing may suggest that every copy is the newer one.
	if differences and not artifact_history_py_module.snapshot_folder(root=folder).exists():
		return {"no_snapshot": _NO_SNAPSHOT}
	return {}


def artifact_differences(name: str, *, root: Path | None = None) -> dict:
	base = _names(name, root=root)
	folder = Path(base["work_grove"])
	if not folder.is_dir():
		raise RetireAWorkGroveError(f"there is no `@Work Grove` at {folder}")
	grove = Path(base["primary_grove_folder"])
	differences = _differences(grove=grove, folder=folder)
	return {
		**base,
		"ok": True,
		"status": "listed",
		"differences": differences,
		"settled": _settled_token(differences, grove=grove, folder=folder),
		**_no_snapshot(folder, differences=differences),
	}


# ---------------------------------------------------------------------------
# What would be lost
# ---------------------------------------------------------------------------

def _missing_from_staging_branch(*, grove: Path, commit: str) -> list[dict]:
	staging = version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove)
	if staging is None:
		raise RetireAWorkGroveError("The `@Staging Branch` is missing")
	return [
		{"sha": held, "subject": title}
		for held, title in version_control_py_module.commits(since=staging, until=commit, root=grove)
	]


# ---------------------------------------------------------------------------
# Retire
# ---------------------------------------------------------------------------

def _not_landed(base: dict, *, grove: Path) -> dict | None:
	commit = version_control_branch_py_module.branch_commit(base["work_grove_branch"], root=grove)
	if commit is None:
		return None
	commits = _missing_from_staging_branch(grove=grove, commit=commit)
	if not commits:
		return None
	return _refused(
		base,
		status="not_landed",
		reason=f"{base['work_grove_branch']} holds commits the `@Staging Branch` lacks. Run `@Land a Work Grove` first.",
		commits=commits,
	)


def _read(path: Path) -> bytes | None:
	return path.read_bytes() if path.is_file() else None


def _check_private_changes(*, folder: Path, grove: Path) -> None:
	# After a failed private save, the editable copies may already be
	# identical. A comparison between folders alone would let removal proceed.
	before = _snapshot(folder)
	paths = set(work_grove_py_module.artifact_files(folder))
	if before is not None:
		paths.update(before.paths())
	changed = []
	for path in sorted(paths):
		data = _read(folder / path)
		if before is not None:
			if data != before.read_bytes(path):
				changed.append(path)
		elif data is not None and data == _read(grove / path):
			# Without a snapshot, only a copy the primary folder already
			# matches can hide a failed save. Every other copy is listed.
			changed.append(path)
	problems = []
	for path in changed:
		try:
			artifact_history_py_module.check_clean([path], root=grove)
		except (ValueError, RuntimeError, OSError) as exc:
			problems.append(str(exc))
	if problems:
		raise RuntimeError(" ".join(problems))


def _held_back(base: dict, *, folder: Path, grove: Path, settled: str | None) -> dict | None:
	if version_control_py_module.merge_in_progress(root=folder):
		return _refused(
			base,
			status="merge_open",
			reason=f"A merge is open in {folder}. Conclude or abort it there first.",
		)
	uncommitted = version_control_py_module.uncommitted_paths(root=folder)
	if uncommitted:
		return _refused(
			base,
			status="uncommitted",
			reason=f"{folder} holds uncommitted work, which removing it would lose. Run `@Commit a Writeset` there, then `@Land a Work Grove`.",
			uncommitted=uncommitted,
		)
	not_landed = _not_landed(base, grove=grove)
	if not_landed is not None:
		return not_landed
	differences = _differences(grove=grove, folder=folder)
	token = _settled_token(differences, grove=grove, folder=folder)
	if token is not None and settled != token:
		said = (
			"The token passed is not this listing's: it changed since that reading, so read it again. "
			if settled is not None
			else ""
		)
		return _refused(
			base,
			status="unsettled",
			reason=(
				f"{said}Each @Artifact listed differs between {folder} and the `@Grove`, and is "
				"deleted with the `@Work Grove`. Account for each one, then pass `settled` to retire it."
			),
			differences=differences,
			settled=token,
			**_no_snapshot(folder, differences=differences),
		)
	try:
		_check_private_changes(folder=folder, grove=grove)
	except (ValueError, RuntimeError, OSError) as exc:
		return _refused(base, status="private_changes", reason=f"Check the private changes before retiring {folder}. {exc}")
	links = work_grove_py_module.outside_links(folder)
	if links:
		return _refused(
			base,
			status="linked",
			reason=f"{folder} holds a link to a folder outside it, which a removal could delete through. Remove each link first.",
			links=links,
		)
	return None


def _delete_work_grove_branch(*, grove: Path, work_grove_branch: str) -> str | None:
	commit = version_control_branch_py_module.branch_commit(work_grove_branch, root=grove)
	if commit is None:
		return None
	if _missing_from_staging_branch(grove=grove, commit=commit):
		raise RetireAWorkGroveError(f"{work_grove_branch} gained a commit the `@Staging Branch` lacks, so it was kept")
	try:
		version_control_branch_py_module.delete_branch(work_grove_branch, expected=commit, root=grove)
	except RuntimeError as exc:
		raise RetireAWorkGroveError(str(exc)) from exc
	return commit


def retire(name: str, *, settled: str | None = None, root: Path | None = None) -> dict:
	base = _names(name, root=root)
	folder = Path(base["work_grove"])
	grove = Path(base["primary_grove_folder"])
	work_grove_branch = base["work_grove_branch"]
	if version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove) is None:
		raise RetireAWorkGroveError("this `@Grove - Primary` has no `@Staging Branch` to check the `@Work Grove` against")
	if work_grove_py_module.runs_inside(folder, root=root):
		return _refused(
			base,
			status="inside",
			reason=(
				f"This run is inside {folder}, and a removal would leave its shell in a folder that is gone. Run "
				f"`pycli -C \"{grove}\" retire_a_work_grove_py_script {name}` from a shell whose folder is outside it."
			),
		)

	try:
		registered = version_control_worktree_py_module.registered_worktrees(root=grove)
	except RuntimeError as exc:
		raise RetireAWorkGroveError(str(exc)) from exc
	is_registered = folder in registered
	if is_registered and registered[folder].version_control_branch != work_grove_branch:
		raise RetireAWorkGroveError(f"{folder} is a `@Work Grove` on another `@Version Control Branch` than {work_grove_branch}; it is left alone")
	if not is_registered and version_control_branch_py_module.branch_commit(work_grove_branch, root=grove) is None:
		if folder.exists():
			return _left_over(base, folder=folder, work_grove_branch_deleted=None)
		raise RetireAWorkGroveError(f"there is no `@Work Grove` named {name}: no folder at {folder} and no {work_grove_branch}")

	# A folder that is gone, or no longer a worktree, is a retire a rerun
	# finishes: only the `@Work Grove - Branch` is left to check.
	if is_registered and folder.is_dir():
		held_back = _held_back(base, folder=folder, grove=grove, settled=settled)
	else:
		held_back = _not_landed(base, grove=grove)
	if held_back is not None:
		return held_back

	if is_registered:
		try:
			version_control_worktree_py_module.remove_worktree(folder, name=work_grove_branch, root=grove)
		except RuntimeError as exc:
			return _refused(base, status="remove_refused", reason=f"Could not remove {folder}. {exc}")
	work_grove_branch_deleted = _delete_work_grove_branch(grove=grove, work_grove_branch=work_grove_branch)
	if folder.exists():
		return _left_over(base, folder=folder, work_grove_branch_deleted=work_grove_branch_deleted)
	return {**base, "ok": True, "status": "retired", "removed": is_registered, "work_grove_branch_deleted": work_grove_branch_deleted}


def _left_over(base: dict, *, folder: Path, work_grove_branch_deleted: str | None) -> dict:
	return _refused(
		base,
		status="leftover",
		reason=(
			f"{folder} is no `@Work Grove` of the `@Grove - Primary` now, and still holds files a process kept open. "
			"Close each editor tab, terminal or program using a file or folder in it, then delete the folder."
		),
		leftover=work_grove_py_module.files_under(folder),
		work_grove_branch_deleted=work_grove_branch_deleted,
	)
