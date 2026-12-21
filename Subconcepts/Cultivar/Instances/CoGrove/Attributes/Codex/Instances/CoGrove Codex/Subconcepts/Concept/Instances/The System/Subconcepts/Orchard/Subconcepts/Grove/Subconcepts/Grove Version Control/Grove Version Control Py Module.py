import fcntl
import os
import re
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import py_bootstrap
import heading_hook_py_module
import py_lib_py_module
import version_control_branch_py_module
import version_control_merge_py_module
import version_control_py_module
import version_control_worktree_py_module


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
# The title limit in `@Commit a Writeset Standard - The Message - Title`.
TITLE_LIMIT = 72


def staging_branch_commit() -> str | None:
	return version_control_branch_py_module.branch_commit(STAGING_BRANCH)


def landings(*, since: str | None, until: str, root: Path | None = None) -> list[dict]:
	return [
		{"commit": commit, "title": title}
		for commit, title in version_control_py_module.commits(
			since=since, until=until, integrations_only=True, root=root
		)
	]


def title_fault(title: str) -> str | None:
	if "\n" in title:
		return "a title is one line"
	if len(title) > TITLE_LIMIT:
		return f"a title is {TITLE_LIMIT} characters at most, and this one is {len(title)}"
	return None


def release_tags() -> dict[str, str]:
	return version_control_py_module.tags(prefix=RELEASE_TAG_LETTER)


def release_tag(number: tuple[int, int]) -> str:
	major, minor = number
	return f"{RELEASE_TAG_LETTER}{major}.{minor}"


def numbered_releases(tags: dict[str, str]) -> dict[tuple[int, int], str | None]:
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
	readme = version_control_py_module.text_at(_README, commit=commit)
	named = _MATURITY.search(readme) if readme is not None else None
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
	# A folder cleared of tracked files can still hold an `@Artifact`.
	gone = version_control_py_module.changed_paths(old=old_head, new=head, removed_only=True, root=root)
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
		if not version_control_py_module.holds_path(folder, commit=head, root=root):
			stranded.append(collector)
	return stranded


def commit_writeset(
	writeset: list[Path],
	*,
	message: str,
) -> str:
	return _commit_writeset(writeset, message=message)["committed"]


def commit_writeset_result(writeset: list[Path], *, message: str) -> dict:
	return _commit_writeset(writeset, message=message)


_PRIVATE_FILES = "`@Commit a Writeset - Provides a Heading Hook - Keeps the Private Files`"


def _commit_writeset(
	writeset: list[Path],
	*,
	message: str,
) -> dict:
	paths = [py_lib_py_module.grove_path(path) for path in writeset]
	shared = [path for path in paths if not py_lib_py_module.is_artifact_path(path)]
	private = list(dict.fromkeys(path for path in paths if py_lib_py_module.is_artifact_path(path)))

	def respond(section: dict, _head: object) -> dict | None:
		consumer = heading_hook_py_module.consumer_module(section)
		return consumer.after_writeset(paths.copy(), message=message)

	previous = version_control_py_module.commit_of("HEAD") if shared else None
	outcome = heading_hook_py_module.run(
		operation=lambda _: version_control_py_module.commit_paths(shared, message=message),
		after=[heading_hook_py_module.Hook(
			reference=_PRIVATE_FILES, respond=respond, on_error="warn",
			shared_specs_at=lambda head: head,
			problem=lambda report: report.get("error") if report is not None else None,
		)],
	)
	if not outcome.succeeded:
		reasons = [response.error for response in outcome.before if response.error]
		raise RuntimeError(outcome.error or "\n".join(reasons) or "Writeset refused")
	result = {"committed": outcome.result}
	report = _private_report(private, responses=outcome.after)
	if report is not None:
		result["artifact_history"] = report
	if shared and previous != outcome.result:
		result.update(_regenerate(outcome.result))
	return result


def _regenerate(head: str, *, root: Path | None = None) -> dict:
	def respond(section: dict, _commit: object) -> dict:
		return heading_hook_py_module.consumer_module(section).generate_all(root=root)

	outcome = heading_hook_py_module.run(
		operation=lambda _: head,
		after=[heading_hook_py_module.Hook(
			reference="`@Grove Version Control - Provides a Heading Hook - Regenerates After a Commit`",
			respond=respond, on_error="warn", shared_specs_at=lambda commit: commit, root=root,
		)],
	)
	errors = [response.error for response in outcome.after if response.error]
	if errors:
		reason = "\n".join(errors) + " Retry with `pycli sync_probe_caches_py_script`."
		print(f"Commit {head} stands. {reason}", file=sys.stderr)
		return {"regenerated": False, "regenerate_error": reason}
	report = {"regenerated": bool(outcome.after)}
	for response in outcome.after:
		if response.value.get("committed"):
			report["cache_commit"] = response.value["head"]
	return report


def _private_report(private: list[str], *, responses: list[heading_hook_py_module.Response]) -> dict | None:
	# A warning leaves the shared commit successful. A missing section
	# leaves no response at all. Neither confirms the private save.
	missing = dict.fromkeys(private)
	report = None
	errors = []
	for response in responses:
		if response.error:
			source = response.section["path"] if response.section else response.reference
			errors.append(f"{source}: {response.error}")
		value = response.value
		if not isinstance(value, dict) or not isinstance(value.get("paths"), list):
			continue
		if not ("committed" in value or value.get("not_kept") or value.get("error")):
			continue
		for path in value["paths"]:
			if isinstance(path, str) and path in missing:
				missing.pop(path)
				report = value
	if missing:
		reason = "\n".join(errors) or f"No response from {_PRIVATE_FILES} accounted for these paths."
		error = f"{reason} Retry with `@Commit a Writeset`: {', '.join(missing)}"
		print(error, file=sys.stderr)
		return {"paths": list(missing), "error": error}
	for error in errors:
		print(error, file=sys.stderr)
	return report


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
	return _commit_writeset(writeset, message=message)


def format_commit_message(*, operation: str, target_abs: Path) -> str:
	# Folders key off the trailing-slash relpath (the path is the
	# identity); files key off the ``@``-prefixed stem, as a
	# `@Concept Reference` names the file.
	rel = py_lib_py_module.grove_path(target_abs)
	if target_abs.is_dir():
		return f"{operation}: {rel}/"
	return f"{operation}: @{target_abs.stem}"


def move(*, old_abs: Path, new_abs: Path) -> None:
	rel_old = py_lib_py_module.grove_path(old_abs)
	rel_new = py_lib_py_module.grove_path(new_abs)

	if new_abs.exists() or new_abs.is_symlink():
		raise ValueError(f"destination already exists: {rel_new}")

	# An `@Artifact` stays out of the history of the `@Grove`. An untracked
	# source can also move on disk without going through `@Version Control`.
	reason = "the destination is an `@Artifact`"
	if not py_lib_py_module.is_artifact_path(rel_new):
		try:
			version_control_py_module.move_path(rel_old, destination=rel_new)
			return
		except RuntimeError as exc:
			reason = str(exc)
	try:
		shutil.move(str(old_abs), str(new_abs))
	except OSError as exc:
		raise RuntimeError(f"Move failed through `@Version Control` ({reason}) and on disk ({exc}).") from exc


# ---------------------------------------------------------------------------
# Merging a Commit In
# ---------------------------------------------------------------------------

# Named for the first `@Workflow` that took turns, and kept: a run of an older
# copy of the code in the same folder still waits on this one.
_TURN_NAME = "cogrove-bring-staging-in.lock"


@contextmanager
def merge_turn(*, root: Path | None = None) -> Iterator[bool]:
	# Each folder takes its own turns. The `@Operating System` releases
	# the lock as soon as the process exits.
	state = version_control_worktree_py_module.worktree_state_folder(root=root)
	fd = os.open(state / _TURN_NAME, os.O_RDWR | os.O_CREAT)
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
	open_merge: bool = False,
	merge_as: str | None = None,
	message: str | None = None,
	root: Path | None = None,
) -> dict:
	head = version_control_py_module.current_commit(root=root)
	if base.get("head", head) != head:
		raise RuntimeError("The open folder moved while the incoming work was being read. Nothing was merged.")
	if version_control_py_module.merge_in_progress(root=root):
		return _merge_refused(
			base,
			status="merge_open",
			reason="A merge is already open in this folder. Conclude or abort it first.",
		)
	if version_control_py_module.is_ancestor(ancestor=commit, descendant=head, root=root):
		return {**base, "ok": True, "status": "current"}

	blocking = version_control_merge_py_module.merge_blockers(commit, head=head, root=root)
	if blocking:
		return _merge_refused(
			base,
			status="blocked",
			reason=(
				f"{_opening(label)} was not brought in. These files "
				"hold work the merge would include or overwrite. `@Commit a Writeset` them first: "
				+ ", ".join(blocking)
			),
			blocking=blocking,
		)

	# Decided before anything is opened, from a preview that touches nothing
	# on disk: what would conflict, and what the merge would write where the
	# folder holds an untracked file.
	fast_forward = version_control_py_module.is_ancestor(ancestor=head, descendant=commit, root=root)
	merged, conflicts = (
		(commit, []) if fast_forward else version_control_merge_py_module.preview_merge(head=head, commit=commit, root=root)
	)
	in_the_way = version_control_merge_py_module.untracked_in_the_way(old=head, new=merged, root=root)
	if in_the_way:
		return _merge_refused(
			base,
			status="in_the_way",
			reason=(
				f"{_opening(label)} was not brought in. It tracks a file at each of these paths, "
				"where this folder holds an untracked file. An untracked file "
				"is never written over. Move each aside, and run again: " + ", ".join(in_the_way)
			),
			in_the_way=in_the_way,
		)
	if fast_forward:
		version_control_merge_py_module.fast_forward(commit, expected=head, root=root)
		return _brought_in(base, old_head=head, fast_forward=True, root=root)

	generated = set(generated_paths())
	authored = [path for path in conflicts if path not in generated]
	if authored and not open_merge:
		return _merge_conflict(base, label=label, authored=authored)

	version_control_merge_py_module.begin_merge(commit, expected=head, name=merge_as, message=message, root=root)
	try:
		return _settle(
			base,
			label=label,
			old_head=head,
			generated=generated,
			open_merge=open_merge,
			root=root,
		)
	except BaseException as exc:
		aborted = _abort_own(old_head=head, incoming=commit, root=root)
		if not isinstance(exc, Exception):
			raise
		raise RuntimeError(f"{_said(exc)}. {aborted}") from exc


def conclude_merge_in(
	*,
	base: dict,
	generated_paths: Callable[[], set[str]],
	root: Path | None = None,
) -> dict:
	if not version_control_py_module.merge_in_progress(root=root):
		raise RuntimeError("no merge is open in this folder")
	head = version_control_py_module.current_commit(root=root)
	generated = set(generated_paths())
	version_control_merge_py_module.keep_local_files(generated, root=root)
	marked = version_control_merge_py_module.unresolved_paths(excluding=generated, root=root)
	if marked:
		return _merge_refused(
			base,
			status="unresolved",
			reason="These files still hold a conflict marker: " + ", ".join(marked),
			conflicts=marked,
		)
	return _conclude(base, old_head=head, root=root)


def abort_merge_in(*, base: dict, root: Path | None = None) -> dict:
	if not version_control_py_module.merge_in_progress(root=root):
		raise RuntimeError("no merge is open in this folder")
	version_control_merge_py_module.abort_merge(root=root)
	return {**base, "ok": True, "status": "aborted"}


def _settle(
	base: dict,
	*,
	label: str,
	old_head: str,
	generated: set[str],
	open_merge: bool,
	root: Path | None,
) -> dict:
	version_control_merge_py_module.keep_local_files(generated, root=root)
	# Read again from the merge itself. The preview was of the commit a moment
	# earlier, and a conflict it missed is never concluded with its markers
	# or left open unasked.
	authored = sorted(set(version_control_merge_py_module.conflicting_paths(root=root)) - generated)
	if authored and not open_merge:
		version_control_merge_py_module.abort_merge(root=root)
		return _merge_conflict(base, label=label, authored=authored)
	if authored:
		return {
			**base,
			"ok": True,
			"status": "opened",
			"conflicts": authored,
		}
	return _conclude(base, old_head=old_head, root=root)


def _abort_own(*, old_head: str, incoming: str, root: Path | None) -> str:
	try:
		if (
			version_control_py_module.current_commit(root=root) != old_head
			or version_control_py_module.merging_commit(root=root) != incoming
		):
			return "No merge of this run was left open."
		version_control_merge_py_module.abort_merge(root=root)
	except Exception as exc:  # noqa: BLE001 - said beside the error that led here
		return f"The merge it opened may still be open: {_said(exc)}"
	return "The merge it had opened was aborted."


def _conclude(base: dict, *, old_head: str, root: Path | None) -> dict:
	# Conflicts in outputs already hold our side. Never add clean outputs
	# from disk alongside the author's resolutions.
	version_control_merge_py_module.finish_merge(include=set(), root=root)
	return _brought_in(base, old_head=old_head, fast_forward=False, root=root)


def _brought_in(
	base: dict,
	*,
	old_head: str,
	fast_forward: bool,
	root: Path | None,
) -> dict:
	merge = version_control_py_module.current_commit(root=root)
	sync = {"regenerated": False} if fast_forward else _regenerate(merge, root=root)
	head = sync.get("cache_commit", merge)
	return {
		**base,
		"ok": True,
		"status": "brought_in",
		"head": head,
		"fast_forward": fast_forward,
		**sync,
		"changed": version_control_py_module.changed_paths(old=old_head, new=head, root=root),
		"stranded_artifacts": stranded_artifacts(old_head=old_head, head=head, root=root),
	}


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
