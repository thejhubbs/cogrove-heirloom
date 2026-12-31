from pathlib import Path

import py_bootstrap
import install_what_arrived_py_module
import orchard_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_merge_py_module
import version_control_py_module
import version_control_remote_py_module
import version_control_worktree_py_module


# Every step changes the folder being synced alone. The folder can be that of
# another `@Grove`, whose copy of the code is older than the one running, so
# until the merge commit nothing here imports or assumes what that copy holds.
# After the merge, each install step runs through that folder's own entry file.

_REMOTE = version_control_remote_py_module.REMOTE_NAME
_UPSTREAM = version_control_remote_py_module.UPSTREAM_NAME


def sync_a_grove(
	*,
	folder: Path | None = None,
	source: str | None = None,
	open_merge: bool = False,
	reviewed: tuple[str, str] | None = None,
) -> dict:
	found = _find(folder, source=source)
	if isinstance(found, dict):
		return found
	root, base, address = found
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		# The folder first, so a commit made while the source is read stops the merge.
		base = {**base, **_folder_base(root)}
		commit = version_control_remote_py_module.source_commit(address, root=root)
		base["commit"] = commit
		if reviewed is not None and reviewed != (base["head"], commit):
			return py_lib_py_module.refused(
				base,
				status="preview_changed",
				reason=(
					"The local work or the source changed after the preview. Nothing was merged. "
					"Run `@Sync a Grove Py Script Wrapper` with `--preview` again."
				),
			)
		if version_control_py_module.common_commit(left=base["head"], right=commit, root=root) is None:
			return _no_shared_history(base)
		into = f" into {base['version_control_branch']}" if base["version_control_branch"] else ""
		merged = grove_version_control_py_module.merge_in(
			commit,
			label=f"the commit of {_name(base)}",
			base=base,
			open_merge=open_merge,
			message=f"Merge {_name(base)} at {commit[:8]}{into}",
			root=root,
		)
		return install_what_arrived_py_module.install_after_merge(merged, root=root)


def preview_sync(*, folder: Path | None = None, source: str | None = None) -> dict:
	found = _find(folder, source=source)
	if isinstance(found, dict):
		return found
	root, base, address = found
	head, commit = base["head"], version_control_remote_py_module.source_commit(address, root=root)
	# A sync that was cut off never said what it brought in, so the next one does.
	was = install_what_arrived_py_module.unfinished_since(until=head, root=root) or head
	arriving = grove_version_control_py_module.arriving(commit, head=was, root=root)
	base, since = {**base, "commit": commit}, arriving["since"]
	if since is None:
		return _no_shared_history(base)
	if since == commit:
		return {**base, "ok": True, "status": "current"}
	_, conflicts = version_control_merge_py_module.preview_merge(head=head, commit=commit, root=root)
	return {
		**base,
		**arriving,
		"ok": True,
		"status": "behind",
		"conflicts": conflicts,
		"deleted_cultivars": _deleted_cultivars(base, since=since, root=root),
	}


def conclude_sync(*, folder: Path | None = None) -> dict:
	root = _folder(folder)
	base = _folder_base(root)
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		merged = grove_version_control_py_module.conclude_merge_in(base=base, root=root)
		return install_what_arrived_py_module.install_after_merge(merged, root=root)


def abort_sync(*, folder: Path | None = None) -> dict:
	root = _folder(folder)
	base = _folder_base(root)
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		return grove_version_control_py_module.abort_merge_in(base=base, root=root)


# ---------------------------------------------------------------------------
# Where It Runs
# ---------------------------------------------------------------------------

def _folder(folder: Path | None) -> Path:
	root = (py_bootstrap.GROVE_FOLDER_ROOT if folder is None else folder).resolve()
	if not root.is_dir() or version_control_worktree_py_module.worktree_root(root=root) != root:
		raise ValueError(
			f"{root} is not the folder of a `@Grove`, or that of a `@Work Grove` in one, "
			"so there is nothing to sync there"
		)
	return root


def _folder_base(root: Path) -> dict:
	return {
		"folder": str(root),
		"version_control_branch": version_control_branch_py_module.current_version_control_branch(root=root),
		"head": version_control_py_module.current_commit(root=root),
	}


def _find(folder: Path | None, *, source: str | None) -> tuple[Path, dict, str] | dict:
	# Each refusal is decided here, before anything is fetched or opened.
	root = _folder(folder)
	grove = py_lib_py_module.primary_grove_folder(root=root)
	place, orchard = orchard_py_module.orchard_place(root=root)
	if place == orchard_py_module.HEIRLOOM_GROVE:
		return py_lib_py_module.refused(
			{"folder": str(root)},
			status="heirloom",
			reason=(
				f"{grove} is the `@Heirloom` of the `@Orchard`, and `@Sync a Grove` brings the commit of the "
				"`@Heirloom` into a `@Grove` that was planted from it. An `@Heirloom` takes what "
				"is new from the official remote, through `@Sync Heirloom`. Nothing changed."
			),
		)
	if source is not None:
		source = str(Path(source).resolve()) if Path(source).is_dir() else source
	else:
		source = version_control_remote_py_module.remote_address(_UPSTREAM, root=root)
	if source is None and orchard is None:
		return py_lib_py_module.refused(
			{"folder": str(root)},
			status="no_orchard",
			reason=(
				f"{grove} sits in no `@Orchard` (`@Orchard - Place`), so there is no `@Heirloom` beside it to read, and its `@Version Control Repository` "
				f"names no `{_UPSTREAM}`. Nothing changed."
			),
		)
	heirloom = None if orchard is None else orchard_py_module.heirloom_folder(orchard)
	# Keep the address used to connect out of every report, including
	# refusals before the source is read.
	address = source or str(heirloom)
	base = {**_folder_base(root), "source": version_control_remote_py_module.display_address(address, abbreviate=False)}
	if heirloom is None or Path(address) != heirloom:
		return root, base, address
	own = version_control_remote_py_module.remote_address(_REMOTE, root=root)
	official = version_control_remote_py_module.remote_address(_REMOTE, root=heirloom)
	if own is not None and official is not None and version_control_remote_py_module.same_repository(own, right=official):
		return py_lib_py_module.refused(
			base,
			status="cloned",
			reason=(
				f"{grove.name} was cloned from the same remote as the `@Heirloom`, so it is no plant "
				"of the `@Heirloom`. It takes its work from that remote, through `@Bring Staging In`, "
				"and what lands there reaches the `@Heirloom` from it. Nothing changed."
			),
		)
	return root, base, address


# ---------------------------------------------------------------------------
# The Commit of the Source
# ---------------------------------------------------------------------------

def _name(base: dict) -> str:
	return version_control_remote_py_module.repository_name(base["source"])


def _no_shared_history(base: dict) -> dict:
	return py_lib_py_module.refused(
		base,
		status="no_shared_history",
		reason=(
			f"The `@Version Control Branch` the `@Grove` is on shares no commit with {_name(base)}, so "
			"`@Version Control` cannot tell where the two parted. Nothing was merged."
		),
	)


def _deleted_cultivars(base: dict, *, since: str, root: Path) -> list[str]:
	# Each `@Cultivar` the folder held where it last took the source in, the
	# source still holds, and the `@Version Control Branch` the `@Grove` is on no
	# longer does.
	was, theirs, own = (
		set(version_control_py_module.folders_at(py_bootstrap.CULTIVAR_INSTANCES, commit=commit, root=root) or ())
		for commit in (since, base["commit"], base["head"])
	)
	return sorted((was & theirs) - own)
