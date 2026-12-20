from pathlib import Path

import git_py_module
import version_control_py_module
import version_control_remote_py_module
import version_control_worktree_py_module


# ---------------------------------------------------------------------------
# `@Version Control Branch`
# ---------------------------------------------------------------------------

def create_branch(name: str, *, commit: str, root: Path | None = None) -> None:
	git_py_module.read("branch", "--", name, commit, root=root)


def branch_commit(name: str, *, root: Path | None = None) -> str | None:
	return version_control_py_module.commit_of(git_py_module.ref("heads", name=name, root=root), root=root)


def valid_branch_name(name: str, *, root: Path | None = None) -> bool:
	result = git_py_module.run("check-ref-format", "--branch", name, root=root)
	# A shorthand for another name, such as @{-1}, is no name of its own.
	return result.returncode == 0 and result.stdout.rstrip("\n") == name


def current_version_control_branch(*, root: Path | None = None) -> str | None:
	result = git_py_module.run("symbolic-ref", "-q", "HEAD", root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read the open `@Version Control Branch`: {result.stderr.strip()}")
	return result.stdout.strip().removeprefix("refs/heads/")


def advance_branch(name: str, *, expected: str, commit: str, root: Path | None = None) -> None:
	# The old value is part of the write. Even an intervening move onto
	# another ancestor of the new commit invalidates the caller's review.
	if not version_control_py_module.is_ancestor(ancestor=expected, descendant=commit, root=root):
		raise RuntimeError(f"Moving `{name}` there would lose history.")
	if any(tree.version_control_branch == name for tree in version_control_worktree_py_module.registered_worktrees(root=root).values()):
		raise RuntimeError(f"`{name}` is open in a folder.")
	git_py_module.read("update-ref", f"refs/heads/{name}", commit, expected, root=root)


def integrate_branch(
	name: str, *, expected: str, commit: str, title: str, summary: str, root: Path | None = None
) -> str:
	if not version_control_py_module.is_ancestor(ancestor=expected, descendant=commit, root=root):
		raise RuntimeError(f"The work lacks part of the history of `{name}`.")
	merged = git_py_module.read(
		"commit-tree", f"{commit}^{{tree}}", "-p", expected, "-p", commit,
		"-m", title, "-m", summary, root=root,
	).strip()
	advance_branch(name, expected=expected, commit=merged, root=root)
	return merged


def delete_branch(name: str, *, expected: str, root: Path | None = None) -> None:
	if any(tree.version_control_branch == name for tree in version_control_worktree_py_module.registered_worktrees(root=root).values()):
		raise RuntimeError(f"`{name}` is still open in a folder.")
	git_py_module.read("update-ref", "-d", f"refs/heads/{name}", expected, root=root)


# ---------------------------------------------------------------------------
# What to run by hand
# ---------------------------------------------------------------------------

def open_branch_instruction(name: str, *, start: str | None = None) -> str:
	return f"git switch {name}" if start is None else f"git switch -c {name} {start}"


def missing_branch_instruction(name: str, *, start: str | None, root: Path | None = None) -> str:
	if version_control_remote_py_module.has_remote(root=root):
		return f"git fetch {version_control_remote_py_module.REMOTE_NAME} {name}:{name}"
	if start is not None:
		return f"git branch {name} {start}"
	return f"git branch -m <first branch> {name}"
