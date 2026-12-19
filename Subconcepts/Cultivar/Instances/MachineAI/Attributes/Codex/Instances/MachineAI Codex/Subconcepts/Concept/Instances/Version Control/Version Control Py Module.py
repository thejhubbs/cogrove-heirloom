import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import py_bootstrap


REMOTE_NAME = "origin"
UPSTREAM_NAME = "upstream"
_SIGN_IN = re.compile(r"://[^/\s]+@")
_SCP_ADDRESS = re.compile(r"^(?:[^/@:]+@)?([^/:]+):(.+)$")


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


def remote_address(name: str, *, as_written: bool = False, root: Path | None = None) -> str | None:
	# The machine can rewrite an address for transport. The identity of a host comes
	# from the original address even on a machine that reaches it another way.
	address = _setting(f"remote.{name}.url", root=root)
	if address is None or as_written:
		return address
	return run_git("remote", "get-url", name, root=root).strip()


def _setting(key: str, *, root: Path | None = None, local: bool = False) -> str | None:
	scope = ["--local"] if local else []
	result = run_git_raw("config", *scope, "--get", key, root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read {key}: {result.stderr.strip()}")
	return result.stdout.strip() or None


def same_repository(left: str, *, right: str) -> bool:
	return _repository_key(left) == _repository_key(right)


def _repository_key(address: str) -> str:
	text = address.strip()
	if "://" in text:
		host, _, path = text.split("://", 1)[1].partition("/")
		host = host.rsplit("@", 1)[-1]
	elif scp := _SCP_ADDRESS.match(text):
		host, path = scp[1], scp[2]
	else:
		return str(Path(text).resolve())
	return f"{host.lower()}/{path.strip('/').removesuffix('.git')}"


def repository_name(address: str) -> str:
	return Path(_repository_key(address)).name.removesuffix(".git")


def follow_branch(name: str, *, root: Path | None = None) -> None:
	# A local branch as the destination makes Git reject a move backwards or under an open folder.
	ref = f"refs/heads/{name}"
	_remote_git("fetch", REMOTE_NAME, f"{ref}:{ref}", root=root)


def remote_branch_commit(name: str, *, seconds: int = 60, root: Path | None = None) -> str:
	tracking = f"refs/remotes/{REMOTE_NAME}/{name}"
	_remote_git("fetch", REMOTE_NAME, f"refs/heads/{name}:{tracking}", seconds=seconds, root=root)
	commit = commit_of(tracking, root=root)
	if commit is None:
		raise RuntimeError(f"The remote gave no commit for `{name}`.")
	return commit


def source_commit(source: str, *, root: Path | None = None) -> str:
	# Asking about a separate history takes no tag or branch name into this one.
	listed = _remote_git("ls-remote", "--", source, "HEAD", root=root)
	commit = next(iter(listed.split()), None)
	if commit is None:
		raise RuntimeError(f"{repository_name(source)} holds no commit.")
	if commit_of(commit, root=root) is None:
		_remote_git("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--", source, "HEAD", root=root)
		if commit_of(commit, root=root) is None:
			raise RuntimeError(f"{repository_name(source)} moved while it was read. Run again.")
	return commit


def _remote_git(*args: str, root: Path | None, seconds: int = 60) -> str:
	try:
		result = subprocess.run(
			["git", "-C", str(root or py_bootstrap.GROVE_FOLDER_ROOT), *args],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			stdin=subprocess.DEVNULL,
			timeout=seconds,
			env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
		)
	except subprocess.TimeoutExpired:
		raise RuntimeError(f"it gave no answer in {seconds} seconds") from None
	except OSError as exc:
		raise RuntimeError(f"Could not run Git: {exc}") from None
	if result.returncode:
		said = _remote_refusal(result.stderr or result.stdout)
		raise RuntimeError(said or f"git {args[0]} exited {result.returncode}")
	return result.stdout


def _remote_refusal(output: str) -> str:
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
