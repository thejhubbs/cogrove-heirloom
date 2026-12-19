import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import py_bootstrap


REMOTE_NAME = "origin"
UPSTREAM_NAME = "upstream"
_SIGN_IN = re.compile(r"://[^/@\s]+@")


# ---------------------------------------------------------------------------
# Running git
# ---------------------------------------------------------------------------

def run_git_raw(
	*args: str, stdin_text: str | None = None, root: Path | None = None
) -> subprocess.CompletedProcess[str]:
	# stdin_text feeds a payload to git's stdin (e.g. a NUL-separated
	# pathspec via ``--pathspec-from-file=-``), keeping an unbounded path
	# list off the argv and clear of the length cap of a `@Command - Line`.
	return subprocess.run(
		["git", "-C", str(root or py_bootstrap.GROVE_FOLDER_ROOT), *args],
		capture_output=True,
		text=True,
		encoding="utf-8",
		input=stdin_text,
	)


def run_git(*args: str, root: Path | None = None) -> str:
	result = run_git_raw(*args, root=root)
	if result.returncode != 0:
		raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()}")
	return result.stdout


def run_git_list(*args: str, root: Path | None = None) -> list[str]:
	return [p for p in run_git(*args, root=root).split("\0") if p]


# ---------------------------------------------------------------------------
# `@Version Control - Remote`
# ---------------------------------------------------------------------------

def has_remote(*, root: Path | None = None) -> bool:
	# Only a successful listing can establish that this repository stands alone.
	return REMOTE_NAME in run_git("remote", root=root).splitlines()


def remote_address(name: str, *, root: Path | None = None) -> str | None:
	# Read the address as given. The machine can rewrite it for transport.
	return _setting(f"remote.{name}.url", root=root)


def _setting(key: str, *, root: Path | None = None, local: bool = False) -> str | None:
	scope = ["--local"] if local else []
	result = run_git_raw("config", *scope, "--get", key, root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read {key}: {result.stderr.strip()}")
	return result.stdout.strip() or None


def fetch(*refspecs: str, seconds: int = 60) -> str | None:
	# Signed in as git itself is on the `@Machine`, and never forced: git refuses
	# a refspec whose two sides have parted. A remote that never answers is
	# waited on no longer than `seconds`. What went wrong comes back as one
	# line, and nothing is raised, since a `@Machine` that is offline is no error.
	try:
		result = subprocess.run(
			["git", "-C", str(py_bootstrap.GROVE_FOLDER_ROOT), "fetch", REMOTE_NAME, *refspecs],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			stdin=subprocess.DEVNULL,
			timeout=seconds,
			# A remote that wants a password is not answered from an `@AI Session`
			# nobody is watching.
			env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
		)
	except subprocess.TimeoutExpired:
		return f"it gave no answer in {seconds} seconds"
	if result.returncode == 0:
		return None
	return _fetch_refusal(result.stderr or result.stdout) or f"git fetch exited {result.returncode}"


def _fetch_refusal(output: str) -> str:
	# Git says why on the line it marks, and follows it with advice. An
	# address can carry a sign-in, which is kept out of the report.
	lines = [line.strip() for line in output.splitlines() if line.strip()]
	marked = [line for line in lines if line.startswith(("fatal:", "error:", "!"))]
	said = (marked or lines or [""])[0]
	return _SIGN_IN.sub("://", " ".join(said.split()))


# ---------------------------------------------------------------------------
# `@Version Control Branch`
# ---------------------------------------------------------------------------

def commit_of(name: str, *, root: Path | None = None) -> str | None:
	result = run_git_raw("rev-parse", "-q", "--verify", f"{name}^{{commit}}", root=root)
	return result.stdout.strip() if result.returncode == 0 else None


def is_ancestor(*, ancestor: str, descendant: str, root: Path | None = None) -> bool:
	result = run_git_raw("merge-base", "--is-ancestor", ancestor, descendant, root=root)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-base failed: {result.stderr.strip()}")
	return result.returncode == 0


def current_version_control_branch(*, root: Path | None = None) -> str | None:
	result = run_git_raw("symbolic-ref", "--short", "-q", "HEAD", root=root)
	return result.stdout.strip() if result.returncode == 0 else None


# ---------------------------------------------------------------------------
# What is not committed
# ---------------------------------------------------------------------------

def paths_held_by_add(*, root: Path | None = None) -> list[str]:
	return sorted(set(run_git_list("diff", "--cached", "--name-only", "--no-renames", "-z", root=root)))


def uncommitted_paths(*, root: Path | None = None) -> list[str]:
	# What ``git status`` lists. A path that is `@Version Control - Ignored` is
	# not listed.
	tracked = run_git_list("diff", "HEAD", "--name-only", "--no-renames", "-z", root=root)
	untracked = run_git_list("ls-files", "--others", "--exclude-standard", "-z", root=root)
	return sorted(set(tracked) | set(untracked))


def untracked_in_the_way(*, old: str, new: str, root: Path | None = None) -> list[str]:
	# Each path `new` holds and `old` lacks, where the folder holds a file git
	# does not track. Git writes a tracked file over an ignored one without a
	# word, and refuses over an untracked one, so each is named before
	# anything moves. Git is asked what is untracked, since on a disk that
	# folds case a file renamed by case alone is on disk already.
	arriving = run_git_list(
		"diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", old, new, root=root
	)
	if not arriving:
		return []
	untracked = run_git_list("ls-files", "--others", "--directory", "-z", root=root)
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


# ---------------------------------------------------------------------------
# `@Version Control - Merge`
# ---------------------------------------------------------------------------

def merge_in_progress(*, root: Path | None = None) -> bool:
	# Asked of git, never read from ``.git/MERGE_HEAD``: in a
	# `@Version Control Worktree` ``.git`` is a file, and ``MERGE_HEAD`` sits
	# under ``.git/worktrees/<name>/`` of the folder that holds the history.
	return run_git_raw("rev-parse", "-q", "--verify", "MERGE_HEAD", root=root).returncode == 0


def preview_merge(*, head: str, commit: str, root: Path | None = None) -> tuple[str, list[str]]:
	# The tree the merge would give, and each path that conflicts in it. Exit
	# 1 is a conflicted preview. The tree's id comes first, and the names
	# follow it. Nothing on disk is touched.
	result = run_git_raw(
		"merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", head, commit,
		root=root,
	)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-tree failed: {result.stderr.strip()}")
	tree, *names = result.stdout.split("\0")
	return tree.strip(), sorted({name for name in names if name})


# ---------------------------------------------------------------------------
# `@Version Control Worktree`
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Worktree:
	version_control_branch: str | None
	bare: bool
	gone: bool


def registered_worktrees(*, root: Path | None = None) -> dict[Path, Worktree]:
	found: dict[Path, Worktree] = {}
	for block in run_git("worktree", "list", "--porcelain", root=root).strip().split("\n\n"):
		fields = dict(line.partition(" ")[::2] for line in block.splitlines())
		if "worktree" not in fields:
			continue
		found[Path(fields["worktree"]).resolve()] = Worktree(
			version_control_branch=fields.get("branch", "").removeprefix("refs/heads/") or None,
			bare="bare" in fields,
			# Git marks an entry prunable when its folder is gone.
			gone="prunable" in fields,
		)
	return found
