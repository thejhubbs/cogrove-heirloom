from dataclasses import dataclass
from pathlib import Path

import git_py_module
import py_bootstrap


# ---------------------------------------------------------------------------
# `@Version Control Worktree`
# ---------------------------------------------------------------------------

def worktree_root(*, root: Path | None = None) -> Path | None:
	result = git_py_module.run("rev-parse", "--show-toplevel", root=root)
	if result.returncode == 0:
		return Path(result.stdout.removesuffix("\n")).resolve()
	# Git fails alike where there is no repository and where it cannot read the
	# one it found. Only the second leaves a `.git` at or above the folder.
	here = (root or py_bootstrap.GROVE_FOLDER_ROOT).resolve()
	if any((folder / ".git").exists() for folder in (here, *here.parents)):
		raise RuntimeError(f"Could not read the repository: {result.stderr.strip()}")
	return None


def worktree_state_folder(*, root: Path | None = None) -> Path:
	location = git_py_module.read("rev-parse", "--path-format=absolute", "--git-dir", root=root)
	return Path(location.removesuffix("\n")).resolve()


def is_linked_worktree(*, root: Path | None = None) -> bool:
	common = git_py_module.read("rev-parse", "--path-format=absolute", "--git-common-dir", root=root)
	return worktree_state_folder(root=root) != Path(common.removesuffix("\n")).resolve()


def primary_worktree(*, root: Path | None = None) -> Path:
	first = next(iter(registered_worktrees(root=root)), None)
	if first is None:
		raise RuntimeError("Could not locate the primary folder.")
	return first


@dataclass(frozen=True)
class Worktree:
	version_control_branch: str | None
	bare: bool
	gone: bool


def registered_worktrees(*, root: Path | None = None) -> dict[Path, Worktree]:
	found: dict[Path, Worktree] = {}
	listed = git_py_module.read("worktree", "list", "--porcelain", "-z", root=root)
	for block in listed.split("\0\0"):
		fields = dict(line.partition(" ")[::2] for line in block.split("\0"))
		if "worktree" not in fields:
			continue
		found[Path(fields["worktree"]).resolve()] = Worktree(
			version_control_branch=fields.get("branch", "").removeprefix("refs/heads/") or None,
			bare="bare" in fields,
			# Git marks an entry prunable when its folder is gone.
			gone="prunable" in fields,
		)
	return found


def open_worktree(folder: Path, *, name: str, commit: str, root: Path | None = None) -> None:
	git_py_module.read("worktree", "add", "-q", "-b", name, "--", str(folder), commit, root=root)


def remove_worktree(
	folder: Path, *, name: str, discard: bool = False, root: Path | None = None
) -> None:
	folders = registered_worktrees(root=root)
	location = folder.resolve()
	held = folders.get(location)
	if not held or held.version_control_branch != name or location == next(iter(folders)):
		raise RuntimeError(f"{folder} is not a separate folder open on `{name}`.")
	options = ["--force"] if discard else []
	try:
		git_py_module.read("worktree", "remove", *options, "--", str(location), root=root)
	except RuntimeError:
		# A process can keep a file open past the removal. Once registration
		# ends it is safe for the caller to report the leftover folder.
		if location in registered_worktrees(root=root):
			raise
