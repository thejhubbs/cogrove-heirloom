import os
from pathlib import Path

import py_bootstrap
import py_lib_py_module
import version_control_repository_py_module
import work_grove_py_module


_HISTORY_FOLDER = "artifacts"


class NotHere(ValueError):
	pass


# ---------------------------------------------------------------------------
# The repository
# ---------------------------------------------------------------------------

def history_folder(*, root: Path | None = None) -> Path:
	return version_control_repository_py_module.private_history_folder(_HISTORY_FOLDER, root=root)


def _open(*, root: Path | None) -> version_control_repository_py_module.PrivateHistory | None:
	if py_lib_py_module.is_work_grove(root=root):
		return None
	return version_control_repository_py_module.private_history(_HISTORY_FOLDER, root=root)


# ---------------------------------------------------------------------------
# Committing
# ---------------------------------------------------------------------------

def after_writeset(paths: list[str], *, message: str) -> dict | None:
	private = [path for path in dict.fromkeys(paths) if py_lib_py_module.is_artifact_path(path)]
	if not private:
		return None
	try:
		if py_lib_py_module.is_work_grove():
			return {
				"paths": private,
				"not_kept": "A `@Work Grove` keeps its own copies. `@Retire a Work Grove` settles the changes in the `@Grove - Primary`.",
			}
		return {"paths": private, "committed": commit_paths(private, message=message)}
	except Exception as exc:
		reason = str(exc) or type(exc).__name__
		return {
			"paths": private,
			"error": f"`@Artifact History` did not commit {', '.join(private)}: {reason}. Retry these paths with `@Commit a Writeset`.",
		}


def commit_paths(paths: list[str], *, message: str, root: Path | None = None) -> str | None:
	history = _open(root=root)
	if history is None:
		return None
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	asked = [p.rstrip("/") for p in dict.fromkeys(paths) if py_lib_py_module.is_artifact_path(p.rstrip("/"))]
	if not asked:
		return None
	present: list[str] = []
	for rel in asked:
		on_disk = folder / rel
		if on_disk.is_file():
			present.append(rel)
		elif on_disk.is_dir():
			present.extend(
				(Path(parent) / name).relative_to(folder).as_posix()
				for parent, _children, names in os.walk(on_disk)
				for name in names
			)
	gone = [
		tracked
		for tracked in history.tracked_paths()
		if any(tracked == rel or tracked.startswith(f"{rel}/") for rel in asked)
		and not (folder / tracked).exists()
	]
	return history.commit_paths(present + gone, message=message)


def sweep(*, message: str, root: Path | None = None) -> str | None:
	history = _open(root=root)
	if history is None:
		return None
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	present = work_grove_py_module.artifact_files(folder)
	gone = [
		tracked
		for tracked in history.tracked_paths()
		if not (folder / tracked).exists()
	]
	return history.commit_paths(present + gone, message=message)


# ---------------------------------------------------------------------------
# Reading and restoring
# ---------------------------------------------------------------------------

def _opened_for_a_reader(*, root: Path | None) -> version_control_repository_py_module.PrivateHistory:
	history = _open(root=root)
	if history is None:
		raise NotHere(
			"`@Artifact History` is kept in the `@Grove - Primary` alone; "
			"run this from there"
		)
	return history


def _artifact_path(path: str) -> str:
	rel = path.rstrip("/")
	if not py_lib_py_module.is_artifact_path(rel):
		raise ValueError(f"{rel} is not an `@Artifact` path")
	return rel


def preserve(path: str, *, root: Path | None = None) -> str | None:
	rel = _artifact_path(path)
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	if py_lib_py_module.is_work_grove(root=root):
		raise NotHere("`@Artifact History` is kept in the `@Grove - Primary` alone")
	if path != Path(rel).as_posix() or ".." in Path(rel).parts or (folder / rel).is_dir():
		raise ValueError("preserve one file at a time")
	return commit_paths([rel], message=f"Preserve {Path(rel).name} before an unattended edit", root=root)


def log(path: str, *, root: Path | None = None) -> list[dict]:
	rel = _artifact_path(path)
	history = _opened_for_a_reader(root=root)
	return [
		{"commit": commit, "date": date, "message": subject}
		for commit, date, subject in history.log([rel, rel.removeprefix("Subconcepts/")])
	]


def restore(path: str, *, commit: str, root: Path | None = None) -> str:
	rel = _artifact_path(path)
	history = _opened_for_a_reader(root=root)
	source = history.restore(rel, commit=commit, added_parent="Subconcepts")
	head = commit_paths([rel], message=f"Restore {rel} from {source[:12]}", root=root)
	if head is None:
		raise RuntimeError(f"the restore of {rel} was not committed to `@Artifact History`")
	return head
