from pathlib import Path, PurePosixPath

import git_py_module
import py_bootstrap
import version_control_branch_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Before a merge
# ---------------------------------------------------------------------------

def merge_blockers(commit: str, *, head: str, root: Path | None = None) -> list[str]:
	base = version_control_py_module.common_commit(left=head, right=commit, root=root)
	if base is None:
		raise RuntimeError("The two versions share no history.")
	incoming = set(version_control_py_module.changed_paths(old=base, new=commit, root=root))
	unfinished = set(version_control_py_module.uncommitted_paths(root=root))
	return sorted(set(git_py_module.prepared_paths(root=root)) | (unfinished & incoming))


def untracked_in_the_way(*, old: str, new: str, root: Path | None = None) -> list[str]:
	# Each path `new` holds and `old` lacks, where the folder holds a file git
	# does not track. Git writes a tracked file over an ignored one without a
	# word, and refuses over an untracked one, so each is named before
	# anything moves. Git is asked what is untracked, since on a disk that
	# folds case a file renamed by case alone is on disk already.
	arriving = git_py_module.read_paths(
		"diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", old, new, root=root
	)
	if not arriving:
		return []
	untracked = git_py_module.read_paths("ls-files", "--others", "--directory", "-z", root=root)
	files = {path for path in untracked if not path.endswith("/")}
	folders = tuple(path for path in untracked if path.endswith("/"))
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	in_the_way = []
	for rel in arriving:
		parents = {parent.as_posix() for parent in PurePosixPath(rel).parents}
		if rel in files or f"{rel}/" in folders or parents & files:
			in_the_way.append(rel)
		elif rel.startswith(folders) and (folder / rel).exists():
			in_the_way.append(rel)
	return in_the_way


def preview_merge(*, head: str, commit: str, root: Path | None = None) -> tuple[str, list[str]]:
	# The tree the merge would give, and each path that conflicts in it. Exit
	# 1 is a conflicted preview. The tree's id comes first, and the names
	# follow it. Nothing on disk is touched.
	result = git_py_module.run(
		"merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", head, commit,
		root=root,
	)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-tree failed: {result.stderr.strip()}")
	tree, *names = result.stdout.split("\0")
	return tree.strip(), sorted({name for name in names if name})


# ---------------------------------------------------------------------------
# `@Version Control Merge`
# ---------------------------------------------------------------------------

def fast_forward(commit: str, *, expected: str, root: Path | None = None) -> None:
	if version_control_py_module.current_commit(root=root) != expected:
		raise RuntimeError("The open folder moved while the work was reviewed.")
	# Git reports success for an older target that is already part of
	# this history. That would leave the caller at the wrong version.
	if not version_control_py_module.is_ancestor(ancestor=expected, descendant=commit, root=root):
		raise RuntimeError("The requested version would leave out local history.")
	git_py_module.read("merge", "--ff-only", "--no-overwrite-ignore", "-q", commit, root=root)


def begin_merge(
	commit: str, *, expected: str, name: str | None = None, message: str | None = None,
	root: Path | None = None,
) -> None:
	# Settle the id before anything opens. A name could have moved since the
	# preview, and a short id would not match the open merge below.
	incoming = version_control_py_module.commit_of(commit, id_only=True, root=root)
	if incoming is None:
		raise ValueError(f"Invalid commit id: {commit}")
	if version_control_py_module.current_commit(root=root) != expected:
		raise RuntimeError("The open folder moved after the preview.")
	# Git refuses to lose other unfinished work, but a merge writes over an
	# ignored file without a word and an abort then deletes it.
	merged, _ = preview_merge(head=expected, commit=incoming, root=root)
	in_the_way = untracked_in_the_way(old=expected, new=merged, root=root)
	if in_the_way:
		raise RuntimeError(f"The merge would overwrite untracked files: {', '.join(in_the_way)}")
	# The name contributes only to the message.
	if message is None and name is not None:
		here = version_control_branch_py_module.current_version_control_branch(root=root)
		message = f"Merge branch '{name}'"
		if here is not None and here != "master":
			message += f" into {here}"
	said = [] if message is None else ["-m", message]
	result = git_py_module.run("merge", "--no-commit", "--no-ff", *said, incoming, root=root)
	# Git also exits 1 after opening a merge with conflicts. A refusal to
	# start can leave another writer's merge open. Never abort that one.
	if result.returncode not in (0, 1) or version_control_py_module.merging_commit(root=root) != incoming:
		detail = (result.stderr or result.stdout).strip()
		raise RuntimeError(f"The merge refused to start: {detail}")


def conflicting_paths(*, root: Path | None = None) -> list[str]:
	return sorted(set(git_py_module.read_paths("diff", "--name-only", "--diff-filter=U", "-z", root=root)))


def keep_local_files(paths: set[str], *, root: Path | None = None) -> None:
	# Only touch actual conflicts. A path missing from stage 2 was removed
	# locally. A failed read of a present file must never imply deletion.
	own: dict[str, bool] = {}
	for entry in git_py_module.read_paths("ls-files", "--unmerged", "-z", root=root):
		info, _, path = entry.partition("\t")
		if path in paths:
			own[path] = own.get(path, False) or info.endswith(" 2")
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	for path, present in own.items():
		if present:
			git_py_module.read("--literal-pathspecs", "restore", "--ours", "--worktree", "--", path, root=root)
		else:
			(folder / path).unlink(missing_ok=True)


def unresolved_paths(*, excluding: set[str], root: Path | None = None) -> list[str]:
	# Inspect even a file someone already marked resolved by hand.
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	paths = set(conflicting_paths(root=root)) | set(git_py_module.prepared_paths(root=root))
	return [
		path for path in sorted(paths - excluding)
		if (item := folder / path).is_file() and not item.is_symlink() and _has_marker(item.read_bytes())
	]


def _resolved_on_disk(*, root: Path | None) -> set[str]:
	# If someone prepared a version with markers and then resolved them
	# on disk, conclude with that resolution. Other edits stay out.
	edited = set(git_py_module.read_paths("diff", "--name-only", "--no-renames", "-z", root=root))
	candidates = edited.intersection(git_py_module.prepared_paths(root=root)).difference(conflicting_paths(root=root))
	if not candidates:
		return set()
	resolved = set()
	for path in candidates.intersection(version_control_py_module.tracked_paths(root=root)):
		data = git_py_module.read_bytes("cat-file", "blob", f":{path}", root=root)
		if _has_marker(data):
			resolved.add(path)
	return resolved


def _has_marker(data: bytes) -> bool:
	return any(line.startswith((b"<<<<<<< ", b">>>>>>> ")) for line in data.splitlines())


def finish_merge(*, include: set[str], root: Path | None = None) -> None:
	if not version_control_py_module.merge_in_progress(root=root):
		raise RuntimeError("No merge is open in this folder.")
	# Take the edits to the conflicting files and the requested outputs,
	# never other work in the folder.
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	tracked = set(version_control_py_module.tracked_paths(root=root)) if include else set()
	paths = set(conflicting_paths(root=root)) | _resolved_on_disk(root=root) | {
		path for path in include if path in tracked or (folder / path).exists()
	}
	if paths:
		git_py_module.read(
			"--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
			root=root, stdin_text="\0".join(sorted(paths)),
		)
	# Omit the commented list of conflicts even when no editor opens.
	git_py_module.read("commit", "--no-edit", "--cleanup=strip", "-q", root=root)


def abort_merge(*, root: Path | None = None) -> None:
	git_py_module.read("merge", "--abort", root=root)
