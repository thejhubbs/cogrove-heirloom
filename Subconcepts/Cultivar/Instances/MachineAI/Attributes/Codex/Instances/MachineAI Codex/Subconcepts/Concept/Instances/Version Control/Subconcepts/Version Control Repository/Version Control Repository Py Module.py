from dataclasses import dataclass
from pathlib import Path

import git_py_module
import py_bootstrap
import version_control_py_module
import version_control_remote_py_module


# ---------------------------------------------------------------------------
# `@Version Control Repository`
# ---------------------------------------------------------------------------

def start_repository(name: str, *, source: str | None = None, root: Path) -> str | None:
	# Existing files can start a history. Bringing in another history
	# needs an empty folder and must never switch an existing worktree.
	if (root / ".git").exists() or (source is not None and any(root.iterdir())):
		raise RuntimeError(f"Cannot start a new repository in {root}.")
	git_py_module.read("init", "-q", f"--initial-branch={name}", root=root)
	if source is None:
		return None
	commit = version_control_remote_py_module.source_commit(source, root=root)
	git_py_module.read("switch", "-q", "-C", name, commit, root=root)
	return commit


def has_commits(*, root: Path | None = None) -> bool:
	return version_control_py_module.commit_of("HEAD", root=root) is not None


def commit_identity(*, root: Path | None = None) -> tuple[bool, str]:
	keys = ("user.name", "user.email")
	missing = [key for key in keys if not git_py_module.setting(key, root=root)]
	if missing:
		return False, (
			f"{' and '.join(missing)} unset, and every commit needs both. "
			"Use git config --global <key> <value> for each, with `@The User`'s own name and email"
		)
	return True, f"{' and '.join(keys)} are set"


def local_setting(key: str, *, root: Path | None = None) -> str | None:
	return git_py_module.setting(key, root=root, local=True)


def set_local_setting(key: str, *, value: str | None, root: Path | None = None) -> None:
	if value is not None:
		git_py_module.read("config", "--local", "--", key, value, root=root)
	elif local_setting(key, root=root) is not None:
		git_py_module.read("config", "--local", "--unset", "--", key, root=root)


# ---------------------------------------------------------------------------
# `@Version Control Repository - Private History`
# ---------------------------------------------------------------------------

def private_history_folder(name: str, *, root: Path | None = None) -> Path:
	# Some metadata folders appear only once a feature is first used.
	reserved = {
		".", "..", "branches", "config", "head", "hooks", "index", "info", "logs",
		"modules", "objects", "packed-refs", "refs", "reftable", "worktrees",
	}
	if not name or Path(name).name != name or name.casefold() in reserved:
		raise ValueError("A private history needs a folder name of its own.")
	common = git_py_module.read("rev-parse", "--path-format=absolute", "--git-common-dir", root=root)
	return Path(common.removesuffix("\n")).resolve() / name


@dataclass(frozen=True)
class PrivateHistory:
	folder: Path
	location: Path

	def _git(self, *args: str, stdin_text: str | None = None) -> str:
		return git_py_module.read(
			"--literal-pathspecs", f"--git-dir={self.location}", f"--work-tree={self.folder}",
			*args, root=self.folder, stdin_text=stdin_text,
		)

	def _commit(self, name: str) -> str | None:
		result = git_py_module.run(
			f"--git-dir={self.location}", "rev-parse", "--verify", "-q", "--end-of-options",
			f"{name}^{{commit}}", root=self.folder,
		)
		if result.returncode == 1:
			if name == "HEAD":
				# rev-parse also returns 1 when the current commit is missing.
				# Only a history with no references can be treated as empty.
				refs = git_py_module.run(f"--git-dir={self.location}", "show-ref", "--head", root=self.folder)
				if refs.returncode != 1:
					detail = refs.stderr.strip() or "HEAD does not name a commit"
					raise RuntimeError(f"Could not read the private history: {detail}")
			return None
		if result.returncode:
			raise RuntimeError(f"Could not read the private history: {result.stderr.strip()}")
		return result.stdout.strip()

	def snapshot(self, *, commit: str | None = None) -> tuple[str | None, dict[str, bytes]]:
		if commit is not None and not version_control_py_module.valid_commit_id(commit):
			raise ValueError(f"Expected a private commit id, got {commit!r}")
		source = self._commit(commit or "HEAD")
		if source is None:
			if commit is not None:
				raise ValueError(f"The private history holds no commit {commit}")
			return None, {}

		# Read the names and objects from one tree. A staged or later change
		# to a path cannot alter the answer, even between the two calls.
		entries = []
		for row in self._git("ls-tree", "-rz", source).split("\0"):
			if row:
				info, path = row.split("\t", 1)
				mode, kind, oid = info.split()
				if kind != "blob" or mode == "120000":
					raise RuntimeError(f"Expected a private file at {path}")
				entries.append((oid, path))
		if not entries:
			return source, {}
		objects = git_py_module.read_bytes(
			f"--git-dir={self.location}", "cat-file", "--batch", root=self.folder,
			data="".join(f"{oid}\n" for oid, _ in entries).encode("ascii"),
		)
		contents = {}
		offset = 0
		for oid, path in entries:
			start = objects.index(b"\n", offset) + 1
			header = objects[offset:start - 1].decode("ascii")
			if not header.startswith(f"{oid} blob "):
				raise RuntimeError(f"Could not read {path} in {source}")
			end = start + int(header.split()[-1])
			contents[path] = objects[start:end]
			offset = end + 1
		return source, contents

	def tracked_paths(self) -> list[str]:
		return [path for path in self._git("ls-files", "-z").split("\0") if path]

	def staged_paths(self) -> list[str]:
		changes = self._git("diff", "--cached", "--no-renames", "--name-only", "-z")
		return [path for path in changes.split("\0") if path]

	def commit_paths(self, paths: list[str], *, message: str) -> str | None:
		return git_py_module.commit_paths(paths, message=message, root=self.folder, history=self.location)

	def log(self, paths: list[str]) -> list[tuple[str, str, str]]:
		if not paths or self._commit("HEAD") is None:
			return []
		listed = self._git("log", "-z", "--format=%H%x00%cI%x00%s", "--", *paths)
		parts = listed.removesuffix("\0").split("\0") if listed else []
		return list(zip(parts[::3], parts[1::3], parts[2::3], strict=True))

	def restore(self, path: str, *, commit: str, added_parent: str | None = None) -> str:
		source = self._commit(commit)
		if source is None:
			raise ValueError(f"The private history holds no commit {commit}")
		restore_from = source
		if not self._git("ls-tree", "-r", "--name-only", "-z", source, "--", path):
			# A folder may have acquired a parent since the version being
			# restored. Attach the older tree under it for this restore alone.
			earlier = path.removeprefix(f"{added_parent}/") if added_parent else path
			if earlier == path or not self._git("ls-tree", "-r", "--name-only", "-z", source, "--", earlier):
				raise ValueError(f"{path} is not in commit {source[:12]} of the private history")
			tree = self._git("rev-parse", f"{source}^{{tree}}").strip()
			restore_from = self._git("mktree", "-z", stdin_text=f"040000 tree {tree}\t{added_parent}\0").strip()
		self._git("restore", f"--source={restore_from}", "--worktree", "--", path)
		return source


def private_history(name: str, *, root: Path | None = None) -> PrivateHistory:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	location = private_history_folder(name, root=folder)
	# Pass the working folder each time. Moving it never leaves an old path
	# in the separate repository.
	history = PrivateHistory(folder=folder, location=location)
	if location.is_symlink() or (location.exists() and not (location / "HEAD").is_file()):
		raise RuntimeError(f"The location for the private history is already in use: {location}")
	if not location.exists():
		git_py_module.read("init", "-q", "--bare", f"--initial-branch={name}", str(location), root=folder)
		history._git("config", "status.showUntrackedFiles", "no")
	return history
