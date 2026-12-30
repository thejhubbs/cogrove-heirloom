import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import py_bootstrap
import pycli_launcher

import artifact_history_py_module
import dependency_py_module
import install_what_arrived_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_worktree_py_module
import work_grove_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_ENV_FILE = ".env"
_MARKER = ".commit"


class PlantAWorkGroveError(RuntimeError):
	pass


def _step(message: str) -> None:
	print(message, file=sys.stderr)


# ---------------------------------------------------------------------------
# The worktree
# ---------------------------------------------------------------------------

def _add_worktree(*, grove: Path, folder: Path, work_grove_branch: str, source: Path, trial: bool) -> tuple[str, bool]:
	registered = version_control_worktree_py_module.registered_worktrees(root=grove)
	start = (
		version_control_py_module.current_commit(root=source) if trial
		else version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove)
	)
	if start is None:
		raise PlantAWorkGroveError(f"{source} has no `@Staging Branch`, which the `@Work Grove` starts from")
	if folder.resolve() in registered:
		if registered[folder.resolve()].version_control_branch != work_grove_branch:
			raise PlantAWorkGroveError(f"{folder} is a `@Work Grove` on another `@Version Control Branch` than {work_grove_branch}")
		if not folder.is_dir():
			raise PlantAWorkGroveError(f"{folder} is registered and gone. Retire this `@Work Grove` before planting again.")
		held = version_control_branch_py_module.branch_commit(work_grove_branch, root=grove)
		common = version_control_py_module.common_commit(left=held, right=start, root=grove) if held else None
		if held is None or common is None:
			raise PlantAWorkGroveError(f"Cannot find the starting commit of {work_grove_branch}")
		pycli_launcher.read_entry(folder, commit=held)
		return common, True
	if folder.exists():
		raise PlantAWorkGroveError(f"{folder} is in the way and is not a `@Work Grove`")
	if version_control_branch_py_module.branch_commit(work_grove_branch, root=grove) is not None:
		raise PlantAWorkGroveError(f"{work_grove_branch} already exists with no `@Work Grove`. Choose another name")
	# Once opened, the branch keeps this commit even after the source moves on.
	# Check it before planting a folder its install cannot run in.
	try:
		pycli_launcher.read_entry(source, commit=start)
	except RuntimeError as exc:
		origin = "HEAD" if trial else _STAGING_BRANCH
		raise PlantAWorkGroveError(f"Cannot plant from {origin} in {source}. {exc}") from exc
	_step(f"{folder.name}: opening {work_grove_branch} at {start}")
	version_control_worktree_py_module.open_worktree(folder, name=work_grove_branch, commit=start, root=grove)
	return start, False


# ---------------------------------------------------------------------------
# Copying what is `@Grove Version Control Standard - Left Undone by a Merge`
# ---------------------------------------------------------------------------

def _copy_missing(*, source: Path, target: Path) -> bool:
	# A concurrent edit takes precedence even if it appeared while the copy ran.
	if target.exists():
		return False
	target.parent.mkdir(parents=True, exist_ok=True)
	with tempfile.TemporaryDirectory(dir=target.parent) as stage:
		partial = Path(stage) / "copy"
		shutil.copy2(source, partial)
		try:
			os.link(partial, target)
		except FileExistsError:
			return False
		except OSError:
			# A filesystem without hard links. Only the moment between the
			# check and the rename is left for an edit to appear in.
			if target.exists():
				return False
			partial.replace(target)
	return True


def _local(folder: Path, *, path: str) -> Path:
	target = folder / path
	if not target.is_relative_to(folder) or ".." in target.parts:
		raise PlantAWorkGroveError(f"Cannot copy outside {folder}: {path}")
	return target


def _held_concepts(*, source: Path, commit: str) -> set[str]:
	return {".", *version_control_py_module.folders_under(py_bootstrap.CULTIVAR_INSTANCES, commit=commit, root=source)}


def _left_behind(snapshot: artifact_history_py_module.ArtifactSnapshot, *, held: set[str]) -> list[str]:
	return sorted({
		artifact for concept, artifact in map(work_grove_py_module.artifact_of, snapshot.paths()) if concept not in held
	})


def _stage_snapshot(*, source: Path, commit: str, stage: Path) -> tuple[list[str], dict[str, bytes], str | None]:
	held = _held_concepts(source=source, commit=commit)
	snapshot = artifact_history_py_module.snapshot(root=source)
	staged = {}
	for path in snapshot.paths():
		concept, _artifact = work_grove_py_module.artifact_of(path)
		if concept not in held:
			continue
		data = snapshot.read_bytes(path)
		if data is None:
			raise PlantAWorkGroveError(f"The snapshot lacks {path}")
		target = _local(stage, path=path)
		target.parent.mkdir(parents=True, exist_ok=True)
		py_lib_py_module.write_closed(target, content=data)
		staged[path] = data
	(stage / _MARKER).write_text(snapshot.commit or "", encoding="ascii")
	return _left_behind(snapshot, held=held), staged, snapshot.commit


def _copy_artifacts(*, source: Path, folder: Path, commit: str) -> dict:
	# Publish the whole snapshot before making the first editable copy. A
	# second run after an interruption fills gaps from that same snapshot.
	cache = artifact_history_py_module.snapshot_folder(root=folder)
	_local(folder, path=cache.relative_to(folder).as_posix())
	if not cache.exists():
		cache.parent.mkdir(parents=True, exist_ok=True)
		with tempfile.TemporaryDirectory(dir=cache.parent) as temporary:
			stage = Path(temporary) / "snapshot"
			stage.mkdir()
			left_behind, _, _ = _stage_snapshot(source=source, commit=commit, stage=stage)
			stage.rename(cache)
		snapshot = artifact_history_py_module.snapshot(root=folder)
	else:
		# A rerun reports what the first run left behind: the source at the
		# version the snapshot holds, against the same starting commit.
		snapshot = artifact_history_py_module.snapshot(root=folder)
		try:
			taken = (
				artifact_history_py_module.snapshot(root=source, commit=snapshot.commit)
				if snapshot.commit is not None else snapshot
			)
		except ValueError:
			# A `@Work Grove` used as the source of a trial may have refreshed
			# its own snapshot since. Its current one is the nearest account.
			taken = artifact_history_py_module.snapshot(root=source)
		left_behind = _left_behind(taken, held=_held_concepts(source=source, commit=commit))
	copied: set[str] = set()
	files = 0
	for path in snapshot.paths():
		_, artifact = work_grove_py_module.artifact_of(path)
		copied.add(artifact)
		if _copy_missing(source=cache / path, target=_local(folder, path=path)):
			files += 1
	return {"copied": len(copied), "files": files, "left_behind": left_behind}


def _publish_refresh(*, cache: Path, stage: Path) -> None:
	# A reader checks the marker before and after reading. Keep the folder
	# in place so an interrupted refresh cannot look like an empty snapshot.
	previous = stage.parent / "previous"
	previous.mkdir()
	moves = [
		(cache / _MARKER, previous / _MARKER),
		*((path, previous / path.name) for path in cache.iterdir() if path.name != _MARKER),
		*((path, cache / path.name) for path in stage.iterdir() if path.name != _MARKER),
		(stage / _MARKER, cache / _MARKER),
	]
	try:
		for source, target in moves:
			source.rename(target)
	except BaseException:
		# Even an interrupt puts the old snapshot back before the temporary
		# folder that holds it is removed. Judge each step by what is on disk,
		# since the interrupt can fall between a rename and the next line.
		for source, target in reversed(moves):
			if not source.exists() and target.exists():
				target.rename(source)
		raise


def _refresh_copy(*, source: Path, target: Path, ready: Path, old: bytes | None, new: bytes | None) -> bool:
	if old is None:
		return _copy_missing(source=source, target=target)
	if not target.is_file() or target.read_bytes() != old:
		return False
	if new is None:
		target.unlink()
	else:
		py_lib_py_module.write_closed(ready, content=new)
		if not target.is_file() or target.read_bytes() != old:
			return False
		ready.replace(target)
	return True


def refresh_artifacts(name: str, *, root: Path | None = None) -> dict:
	folder = version_control_worktree_py_module.worktree_root(root=root)
	if (
		folder is None or folder != work_grove_py_module.work_grove_folder(name, root=root)
		or version_control_branch_py_module.current_version_control_branch(root=folder) != work_grove_py_module.work_grove_branch(name)
	):
		raise PlantAWorkGroveError(f"Refresh from inside the `@Work Grove` named {name}.")
	source = py_lib_py_module.primary_grove_folder(root=folder)
	cache = artifact_history_py_module.snapshot_folder(root=folder)
	_local(folder, path=cache.relative_to(folder).as_posix())
	if not cache.exists():
		raise PlantAWorkGroveError(
			f"This `@Work Grove` has no snapshot at {cache}. Run plant_a_work_grove_py_script {name} again to take one."
		)
	if not (cache / _MARKER).is_file():
		raise PlantAWorkGroveError(f"The snapshot at {cache} is incomplete.")
	before = artifact_history_py_module.snapshot(root=folder)
	commit = version_control_py_module.current_commit(root=folder)
	refreshed = []
	kept = []
	with tempfile.TemporaryDirectory(dir=cache.parent) as temporary:
		stage = Path(temporary) / "snapshot"
		stage.mkdir()
		ready = Path(temporary) / "copy"
		_, after, selected = _stage_snapshot(source=source, commit=commit, stage=stage)
		# Keep the old snapshot until every untouched copy is ready. On a
		# retry, files that reached their destination already need no work.
		for path in sorted(set(before.paths()) | set(after)):
			old = before.read_bytes(path)
			new = after.get(path)
			if old == new:
				continue
			target = _local(folder, path=path)
			if _refresh_copy(source=stage / path, target=target, ready=ready, old=old, new=new):
				refreshed.append(path)
			elif (target.read_bytes() if target.is_file() else None) != new:
				kept.append(path)
		try:
			_publish_refresh(cache=cache, stage=stage)
		except BaseException:
			# Publication restored the old snapshot. Restore only the copies
			# we changed that still match our writes.
			for path in refreshed:
				_refresh_copy(
					source=cache / path, target=_local(folder, path=path), ready=ready,
					old=after.get(path), new=before.read_bytes(path),
				)
			raise
	return {"commit": selected, "refreshed": refreshed, "kept": kept}


# ---------------------------------------------------------------------------
# Installs
# ---------------------------------------------------------------------------

def _dev_branch_ahead(grove: Path) -> int | None:
	staging = version_control_branch_py_module.branch_commit(_STAGING_BRANCH, root=grove)
	dev = version_control_branch_py_module.branch_commit(_DEV_BRANCH, root=grove)
	if staging is None or dev is None:
		return None
	return version_control_py_module.commit_count(since=staging, until=dev, root=grove)


# ---------------------------------------------------------------------------
# Plant
# ---------------------------------------------------------------------------

def plant(name: str, *, trial: bool = False, root: Path | None = None) -> dict:
	began = time.monotonic()
	try:
		work_grove_branch = work_grove_py_module.trial_work_grove_branch(name) if trial else work_grove_py_module.work_grove_branch(name)
		folder = work_grove_py_module.work_grove_folder(name, root=root)
	except ValueError as exc:
		raise PlantAWorkGroveError(str(exc)) from exc
	grove = py_lib_py_module.primary_grove_folder(root=root)
	# A `@Trial Work Grove` takes what the `@Folder` it is planted from holds. Any other
	# `@Work Grove` takes what the `@Staging Branch` holds, and what is
	# `@Grove Version Control Standard - Left Undone by a Merge` from the `@Grove`.
	source = version_control_worktree_py_module.worktree_root(root=root) if trial else grove
	if source is None:
		raise PlantAWorkGroveError("Could not find the source folder")
	try:
		start, resumed = _add_worktree(
			grove=grove, folder=folder, work_grove_branch=work_grove_branch, source=source, trial=trial
		)
	except RuntimeError as exc:
		raise PlantAWorkGroveError(str(exc)) from exc

	try:
		_step(f"{name}: copying {_ENV_FILE} and each @Artifact")
		env = (source / _ENV_FILE).is_file()
		if env:
			_copy_missing(source=source / _ENV_FILE, target=folder / _ENV_FILE)
		artifacts = _copy_artifacts(source=source, folder=folder, commit=start)
		arrived = install_what_arrived_py_module.install_in_updated_grove(root=folder)
		if not arrived["ok"]:
			raise RuntimeError(arrived["reason"])
		if not isinstance(arrived.get("install_dependencies"), dict):
			raise RuntimeError("The installer returned no dependency installation report")
		try:
			findings = dependency_py_module.findings(arrived.get("check"))
		except ValueError as exc:
			raise RuntimeError(f"The installer returned an incomplete inspection. {exc}") from exc
	# RuntimeError covers `@Plant a Work Grove Py Module Wrapper - PlantAWorkGroveError`,
	# `@Create a Grove Py Module Wrapper - CreateAGroveError`, and a failed listing.
	except (RuntimeError, OSError) as exc:
		again = f"plant_a_work_grove_py_script {name}" + (" --trial" if trial else "")
		raise PlantAWorkGroveError(
			f"{exc}\nThe `@Work Grove` at {folder} is half planted; {again} again finishes it."
		) from exc

	return {
		"name": name,
		"work_grove_branch": work_grove_branch,
		"work_grove": str(folder),
		"primary_grove_folder": str(grove),
		"source": str(source),
		"started_from": start,
		"resumed": resumed,
		"dev_branch_ahead_of_staging_branch": _dev_branch_ahead(grove),
		"env": env,
		"artifacts": artifacts,
		"install_dependencies": arrived["install_dependencies"],
		"check_a_grove": {"ok": arrived["check"]["ok"], "not_ok": findings},
		"seconds": round(time.monotonic() - began),
	}
