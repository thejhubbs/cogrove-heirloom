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
import version_control_py_module


# Every step is taken in the folder being synced, through git and through
# that folder's own entry file. The folder can be that of another `@Grove`, whose copy
# of the code is older than the one running, so nothing here imports or
# assumes what that copy holds.

_REMOTE = version_control_py_module.REMOTE_NAME
_UPSTREAM = version_control_py_module.UPSTREAM_NAME
_REGENERATE = "sync_probe_caches_py_script"
# What `@Create a Grove` wrote as a plant's first commit, before a plant kept
# its source's history: the plant's name, its source's, and the source's commit.
_PLANTED = re.compile(r"^Plant .+ from .+ at ([0-9a-f]{40})$")
_SIGN_IN = re.compile(r"^[^/@]+@")
_SCP_ADDRESS = re.compile(r"^(?:[^/@:]+@)?([^/:]+):(?!/)(.+)$")


def sync_a_grove(
	*,
	folder: Path | None = None,
	source: str | None = None,
	open_merge: bool = False,
	run_in_grove: Callable[..., dict] | None = None,
) -> dict:
	found = _find(folder, source=source)
	if isinstance(found, dict):
		return found
	root, base = found
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		base = _read_source(base, root=root)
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
	root, base = found
	base = _read_source(base, root=root)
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
		_, conflicting = version_control_py_module.preview_merge(head=head, commit=commit, root=root)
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
	root, base = found
	with grove_version_control_py_module.merge_turn(root=root) as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(base)
		base = _read_source(base, root=root)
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
		tree = _tree(planted, root=root)
		if not any(_tree(first, root=root) == tree for first in _first_commits(head, root=root)):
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
		# One commit with the tree of the `@Grove` itself and two parents: the commit
		# the `@Version Control Branch` the `@Grove` is on held, and the one the `@Grove`
		# was planted from. No file changes, in the commit or on disk, and git now
		# knows where the two parted. The `@Version Control Branch` moves only if it still
		# holds the commit that was read.
		name = py_lib_py_module.primary_grove_folder(root=root).name
		joined = version_control_py_module.run_git(
			"commit-tree", f"{head}^{{tree}}", "-p", head, "-p", planted, "-m",
			(
				f"Join {name} to {_name(base)} at {planted}\n\n"
				f"{name} was planted from that commit before a plant kept its source's history. "
				"This commit changes no file. It names that commit as a parent, so that git knows "
				"where the two parted."
			),
			root=root,
		).strip()
		version_control_py_module.run_git(
			"update-ref", "-m", f"Sync a Grove: join to {_name(base)}", "HEAD", joined, head, root=root
		)
		return {
			**base,
			"ok": True,
			"status": "joined",
			"was": head,
			"head": joined,
			"planted_from": planted,
			"changed": version_control_py_module.run_git_list("diff", "--name-only", "--no-renames", "-z", head, joined, root=root),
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
	top = version_control_py_module.run_git_raw("rev-parse", "--show-toplevel", root=root)
	if not root.is_dir() or top.returncode != 0 or Path(top.stdout.strip()).resolve() != root:
		raise ValueError(
			f"{root} is not the folder of a `@Grove`, or that of a `@Work Grove` in one, "
			"so there is nothing to sync there"
		)
	return root


def _folder_base(root: Path) -> dict:
	return {
		"folder": str(root),
		"version_control_branch": version_control_py_module.current_version_control_branch(root=root),
		"head": version_control_py_module.run_git("rev-parse", "HEAD", root=root).strip(),
	}


def _find(folder: Path | None, *, source: str | None) -> tuple[Path, dict] | dict:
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
		source = _address(root, remote=_UPSTREAM)
	if source is None and orchard is None:
		return _refused(
			{"folder": str(root)},
			status="no_orchard",
			reason=(
				f"{grove} sits in no `@Orchard`, so there is no `@Heirloom` beside it to read, and its git "
				f"names no `{_UPSTREAM}`. Nothing changed."
			),
		)
	heirloom = None if orchard is None else orchard_py_module.heirloom_folder(orchard)
	base = {**_folder_base(root), "source": source or str(heirloom)}
	if heirloom is None or Path(base["source"]) != heirloom:
		return root, base
	own, official = _address(root, remote=_REMOTE), _address(heirloom, remote=_REMOTE)
	if own is not None and official is not None and _same_repository(own, right=official):
		return _refused(
			base,
			status="cloned",
			reason=(
				f"{grove.name} was cloned from the same remote as the `@Heirloom`, so it is no plant "
				"of the `@Heirloom`. It takes its work from that remote, through `@Bring Staging In`, "
				"and what lands there reaches the `@Heirloom` from it. Nothing changed."
			),
		)
	return root, base


def _address(root: Path, *, remote: str) -> str | None:
	result = version_control_py_module.run_git_raw("remote", "get-url", remote, root=root)
	return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def _same_repository(left: str, *, right: str) -> bool:
	return _repository_key(left) == _repository_key(right)


def _repository_key(address: str) -> str:
	# One `@Remote Repository` is reached by several spellings of its address: with or
	# without a sign-in, a trailing slash or `.git`, and over https or ssh.
	text = address.strip()
	scp = _SCP_ADDRESS.match(text)
	if "://" in text:
		host, _, path = _SIGN_IN.sub("", text.split("://", 1)[1]).partition("/")
	elif scp is not None:
		host, path = scp[1], scp[2]
	else:
		return str(Path(text).resolve())
	return f"{host.lower()}/{path.strip('/').removesuffix('.git')}"


# ---------------------------------------------------------------------------
# The Commit of the Source
# ---------------------------------------------------------------------------

def _name(base: dict) -> str:
	return Path(base["source"]).name.removesuffix(".git")


def _read_source(base: dict, *, root: Path) -> dict:
	# The commit the source holds, taken by its path or its link, which git reads
	# alike. The fetch takes no tag and writes no ref, so the folder
	# gains the commit and the history behind it and nothing else. A folder
	# that holds the commit already is not asked to fetch.
	source = base["source"]
	commit = next(iter(version_control_py_module.run_git("ls-remote", source, "HEAD", root=root).split()), None)
	if commit is None:
		raise RuntimeError(f"{source} holds no commit, so there is nothing to bring in")
	if version_control_py_module.commit_of(commit, root=root) is None:
		version_control_py_module.run_git(
			"fetch", "-q", "--no-tags", "--no-write-fetch-head", source, "HEAD", root=root
		)
		if version_control_py_module.commit_of(commit, root=root) is None:
			raise RuntimeError(
				f"{source} moved while it was read, and nothing changed; run again"
			)
	return {**base, "commit": commit}


def _holds(base: dict, *, root: Path) -> bool:
	return version_control_py_module.is_ancestor(
		ancestor=base["commit"], descendant=base["head"], root=root
	)


def _shared(base: dict, *, root: Path) -> str | None:
	# Where the folder last took the source in, which git keeps: the newest
	# commit both histories hold. Two histories that share none have none.
	result = version_control_py_module.run_git_raw("merge-base", base["head"], base["commit"], root=root)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-base failed: {result.stderr.strip()}")
	return result.stdout.strip() or None


def _arriving(base: dict, *, since: str, root: Path) -> dict:
	commit = base["commit"]
	return {
		"since": since,
		"commits": int(
			version_control_py_module.run_git("rev-list", "--count", f"{since}..{commit}", root=root).strip()
		),
		"files": len(version_control_py_module.run_git_list("diff", "--name-only", "--no-renames", "-z", since, commit, root=root)),
		"landings": grove_version_control_py_module.landings(since=since, until=commit, root=root),
	}


def _merging(base: dict, *, root: Path) -> dict:
	# What the open merge brings in, read from the merge itself, so a run that
	# concludes reports what arrived as the run that opened it did.
	commit = version_control_py_module.commit_of("MERGE_HEAD", root=root)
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
		listed = version_control_py_module.run_git_raw(
			"ls-tree", "-d", "--name-only", "-z", f"{commit}:{instances}", root=root
		)
		if listed.returncode == 0:
			return [name for name in listed.stdout.split("\0") if name]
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
	firsts = _first_commits(head, root=root)
	titles = {first: _title(first, root=root) for first in firsts}
	named = [
		(first, match[1]) for first, title in titles.items() if (match := _PLANTED.match(title))
	]
	offered = next(
		(
			planted
			for first, planted in named
			if version_control_py_module.commit_of(planted, root=root) is not None
			and version_control_py_module.is_ancestor(ancestor=planted, descendant=commit, root=root)
			and _tree(first, root=root) == _tree(planted, root=root)
		),
		None,
	)
	opening = (
		f"The `@Version Control Branch` the `@Grove` is on shares no commit with {_name(base)}, so git cannot tell where the "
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
		first_commits=[{"commit": first, "name": titles[first]} for first in firsts],
		planted_from=offered,
	)


def _first_commits(head: str, *, root: Path) -> list[str]:
	return version_control_py_module.run_git("rev-list", "--max-parents=0", head, root=root).split()


def _title(commit: str, *, root: Path) -> str:
	return version_control_py_module.run_git("log", "-1", "--format=%s", commit, root=root).strip()


def _tree(commit: str, *, root: Path) -> str:
	return version_control_py_module.run_git("rev-parse", f"{commit}^{{tree}}", root=root).strip()


# ---------------------------------------------------------------------------
# Reading and Saying
# ---------------------------------------------------------------------------

def _refused(base: dict, *, status: str, reason: str, **extra: object) -> dict:
	return {**base, "ok": False, "status": status, "reason": reason, **extra}
