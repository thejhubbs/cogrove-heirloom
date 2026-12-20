import re
from collections.abc import Callable
from pathlib import Path

import py_bootstrap
import create_a_grove_py_module
import install_what_arrived_py_module
import orchard_py_module
import py_lib_py_module
import sync_probe_caches_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_merge_py_module
import version_control_py_module
import version_control_remote_py_module
import version_control_worktree_py_module


# Every step is taken in the folder being synced, through `@Version Control` and through
# that folder's own entry file. The folder can be that of another `@Grove`, whose copy
# of the code is older than the one running, so nothing here imports or
# assumes what that copy holds.

_REMOTE = version_control_remote_py_module.REMOTE_NAME
_UPSTREAM = version_control_remote_py_module.UPSTREAM_NAME
_REGENERATE = "sync_probe_caches_py_script"
# What `@Create a Grove` wrote as a plant's first commit, before a plant kept
# its source's history: the plant's name, its source's, and the source's commit.
_PLANTED = re.compile(r"^Plant .+ from .+ at (\S+)$")


def sync_a_grove(
	*,
	folder: Path | None = None,
	source: str | None = None,
	open_merge: bool = False,
	reviewed: tuple[str, str] | None = None,
	run_in_grove: Callable[..., dict] | None = None,
) -> dict:
	found = _find(folder, source=source)
	if isinstance(found, dict):
		return found
	root, base, address = found
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		base = _read_source({**base, **_folder_base(root)}, address=address, root=root)
		if reviewed is not None and reviewed != (base["head"], base["commit"]):
			return _refused(
				base,
				status="preview_changed",
				reason=(
					"The local work or the source changed after the preview. Nothing was merged. "
					"Run `@Sync a Grove Py Script Wrapper` with `--preview` again."
				),
			)
		if _holds(base, root=root):
			return {**base, "ok": True, "status": "current"}
		since = _shared(base, root=root)
		if since is None:
			return _no_shared_history(base, root=root)
		into = f" into {base['version_control_branch']}" if base["version_control_branch"] else ""
		merged = grove_version_control_py_module.merge_in(
			base["commit"],
			label=f"the commit of {_name(base)}",
			base={**base, **_arriving(base, since=since, root=root)},
			generated_paths=sync_probe_caches_py_module.generated_paths,
			regenerate=lambda: _regenerate(root, run_in_grove=run_in_grove),
			open_merge=open_merge,
			message=f"Merge {_name(base)} at {base['commit'][:8]}{into}",
			root=root,
		)
		return install_what_arrived_py_module.install_after_merge(merged, root=root, run_in_grove=run_in_grove)


def preview_sync(*, folder: Path | None = None, source: str | None = None) -> dict:
	found = _find(folder, source=source)
	if isinstance(found, dict):
		return found
	root, base, address = found
	base = _read_source(base, address=address, root=root)
	if _holds(base, root=root):
		return {**base, "ok": True, "status": "current"}
	since = _shared(base, root=root)
	if since is None:
		return _no_shared_history(base, root=root)
	head, commit = base["head"], base["commit"]
	fast_forward = version_control_py_module.is_ancestor(ancestor=head, descendant=commit, root=root)
	conflicts: list[str] = []
	if not fast_forward:
		generated = sync_probe_caches_py_module.generated_paths()
		_, conflicting = version_control_merge_py_module.preview_merge(head=head, commit=commit, root=root)
		conflicts = [path for path in conflicting if path not in generated]
	return {
		**base,
		**_arriving(base, since=since, root=root),
		"ok": True,
		"status": "behind",
		"fast_forward": fast_forward,
		"conflicts": conflicts,
		"deleted_cultivars": _deleted_cultivars(base, since=since, root=root),
	}


def join_histories(planted_from: str, *, folder: Path | None = None, source: str | None = None) -> dict:
	found = _find(folder, source=source)
	if isinstance(found, dict):
		return found
	root, base, address = found
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		base = _read_source(base, address=address, root=root)
		head, commit = base["head"], base["commit"]
		if version_control_py_module.merge_in_progress(root=root):
			return _refused(
				base,
				status="merge_open",
				reason="A merge is already open in this folder. Conclude or abort it first.",
			)
		since = _shared(base, root=root)
		if since is not None:
			return _refused(
				base,
				status="shares_history",
				reason=(
					f"This folder already shares its history with {_name(base)}, up to {since[:8]}, so "
					"there is nothing to join and nothing changed. Run "
					"`@Sync a Grove Py Script Wrapper` without `--planted-from`."
				),
				since=since,
			)
		planted = version_control_py_module.commit_of(planted_from, root=root)
		if planted is None or not version_control_py_module.is_ancestor(
			ancestor=planted, descendant=commit, root=root
		):
			return _refused(
				base,
				status="not_planted_from",
				reason=(
					f"The history behind the commit {_name(base)} holds has no commit `{planted_from}`, "
					"so the `@Grove` cannot have been planted from it there. Nothing was joined."
				),
			)
		if not any(
			version_control_py_module.same_files(left=first, right=planted, root=root)
			for first, _ in version_control_py_module.first_commits(head, root=root)
		):
			return _refused(
				base,
				status="not_planted_from",
				reason=(
					f"No first commit of the `@Version Control Branch` the `@Grove` is on holds the same files as {planted[:8]}, "
					"so that commit is not taken for the one the `@Grove` was planted from, and "
					"nothing was joined. A plant's first commit holds exactly the files of the commit it "
					"was planted from."
				),
			)
		name = py_lib_py_module.primary_grove_folder(root=root).name
		joined = version_control_py_module.join_history(
			planted,
			expected=head,
			message=(
				f"Join {name} to {_name(base)} at {planted}\n\n"
				f"{name} was planted from that commit before a plant kept its source's history. "
				"This commit changes no file. It names where the two parted."
			),
			root=root,
		)
		return {
			**base,
			"ok": True,
			"status": "joined",
			"was": head,
			"head": joined,
			"planted_from": planted,
			"changed": version_control_py_module.changed_paths(old=head, new=joined, root=root),
		}


def conclude_sync(
	*, folder: Path | None = None, run_in_grove: Callable[..., dict] | None = None
) -> dict:
	root = _folder(folder)
	base = _folder_base(root)
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		merged = grove_version_control_py_module.conclude_merge_in(
			base={**base, **_merging(base, root=root)},
			generated_paths=sync_probe_caches_py_module.generated_paths,
			regenerate=lambda: _regenerate(root, run_in_grove=run_in_grove),
			root=root,
		)
		return install_what_arrived_py_module.install_after_merge(merged, root=root, run_in_grove=run_in_grove)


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
		return _refused(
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
		return _refused(
			{"folder": str(root)},
			status="no_orchard",
			reason=(
				f"{grove} sits in no `@Orchard`, so there is no `@Heirloom` beside it to read, and its `@Version Control Repository` "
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
		return _refused(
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


def _read_source(base: dict, *, address: str, root: Path) -> dict:
	return {**base, "commit": version_control_remote_py_module.source_commit(address, root=root)}


def _holds(base: dict, *, root: Path) -> bool:
	return version_control_py_module.is_ancestor(
		ancestor=base["commit"], descendant=base["head"], root=root
	)


def _shared(base: dict, *, root: Path) -> str | None:
	return version_control_py_module.common_commit(left=base["head"], right=base["commit"], root=root)


def _arriving(base: dict, *, since: str, root: Path) -> dict:
	commit = base["commit"]
	return {
		"since": since,
		"commits": version_control_py_module.commit_count(since=since, until=commit, root=root),
		"files": len(version_control_py_module.changed_paths(old=since, new=commit, root=root)),
		"landings": grove_version_control_py_module.landings(since=since, until=commit, root=root),
	}


def _merging(base: dict, *, root: Path) -> dict:
	# What the open merge brings in, read from the merge itself, so a run that
	# concludes reports what arrived as the run that opened it did.
	commit = version_control_py_module.merging_commit(root=root)
	if commit is None:
		return {}
	since = _shared({**base, "commit": commit}, root=root)
	if since is None:
		return {"commit": commit}
	return {"commit": commit, **_arriving({**base, "commit": commit}, since=since, root=root)}


def _deleted_cultivars(base: dict, *, since: str, root: Path) -> list[str]:
	# Each `@Cultivar` the folder held where it last took the source in, the
	# source still holds, and the `@Version Control Branch` the `@Grove` is on no
	# longer does.
	was, theirs, own = (
		set(_cultivars(commit, root=root)) for commit in (since, base["commit"], base["head"])
	)
	return sorted((was & theirs) - own)


def _cultivars(commit: str, *, root: Path) -> list[str]:
	# The common ancestor, the source and the application can span a move of
	# the packages. Compare their names under the path each commit held.
	for instances in (py_bootstrap.CULTIVAR_INSTANCES, "Cultivar/Instances"):
		listed = version_control_py_module.folders_at(instances, commit=commit, root=root)
		if listed is not None:
			return listed
	return []


def _regenerate(root: Path, *, run_in_grove: Callable[..., dict] | None) -> list[str]:
	# Run by the folder's own entry file, in a new process, so the code that
	# regenerates is the merged tree's and never the copy that is running.
	run_in_grove = run_in_grove or create_a_grove_py_module.run_py_script
	written = run_in_grove(_REGENERATE, root=root).get("output_paths", [])
	return [
		path.relative_to(root).as_posix()
		for path in (Path(item).resolve() for item in written)
		if path.is_relative_to(root)
	]


# ---------------------------------------------------------------------------
# No Shared History
# ---------------------------------------------------------------------------

def _no_shared_history(base: dict, *, root: Path) -> dict:
	head, commit = base["head"], base["commit"]
	titles = dict(version_control_py_module.first_commits(head, root=root))
	named = [
		(first, match[1]) for first, title in titles.items()
		if (match := _PLANTED.match(title)) and version_control_py_module.valid_commit_id(match[1])
	]
	offered = next(
		(
			planted
			for first, name in named
			if (planted := version_control_py_module.commit_of(name, id_only=True, root=root)) is not None
			and version_control_py_module.is_ancestor(ancestor=planted, descendant=commit, root=root)
			and version_control_py_module.same_files(left=first, right=planted, root=root)
		),
		None,
	)
	opening = (
		f"The `@Version Control Branch` the `@Grove` is on shares no commit with {_name(base)}, so `@Version Control` cannot tell where the "
		"two parted, and nothing was merged."
	)
	if offered is not None:
		told = (
			f"Its first commit says it was planted from {_name(base)} at {offered}. The history of "
			f"{_name(base)} holds that commit, and the two hold the same files. Run again with "
			f"`--planted-from {offered}` to join the two histories there. The join is one commit "
			"that changes no file."
		)
	elif named:
		told = (
			f"Its first commit names {named[0][1]}, which the history of {_name(base)} does not hold "
			"with the same files, so no commit is offered. If the `@Grove` was planted from "
			"there, give the commit it was planted from with `--planted-from <commit>`."
		)
	else:
		told = (
			"Its first commit names no commit it was planted from. If the `@Grove` was planted "
			"from there, give the commit it was planted from with `--planted-from <commit>`."
		)
	return _refused(
		base,
		status="no_shared_history",
		reason=f"{opening} {told}",
		first_commits=[{"commit": first, "name": title} for first, title in titles.items()],
		planted_from=offered,
	)


# ---------------------------------------------------------------------------
# Reading and Saying
# ---------------------------------------------------------------------------

def _refused(base: dict, *, status: str, reason: str, **extra: object) -> dict:
	return {**base, "ok": False, "status": status, "reason": reason, **extra}
