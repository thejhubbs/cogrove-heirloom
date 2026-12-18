import os
import subprocess
from pathlib import Path

import py_bootstrap
import py_lib_py_module
import version_control_py_module
import work_grove_py_module


# Inside the common git folder of the `@Grove`: a clone, a push and `@Create a Grove`
# each carry only the objects and refs of the `@Grove`'s own `@Version Control Repository`,
# so `@Artifact History` never leaves the `@Machine`.
_HISTORY_FOLDER = "artifacts"
_BRANCH = "artifacts"
_FIELD = "\x1f"


class NotHere(ValueError):
	pass


# ---------------------------------------------------------------------------
# The repository
# ---------------------------------------------------------------------------

def history_folder(*, root: Path | None = None) -> Path:
	common = version_control_py_module.run_git(
		"rev-parse", "--path-format=absolute", "--git-common-dir", root=root
	).strip()
	return Path(common).resolve() / _HISTORY_FOLDER


def _open(*, root: Path | None) -> Path | None:
	# One index serves the common git folder, so commits from a `@Work Grove`
	# and from the `@Grove - Primary` would corrupt each other.
	if py_lib_py_module.is_work_grove(root=root):
		return None
	history = history_folder(root=root)
	if not (history / "HEAD").is_file():
		# Bare, with no working folder of its own: each call passes the
		# `@Grove`'s, so a moved `@Orchard` leaves nothing pointing at the old path.
		# A second run of git init on the same folder changes nothing.
		version_control_py_module.run_git(
			"init", "-q", "--bare", f"--initial-branch={_BRANCH}", str(history), root=root
		)
		_git("config", "status.showUntrackedFiles", "no", history=history, root=root)
	return history


def _git_raw(
	*args: str, history: Path, root: Path | None, stdin_text: str | None = None
) -> subprocess.CompletedProcess[str]:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	return version_control_py_module.run_git_raw(
		f"--git-dir={history}", f"--work-tree={folder}", *args, stdin_text=stdin_text, root=folder
	)


def _git(*args: str, history: Path, root: Path | None, stdin_text: str | None = None) -> str:
	result = _git_raw(*args, history=history, root=root, stdin_text=stdin_text)
	if result.returncode != 0:
		detail = (result.stderr or result.stdout).strip()
		raise RuntimeError(f"git {args[0]} in `@Artifact History` failed: {detail}")
	return result.stdout


def _list(*args: str, history: Path, root: Path | None) -> list[str]:
	return [p for p in _git(*args, history=history, root=root).split("\0") if p]


def _head(*, history: Path, root: Path | None) -> str | None:
	found = _git_raw("rev-parse", "--verify", "-q", "HEAD", history=history, root=root)
	return found.stdout.strip() if found.returncode == 0 else None


# ---------------------------------------------------------------------------
# Committing
# ---------------------------------------------------------------------------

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
		for tracked in _list("ls-files", "-z", history=history, root=root)
		if any(tracked == rel or tracked.startswith(f"{rel}/") for rel in asked)
		and not (folder / tracked).exists()
	]
	return _commit(present=present, gone=gone, message=message, history=history, root=root)


def sweep(*, message: str, root: Path | None = None) -> str | None:
	history = _open(root=root)
	if history is None:
		return None
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	present = work_grove_py_module.artifact_files(folder)
	gone = [
		tracked
		for tracked in _list("ls-files", "-z", history=history, root=root)
		if not (folder / tracked).exists()
	]
	return _commit(present=present, gone=gone, message=message, history=history, root=root)


def _commit(
	*, present: list[str], gone: list[str], message: str, history: Path, root: Path | None
) -> str | None:
	# Pathspecs travel on stdin, as `commit_writeset` sends them, so a long
	# list stays clear of the length limit of a `@Command - Line`.
	if present:
		_git(
			"add", "--force", "--pathspec-from-file=-", "--pathspec-file-nul",
			history=history, root=root, stdin_text="\0".join(present),
		)
	if gone:
		_git(
			"rm", "--cached", "--quiet", "--pathspec-from-file=-", "--pathspec-file-nul",
			history=history, root=root, stdin_text="\0".join(gone),
		)
	head = _head(history=history, root=root)
	# A gone path that `HEAD` never held has nothing to record, and would
	# make the pathspec of the commit match no file.
	held = set(_list("ls-tree", "-r", "--name-only", "-z", "HEAD", history=history, root=root)) if head else set()
	pathspec = list(dict.fromkeys(present + [rel for rel in gone if rel in held]))
	if not pathspec:
		return head
	if head is not None:
		changed = set(_list("diff", "--cached", "--name-only", "--no-renames", "-z", "HEAD", history=history, root=root))
		if not changed.intersection(pathspec):
			return head
	# Pathspec-scoped, so what another run put in the index of
	# `@Artifact History` stays there for its own commit.
	_git(
		"-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", message,
		"--pathspec-from-file=-", "--pathspec-file-nul",
		history=history, root=root, stdin_text="\0".join(pathspec),
	)
	return _head(history=history, root=root)


# ---------------------------------------------------------------------------
# Reading and restoring
# ---------------------------------------------------------------------------

def _opened_for_a_reader(*, root: Path | None) -> Path:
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


def log(path: str, *, root: Path | None = None) -> list[dict]:
	rel = _artifact_path(path)
	history = _opened_for_a_reader(root=root)
	if _head(history=history, root=root) is None:
		return []
	# A path can name an entire folder. Git's --follow handles only one file.
	listed = _git(
		"log", f"--format=%H{_FIELD}%cI{_FIELD}%s", "--", rel, rel.removeprefix("Subconcepts/"),
		history=history, root=root,
	)
	entries = []
	for line in listed.splitlines():
		commit, date, subject = line.split(_FIELD, 2)
		entries.append({"commit": commit, "date": date, "message": subject})
	return entries


def restore(path: str, *, commit: str, root: Path | None = None) -> str:
	rel = _artifact_path(path)
	history = _opened_for_a_reader(root=root)
	found = _git_raw("rev-parse", "--verify", "-q", f"{commit}^{{commit}}", history=history, root=root)
	if found.returncode != 0:
		raise ValueError(f"`@Artifact History` holds no commit {commit}")
	source = found.stdout.strip()
	restore_from = source
	if not _list("ls-tree", "-r", "--name-only", "-z", source, "--", rel, history=history, root=root):
		earlier = rel.removeprefix("Subconcepts/")
		if not _list("ls-tree", "-r", "--name-only", "-z", source, "--", earlier, history=history, root=root):
			raise ValueError(f"{rel} is not in commit {source[:12]} of `@Artifact History`")
		# Give the old tree its current prefix for this restore alone. Git can then
		# compare the same path in the source and the index, even for a whole folder.
		tree = _git("rev-parse", f"{source}^{{tree}}", history=history, root=root).strip()
		restore_from = _git("mktree", stdin_text=f"040000 tree {tree}\tSubconcepts\n", history=history, root=root).strip()
	# Not in overlay mode, so a file the `@Artifact` gained since that commit is
	# taken away with the rest of the restore.
	_git("restore", f"--source={restore_from}", "--worktree", "--", rel, history=history, root=root)
	head = commit_paths([rel], message=f"Restore {rel} from {source[:12]}", root=root)
	if head is None:
		raise RuntimeError(f"the restore of {rel} was not committed to `@Artifact History`")
	return head
