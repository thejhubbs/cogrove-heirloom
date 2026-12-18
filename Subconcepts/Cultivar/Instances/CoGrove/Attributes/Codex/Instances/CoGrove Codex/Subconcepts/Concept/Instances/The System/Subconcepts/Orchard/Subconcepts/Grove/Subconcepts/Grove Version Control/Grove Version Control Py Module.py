import fcntl
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import py_bootstrap
import artifact_history_py_module
import py_lib_py_module
import version_control_py_module


def _known_to_head(rel: str) -> bool:
	return version_control_py_module.run_git_raw("cat-file", "-e", f"HEAD:{rel}").returncode == 0


def _current_head(*, root: Path | None = None) -> str:
	head = version_control_py_module.run_git_raw("rev-parse", "HEAD", root=root)
	if head.returncode != 0:
		raise RuntimeError(f"git rev-parse HEAD failed: {head.stderr.strip()}")
	return head.stdout.strip()


MAIN_BRANCH = "main"
STAGING_BRANCH = "staging"
DEV_BRANCH = "dev"
# The tag of a `@Release` is this letter, its major number, a dot and its minor number, and nothing else.
RELEASE_TAG_LETTER = "v"
_RELEASE_TAG = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
# Where the count of versions of a `@Grove` starts (`@Release - Versions`).
FIRST_RELEASE_TAG = "v0.0"
_README = "README.md"
# The backtick is written as `\x60`, so the pattern is not read as a `@Concept Reference`.
_MATURITY = re.compile(r"\x60@Grove Maturity - ([^\x60]+)\x60")
_UNNAMED_MATURITY = "Pre-Alpha"
_UNMARKED_MATURITY = "Production"
# GitHub cuts the title of a commit off past this many characters.
TITLE_LIMIT = 72


def staging_branch_commit() -> str | None:
	result = version_control_py_module.run_git_raw("rev-parse", "-q", "--verify", f"refs/heads/{STAGING_BRANCH}^{{commit}}")
	return result.stdout.strip() if result.returncode == 0 else None


def landings(*, since: str | None, until: str, root: Path | None = None) -> list[dict]:
	# A `@Landing` is one merge commit on the `@Staging Branch` itself. A merge
	# inside a `@Staging Changeset` is not, and is not counted.
	listed = version_control_py_module.run_git(
		"log",
		"--first-parent",
		"--merges",
		"--format=%H%x00%s",
		until if since is None else f"{since}..{until}",
		root=root,
	)
	found = []
	for line in listed.splitlines():
		sha, _, subject = line.partition("\0")
		found.append({"commit": sha, "title": subject})
	return found


def title_fault(title: str) -> str | None:
	if "\n" in title:
		return "a title is one line"
	if len(title) > TITLE_LIMIT:
		return f"a title is {TITLE_LIMIT} characters at most, and this one is {len(title)}"
	return None


def release_tags() -> dict[str, str]:
	listed = version_control_py_module.run_git(
		"for-each-ref",
		"--format=%(objectname) %(refname:strip=2)",
		f"refs/tags/{RELEASE_TAG_LETTER}*",
	)
	tags = {}
	for line in listed.splitlines():
		held, _, name = line.partition(" ")
		tags[name] = held
	return tags


def release_tag(number: tuple[int, int]) -> str:
	major, minor = number
	return f"{RELEASE_TAG_LETTER}{major}.{minor}"


def numbered_releases(tags: dict[str, str]) -> dict[tuple[int, int], str | None]:
	# Each `@Release` by its major and minor number, with the commit its tag points at. A tag
	# made by a raw `git tag` can hold an object of its own, which is followed
	# to its commit, and one this `@Machine` does not hold is kept with no commit.
	numbered = {}
	for name, held in tags.items():
		match = _RELEASE_TAG.match(name)
		if match is not None:
			numbered[int(match[1]), int(match[2])] = version_control_py_module.commit_of(held)
	return numbered


def last_release(numbered: dict[tuple[int, int], str | None], *, until: str) -> tuple[int, int] | None:
	return max(
		(
			number
			for number, commit in numbered.items()
			if commit is not None
			and version_control_py_module.is_ancestor(ancestor=commit, descendant=until)
		),
		default=None,
	)


def full_version(number: tuple[int, int], *, landings: int, commit: str) -> str:
	# The `@Grove Maturity` is read from the `README.md` that `commit` holds, so a
	# version says what was true there, whatever the folder has changed since.
	readme = version_control_py_module.run_git_raw("show", f"{commit}:{_README}")
	named = _MATURITY.search(readme.stdout) if readme.returncode == 0 else None
	maturity = named[1] if named is not None else _UNNAMED_MATURITY
	version = f"{release_tag(number)}.{landings}"
	if maturity == _UNMARKED_MATURITY:
		return version
	return f"{version}-{maturity.lower().replace(' ', '-')}"


def current_version() -> str | None:
	commit = staging_branch_commit()
	if commit is None:
		return None
	numbered = numbered_releases(release_tags())
	number = last_release(numbered, until=commit)
	if number is None:
		return None
	return full_version(number, landings=len(landings(since=numbered[number], until=commit)), commit=commit)


def stranded_artifacts(*, old_head: str, head: str, root: Path | None = None) -> list[str]:
	# Git moves tracked files alone. A folder that a move of `HEAD` emptied of
	# them can still hold an ``Artifacts/`` collector, which stays where it
	# was. Each is named and none is moved: where it belongs now is the
	# call of `@The User`.
	gone = version_control_py_module.run_git_list(
		"diff", "--name-only", "--no-renames", "--diff-filter=D", "-z", old_head, head, root=root
	)
	folders = {
		parent.as_posix()
		for rel in gone
		for parent in PurePosixPath(rel).parents
		if parent.as_posix() != "."
	}
	stranded = []
	for folder in sorted(folders):
		# Not asked of ``is_artifact_path``, which knows the tree by the name it
		# has now: the move may be the one that renamed the top of the tree.
		collector = f"{folder}/{py_lib_py_module.ARTIFACTS_COLLECTOR}"
		on_disk = (root or py_bootstrap.GROVE_FOLDER_ROOT) / collector
		if not on_disk.is_dir() or not any(path.is_file() for path in on_disk.rglob("*")):
			continue
		if not version_control_py_module.run_git_list("ls-tree", "-r", "--name-only", "-z", head, "--", folder, root=root):
			stranded.append(collector)
	return stranded


def _writeset_differs_from_head(pathspec: list[str]) -> bool:
	# Path-by-path: ``git diff`` does not accept ``--pathspec-from-file``,
	# and splatting a large writeset as argv can pass the length limit of a
	# `@Command - Line`. Short-circuits on the first change.
	for rel in pathspec:
		diff = version_control_py_module.run_git_raw("diff", "--quiet", "HEAD", "--", rel)
		if diff.returncode == 1:
			return True
		if diff.returncode != 0:
			raise RuntimeError(
				f"git diff --quiet HEAD failed: {diff.stderr.strip()}"
			)
	return False


def commit_writeset(
	writeset: list[Path],
	*,
	message: str,
) -> str:
	return _commit_writeset(writeset, message=message)[0]


def _commit_writeset(
	writeset: list[Path],
	*,
	message: str,
) -> tuple[str, dict | None]:
	# An `@Artifact` is tracked by `@Artifact History`, and the repository of
	# the `@Grove` ignores it. It is dropped here, the one commit path, so no
	# caller filters its own writeset; git would refuse the ignored path only
	# after `@Version Control - Add` took the rest. It goes to
	# `@Artifact History` once the `@Grove` has its commit.
	artifacts = [
		rel for rel in (py_lib_py_module.grove_path(p) for p in writeset)
		if py_lib_py_module.is_artifact_path(rel)
	]
	head = _commit_tracked(
		[p for p in writeset if not py_lib_py_module.is_artifact_path(py_lib_py_module.grove_path(p))],
		message=message,
	)
	return head, (_commit_artifacts(artifacts, message=message) if artifacts else None)


def _commit_artifacts(artifacts: list[str], *, message: str) -> dict:
	# `@Artifact History` is a net under the work, and never holds the
	# commit to the `@Grove` back: whatever goes wrong is told, and the next
	# sweep of `@Start a Session` takes each path. What happened is returned
	# too, since the `HEAD` of the `@Grove` does not move for an `@Artifact`.
	if py_lib_py_module.is_work_grove():
		return {
			"paths": artifacts,
			"not_kept": "a `@Work Grove` keeps no `@Artifact History`; the change reaches the `@Grove - Primary` when `@Retire a Work Grove` settles each difference",
		}
	try:
		sha = artifact_history_py_module.commit_paths(artifacts, message=message)
	except Exception as exc:
		said = (
			f"`@Artifact History` did not commit {', '.join(artifacts)}: "
			f"{str(exc) or type(exc).__name__}. The next `@Start a Session` sweeps them in."
		)
		print(said, file=sys.stderr)
		return {"paths": artifacts, "error": said}
	return {"paths": artifacts, "committed": sha}


def _commit_tracked(
	writeset: list[Path],
	*,
	message: str,
) -> str:
	# ``git add`` is idempotent on repeated paths. Only on-disk paths
	# are added: a deleted path (the old side of a rename) can't be
	# ``git add``ed, and its deletion is captured by the pathspec
	# commit below.
	#
	# Pathspecs travel on git's stdin (NUL-separated, via
	# ``--pathspec-from-file=-``) rather than as argv: a large writeset of
	# deeply-nested paths can pass the length limit of a `@Command - Line`
	# when splatted as arguments. stdin has no such cap and keeps the whole
	# writeset in a single atomic commit.
	#
	# Refused before ``git add`` while a merge is open. Git refuses the
	# pathspec commit below during a merge, and by then `@Version Control - Add`
	# would hold the writeset with the merge, where an abort wipes it. A writeset
	# that matched HEAD would return as committed with the merge still open.
	if version_control_py_module.merge_in_progress():
		raise RuntimeError(
			"a merge is open in this folder, so `@Version Control - Add` took "
			"nothing and nothing was committed; conclude or abort the merge first"
		)
	rels = list(dict.fromkeys(py_lib_py_module.grove_path(p) for p in writeset))
	present = {
		py_lib_py_module.grove_path(p) for p in writeset if p.exists()
	}
	to_add = [r for r in rels if r in present]
	if to_add:
		add = version_control_py_module.run_git_raw(
			"add",
			"--pathspec-from-file=-",
			"--pathspec-file-nul",
			stdin_text="\0".join(to_add),
		)
		if add.returncode != 0:
			raise RuntimeError(f"git add failed: {add.stderr.strip()}")
	# Pathspec-scoped commit (``--only`` semantics): commits exactly the
	# writeset paths, per `@Commit a Writeset - The Writeset`
	# -- what another actor has put in `@Version Control - Add`
	# stays there, untouched. A gone path that HEAD never
	# tracked (the old side of an untracked-source fallback move) would
	# make the pathspec error, so it is dropped.
	pathspec = [
		r for r in rels if r in present or _known_to_head(r)
	]
	# Idempotent re-runs (writeset already matches HEAD) are success:
	# return current HEAD instead of failing ``git commit``. Checked after
	# ``git add`` so newly tracked paths are visible to ``git diff HEAD``.
	if not pathspec or not _writeset_differs_from_head(pathspec):
		return _current_head()
	commit = version_control_py_module.run_git_raw(
		"commit",
		"-m",
		message,
		"--pathspec-from-file=-",
		"--pathspec-file-nul",
		stdin_text="\0".join(pathspec),
	)
	if commit.returncode != 0:
		detail = (commit.stderr or commit.stdout or "").strip()
		raise RuntimeError(f"git commit failed: {detail}")
	return _current_head()


def commit(
	*,
	message: str,
	paths: list[str],
) -> dict:
	# The writeset, listed file by file. A folder here would sweep in every
	# dirty file under it, other actors' included, so only files pass; code
	# that moved a whole folder calls `commit_writeset` directly.
	if not paths:
		raise ValueError("paths must be a non-empty list")
	if not message:
		raise ValueError("message must be a non-empty string")
	title, _, rest = message.strip().partition("\n")
	fault = title_fault(title)
	if fault is not None:
		raise ValueError(
			f"the first line of the message is its title, and {fault}. Say what changed in the title, "
			"and anything more after a blank line"
		)
	if rest and not rest.startswith("\n"):
		raise ValueError("a blank line goes between the title of the message and what follows it")
	writeset = [py_bootstrap.GROVE_FOLDER_ROOT / p for p in paths]
	folders = [p for p, path in zip(paths, writeset) if path.is_dir()]
	if folders:
		raise ValueError(
			f"paths must name files, not folders: {', '.join(folders)}"
		)
	head, artifact_history = _commit_writeset(writeset, message=message)
	result: dict = {"committed": head}
	if artifact_history is not None:
		result["artifact_history"] = artifact_history
	return result


def format_commit_message(*, operation: str, target_abs: Path) -> str:
	# Folders key off the trailing-slash relpath (the path is the
	# identity); files key off the ``@``-prefixed stem, as a
	# `@Concept Reference` names the file.
	rel = py_lib_py_module.grove_path(target_abs)
	if target_abs.is_dir():
		return f"{operation}: {rel}/"
	return f"{operation}: @{target_abs.stem}"


def _git_mv(
	*, rel_src: str, rel_dst: str, force: bool = False
) -> subprocess.CompletedProcess[str]:
	args = ["mv"]
	if force:
		args.append("-f")
	args += [rel_src, rel_dst]
	return version_control_py_module.run_git_raw(*args)


# Case-only rename (e.g. ``Mdai`` vs ``MDAI``) needs a two-step
# dance through a distinct intermediate name: a direct ``git mv -f``
# renames a case-only FILE fine but fails on a case-only DIRECTORY
# ("Invalid argument" on Windows), and ``shutil`` / ``os.rename``
# mis-target because the destination "exists" under case folding.
# Each leg is an ordinary (non-folding) rename, so files and
# directories both work; ``git mv`` adds each one and keeps the
# index's old→new tracking intact.
def _move_case_only(*, old_abs: Path, new_abs: Path) -> None:
	rel_old = py_lib_py_module.grove_path(old_abs)
	rel_new = py_lib_py_module.grove_path(new_abs)
	tmp_abs = new_abs.with_name(new_abs.name + "__caserename_tmp__")
	rel_tmp = py_lib_py_module.grove_path(tmp_abs)

	leg1 = _git_mv(rel_src=rel_old, rel_dst=rel_tmp)
	if leg1.returncode == 0:
		leg2 = _git_mv(rel_src=rel_tmp, rel_dst=rel_new)
		if leg2.returncode != 0:
			raise RuntimeError(
				"case-only rename failed mid-flight (left at "
				f"{rel_tmp!r}): {leg2.stderr.strip() or '<empty>'}"
			)
		return

	# Untracked source: git won't ``mv`` it. Two-step os.rename.
	try:
		os.rename(old_abs, tmp_abs)
		os.rename(tmp_abs, new_abs)
	except OSError as os_err:
		raise RuntimeError(
			f"case-only rename failed.\n"
			f"  git mv error: {leg1.stderr.strip() or '<empty>'}\n"
			f"  os.rename error: {os_err}"
		) from os_err


def move(*, old_abs: Path, new_abs: Path) -> None:
	rel_old = py_lib_py_module.grove_path(old_abs)
	rel_new = py_lib_py_module.grove_path(new_abs)

	# A case-only rename cannot go through a plain ``git mv`` — the
	# destination IS the source under case folding, and ``git mv -f``
	# still fails outright on directories. Route through the
	# temp-name dance instead.
	case_only = False
	try:
		case_only = (
			old_abs.samefile(new_abs)
			and old_abs.as_posix() != new_abs.as_posix()
		)
	except OSError:
		case_only = False

	if case_only:
		_move_case_only(old_abs=old_abs, new_abs=new_abs)
		return

	# ``git mv`` lands a source inside an existing folder, and the
	# ``shutil`` fallback overwrites an existing file.
	if new_abs.exists():
		raise ValueError(f"destination already exists: {rel_new}")

	# The repository of the `@Grove` never tracks an `@Artifact`, and
	# ``git mv`` tracks its destination whatever the ignore rules say, so a move into an
	# ``Artifacts/`` collector skips it. The commit then takes the source
	# out of git.
	git_error = "not run: the destination is an Artifact"
	if not py_lib_py_module.is_artifact_path(rel_new):
		result = _git_mv(rel_src=rel_old, rel_dst=rel_new)
		if result.returncode == 0:
			return
		git_error = (result.stderr or "").strip() or "<empty>"
	# The filesystem move also covers an untracked source (a just-created
	# file git won't ``mv``). On its failure, both sides of the story
	# surface.
	try:
		shutil.move(str(old_abs), str(new_abs))
	except Exception as shutil_err:
		raise RuntimeError(
			f"move failed.\n"
			f"  git mv error: {git_error}\n"
			f"  shutil.move error: {shutil_err}"
		) from shutil_err


# ---------------------------------------------------------------------------
# Merging a Commit In
# ---------------------------------------------------------------------------

_CONFLICT_MARKERS = ("<<<<<<< ", ">>>>>>> ")
# Named for the first `@Workflow` that took turns, and kept: a run of an older
# copy of the code in the same folder still waits on this one.
_TURN_NAME = "cogrove-bring-staging-in.lock"


@contextmanager
def merge_turn(*, root: Path | None = None) -> Iterator[bool]:
	# One run at a time in a folder, whichever `@Workflow` it belongs to. The lock
	# file sits in the folder's own git dir, so a `@Work Grove` and the `@Grove - Primary`
	# each take turns apart and `git status` never lists it. The lock belongs to the
	# `@Operating System`, held by an open handle, so a run that dies lets go of
	# it at once.
	git_dir = version_control_py_module.run_git(
		"rev-parse", "--path-format=absolute", "--git-dir", root=root
	)
	fd = os.open(Path(git_dir.strip()) / _TURN_NAME, os.O_RDWR | os.O_CREAT)
	try:
		try:
			fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
		except OSError:
			yield False
			return
		try:
			yield True
		finally:
			fcntl.flock(fd, fcntl.LOCK_UN)
	finally:
		os.close(fd)


def merge_busy(base: dict) -> dict:
	return _merge_refused(
		base,
		status="busy",
		reason=(
			"Another run that merges into this folder is at work in it now, so this one "
			"touched nothing. Run it again once that one is done."
		),
	)


def merge_in(
	commit: str,
	*,
	label: str,
	base: dict,
	generated_paths: Callable[[], set[str]],
	regenerate: Callable[[], list[str]],
	open_merge: bool = False,
	merge_as: str | None = None,
	message: str | None = None,
	root: Path | None = None,
) -> dict:
	head = _current_head(root=root)
	if version_control_py_module.merge_in_progress(root=root):
		return _merge_refused(
			base,
			status="merge_open",
			reason="A merge is already open in this folder. Conclude or abort it first.",
		)
	if version_control_py_module.is_ancestor(ancestor=commit, descendant=head, root=root):
		return {**base, "ok": True, "status": "current"}

	merge_base = version_control_py_module.run_git("merge-base", head, commit, root=root).strip()
	incoming = set(
		version_control_py_module.run_git_list("diff", "--name-only", "--no-renames", "-z", merge_base, commit, root=root)
	)
	blocking = sorted(
		set(version_control_py_module.paths_held_by_add(root=root)) | (set(version_control_py_module.uncommitted_paths(root=root)) & incoming)
	)
	if blocking:
		return _merge_refused(
			base,
			status="blocked",
			reason=(
				f"{_opening(label)} was not brought in. These files "
				"are in `@Version Control - Add`, or uncommitted and changed in it too. `@Commit a Writeset` them first: "
				+ ", ".join(blocking)
			),
			blocking=blocking,
		)

	# Decided before anything is opened, from a preview that touches nothing
	# on disk: what would conflict, and what the merge would write where the
	# folder holds a file git does not track.
	fast_forward = version_control_py_module.is_ancestor(ancestor=head, descendant=commit, root=root)
	merged, conflicts = (
		(commit, []) if fast_forward else version_control_py_module.preview_merge(head=head, commit=commit, root=root)
	)
	in_the_way = version_control_py_module.untracked_in_the_way(old=head, new=merged, root=root)
	if in_the_way:
		return _merge_refused(
			base,
			status="in_the_way",
			reason=(
				f"{_opening(label)} was not brought in. It tracks a file at each of these paths, "
				"where this folder holds a file git does not track, and a file git does not track "
				"is never written over. Move each aside, and run again: " + ", ".join(in_the_way)
			),
			in_the_way=in_the_way,
		)
	if fast_forward:
		_git_or_raise("merge", "--ff-only", "-q", commit, root=root)
		return _brought_in(base, old_head=head, fast_forward=True, regenerated=False, root=root)

	generated = set(generated_paths())
	authored = [path for path in conflicts if path not in generated]
	if authored and not open_merge:
		return _merge_conflict(base, label=label, authored=authored)

	# A `@Version Control Branch` is merged by its name, so git's own message names it.
	# Any other commit is given the message its caller wrote for it.
	said = () if message is None else ("-m", message)
	merge = version_control_py_module.run_git_raw("merge", "--no-commit", "--no-ff", *said, merge_as or commit, root=root)
	# Exit 0 or 1 is a merge this run opened. Any other exit is git refusing
	# to start one, and a merge open now is someone else's to settle.
	if merge.returncode not in (0, 1) or not version_control_py_module.merge_in_progress(root=root):
		detail = (merge.stderr or merge.stdout).strip()
		raise RuntimeError(f"git merge refused to start: {detail}")
	try:
		return _settle(
			base,
			label=label,
			old_head=head,
			generated=generated,
			regenerate=regenerate,
			open_merge=open_merge,
			root=root,
		)
	except BaseException as exc:
		aborted = _abort_own(old_head=head, root=root)
		if not isinstance(exc, Exception):
			raise
		raise RuntimeError(f"{_said(exc)}. {aborted}") from exc


def conclude_merge_in(
	*,
	base: dict,
	generated_paths: Callable[[], set[str]],
	regenerate: Callable[[], list[str]],
	root: Path | None = None,
) -> dict:
	if not version_control_py_module.merge_in_progress(root=root):
		raise RuntimeError("no merge is open in this folder")
	head = _current_head(root=root)
	generated = set(generated_paths())
	_take_own_side(sorted(set(_unmerged(root=root)) & generated), root=root)
	# All that `@Version Control - Add` holds is read, so a file added by a raw
	# `git add` while it still held a marker is caught as well.
	merged = set(_unmerged(root=root)) | set(version_control_py_module.paths_held_by_add(root=root))
	marked = sorted(path for path in merged - generated if _holds_marker(path, root=root))
	if marked:
		return _merge_refused(
			base,
			status="unresolved",
			reason="These files still hold a conflict marker: " + ", ".join(marked),
			conflicts=marked,
		)
	return _conclude(base, old_head=head, generated=generated, regenerate=regenerate, root=root)


def abort_merge_in(*, base: dict, root: Path | None = None) -> dict:
	if not version_control_py_module.merge_in_progress(root=root):
		raise RuntimeError("no merge is open in this folder")
	_git_or_raise("merge", "--abort", root=root)
	return {**base, "ok": True, "status": "aborted"}


def _settle(
	base: dict,
	*,
	label: str,
	old_head: str,
	generated: set[str],
	regenerate: Callable[[], list[str]],
	open_merge: bool,
	root: Path | None,
) -> dict:
	_take_own_side(sorted(set(_unmerged(root=root)) & generated), root=root)
	# Read again from the merge itself. The preview was of the commit a moment
	# earlier, and a conflict it missed is never concluded with its markers
	# or left open unasked.
	authored = sorted(set(_unmerged(root=root)) - generated)
	if authored and not open_merge:
		_git_or_raise("merge", "--abort", root=root)
		return _merge_conflict(base, label=label, authored=authored)
	if authored:
		return {
			**base,
			"ok": True,
			"status": "opened",
			"conflicts": authored,
		}
	return _conclude(base, old_head=old_head, generated=generated, regenerate=regenerate, root=root)


def _abort_own(*, old_head: str, root: Path | None) -> str:
	# This run's merge is open only while HEAD has not moved: once its commit
	# is made, a merge open in the folder is not this run's.
	try:
		if _current_head(root=root) != old_head or not version_control_py_module.merge_in_progress(root=root):
			return "No merge was left open."
		result = version_control_py_module.run_git_raw("merge", "--abort", root=root)
	except Exception as exc:  # noqa: BLE001 - said beside the error that led here
		return f"The merge it opened may still be open: {_said(exc)}"
	if result.returncode != 0:
		detail = (result.stderr or result.stdout).strip()
		return f"The merge it opened is still open: {detail}"
	return "The merge it had opened was aborted."


def _conclude(
	base: dict,
	*,
	old_head: str,
	generated: set[str],
	regenerate: Callable[[], list[str]],
	root: Path | None,
) -> dict:
	# Regenerated before `@Version Control - Add`, so the merge commit carries outputs drawn
	# from the merged tree. A tree that breaks a rule of `@Mdai Linter Standard - Ecosystem Rules` cannot be
	# regenerated; it concludes with the folder's own side of each generated
	# file, and the gate reports the break.
	regenerate_error = None
	try:
		generated = generated | set(regenerate())
	except Exception as exc:  # noqa: BLE001 - reported, and the gate judges it
		regenerate_error = f"{type(exc).__name__}: {exc}"
	# The merge's own paths and the generated files, never the folder at
	# large: another actor's dirty file stays out of the merge commit. A
	# generated file the merged tree does not hold has nothing to add.
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	tracked = set(_tracked(sorted(generated), root=root))
	to_add = sorted(
		set(_unmerged(root=root))
		| {path for path in generated if path in tracked or (folder / path).exists()}
	)
	if to_add:
		_git_or_raise(
			"add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
			stdin_text="\0".join(to_add),
			root=root,
		)
	# Git lists each file that conflicted under the message on a `#` line, and
	# keeps those lines where no editor opens, so `--cleanup=strip` drops them.
	_git_or_raise("commit", "--no-edit", "--cleanup=strip", "-q", root=root)
	return _brought_in(
		base,
		old_head=old_head,
		fast_forward=False,
		regenerated=regenerate_error is None,
		regenerate_error=regenerate_error,
		root=root,
	)


def _brought_in(
	base: dict,
	*,
	old_head: str,
	fast_forward: bool,
	regenerated: bool,
	regenerate_error: str | None = None,
	root: Path | None,
) -> dict:
	head = _current_head(root=root)
	result = {
		**base,
		"ok": True,
		"status": "brought_in",
		"head": head,
		"fast_forward": fast_forward,
		"regenerated": regenerated,
		"changed": version_control_py_module.run_git_list("diff", "--name-only", "--no-renames", "-z", old_head, head, root=root),
		"stranded_artifacts": stranded_artifacts(old_head=old_head, head=head, root=root),
	}
	if regenerate_error is not None:
		result["regenerate_error"] = regenerate_error
	return result


def _merge_refused(base: dict, *, status: str, reason: str, **extra: list[str]) -> dict:
	return {**base, "ok": False, "status": status, "reason": reason, **extra}


def _merge_conflict(base: dict, *, label: str, authored: list[str]) -> dict:
	return _merge_refused(
		base,
		status="conflict",
		reason=(
			f"{_opening(label)} conflicts with this folder in "
			"files that need judging, so no merge was opened: " + ", ".join(authored)
		),
		conflicts=authored,
	)


def _opening(label: str) -> str:
	return label[:1].upper() + label[1:]


def _said(exc: BaseException) -> str:
	return str(exc) or type(exc).__name__


def _tracked(paths: list[str], *, root: Path | None) -> list[str]:
	# Which of `paths` the index holds. Each is read as a path and never as a
	# pattern, since a file's name can hold a bracket or a star.
	if not paths:
		return []
	return version_control_py_module.run_git_list("--literal-pathspecs", "ls-files", "-z", "--", *paths, root=root)


def _unmerged(*, root: Path | None) -> list[str]:
	return sorted(set(version_control_py_module.run_git_list("diff", "--name-only", "--diff-filter=U", "-z", root=root)))


def _take_own_side(paths: list[str], *, root: Path | None) -> None:
	# A generated file is read by the tools that regenerate it, so its
	# conflict markers never stay on disk: the folder's own side goes back,
	# and the file stays unmerged until the merge concludes.
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	for rel in paths:
		target = folder / rel
		own = subprocess.run(
			["git", "-C", str(folder), "cat-file", "-p", f":2:{rel}"],
			capture_output=True,
		)
		if own.returncode == 0:
			target.write_bytes(own.stdout)
		elif target.exists():
			target.unlink()


def _holds_marker(rel: str, *, root: Path | None) -> bool:
	path = (root or py_bootstrap.GROVE_FOLDER_ROOT) / rel
	if not path.is_file():
		return False
	lines = path.read_bytes().decode("utf-8", errors="replace").splitlines()
	return any(line.startswith(_CONFLICT_MARKERS) for line in lines)


def _git_or_raise(*args: str, stdin_text: str | None = None, root: Path | None = None) -> None:
	result = version_control_py_module.run_git_raw(*args, stdin_text=stdin_text, root=root)
	if result.returncode != 0:
		detail = (result.stderr or result.stdout).strip()
		raise RuntimeError(f"git {args[0]} failed: {detail}")
