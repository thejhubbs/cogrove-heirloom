import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import py_bootstrap


SYSTEM_NAME = "git"
REMOTE_NAME = "origin"
UPSTREAM_NAME = "upstream"
_PENDING_REMOTE = "create-a-remote-repository.made"
_SIGN_IN = re.compile(r"://[^/\s]+@")
_SCP_ADDRESS = re.compile(r"^(?:[^/@:]+@)?([^/:]+):(.+)$")


# ---------------------------------------------------------------------------
# Running git
# ---------------------------------------------------------------------------

def _run(
	*args: str, stdin_text: str | None = None, root: Path | None = None
) -> subprocess.CompletedProcess[str]:
	# Binary pipes keep line endings intact in filenames, file contents and
	# NUL-separated path lists. A long list can travel over stdin in one call.
	try:
		result = subprocess.run(
			["git", "-C", str(root or py_bootstrap.GROVE_FOLDER_ROOT), *args],
			capture_output=True,
			input=stdin_text.encode("utf-8", errors="surrogateescape") if stdin_text is not None else None,
		)
	except OSError as exc:
		raise RuntimeError(f"Could not run Git: {exc}") from None
	return subprocess.CompletedProcess(
		result.args, result.returncode,
		result.stdout.decode("utf-8", errors="surrogateescape"),
		result.stderr.decode("utf-8", errors="replace"),
	)


def _git(*args: str, root: Path | None = None, stdin_text: str | None = None) -> str:
	result = _run(*args, root=root, stdin_text=stdin_text)
	if result.returncode:
		detail = (result.stderr or result.stdout).strip()
		raise RuntimeError(f"git {args[0]} failed: {detail}")
	return result.stdout


def _paths(*args: str, root: Path | None = None) -> list[str]:
	return [p for p in _git(*args, root=root).split("\0") if p]


# ---------------------------------------------------------------------------
# `@Version Control Repository`
# ---------------------------------------------------------------------------

def start_repository(name: str, *, source: str | None = None, root: Path) -> str | None:
	# Existing files can start a history. Bringing in another history
	# needs an empty folder and must never switch an existing worktree.
	if (root / ".git").exists() or (source is not None and any(root.iterdir())):
		raise RuntimeError(f"Cannot start a new repository in {root}.")
	_git("init", "-q", f"--initial-branch={name}", root=root)
	if source is None:
		return None
	commit = source_commit(source, root=root)
	_git("switch", "-q", "-C", name, commit, root=root)
	return commit


def create_branch(name: str, *, commit: str, root: Path | None = None) -> None:
	_git("branch", "--", name, commit, root=root)


def local_source(address: str) -> Path | None:
	# A drive letter on Windows is part of the local path.
	path = Path(address)
	if "://" in address or (not path.drive and _SCP_ADDRESS.match(address)):
		return None
	return path.resolve()


def has_commits(*, root: Path | None = None) -> bool:
	return commit_of("HEAD", root=root) is not None


def commit_identity(*, root: Path | None = None) -> tuple[bool, str]:
	keys = ("user.name", "user.email")
	missing = [key for key in keys if not _setting(key, root=root)]
	if missing:
		return False, (
			f"{' and '.join(missing)} unset, and every commit needs both. "
			"Use git config --global <key> <value> for each, with `@The User`'s own name and email"
		)
	return True, f"{' and '.join(keys)} are set"


def open_branch_instruction(name: str, *, start: str | None = None) -> str:
	return f"git switch {name}" if start is None else f"git switch -c {name} {start}"


def missing_branch_instruction(name: str, *, start: str | None, root: Path | None = None) -> str:
	if has_remote(root=root):
		return f"git fetch {REMOTE_NAME} {name}:{name}"
	if start is not None:
		return f"git branch {name} {start}"
	return f"git branch -m <first branch> {name}"


# ---------------------------------------------------------------------------
# `@Version Control - Remote`
# ---------------------------------------------------------------------------

def add_remote(name: str, *, address: str, root: Path | None = None) -> None:
	_git("remote", "add", "--", name, address, root=root)


def has_remote(*, root: Path | None = None) -> bool:
	# Only a successful listing can establish that this repository stands alone.
	return REMOTE_NAME in _git("remote", root=root).splitlines()


def remote_address(name: str, *, as_written: bool = False, root: Path | None = None) -> str | None:
	# The machine can rewrite an address for transport. The identity of a host comes
	# from the original address even on a machine that reaches it another way.
	address = _setting(f"remote.{name}.url", root=root)
	if address is None or as_written:
		return address
	return _git("remote", "get-url", name, root=root).strip()


def _setting(key: str, *, root: Path | None = None, local: bool = False) -> str | None:
	scope = ["--local"] if local else []
	result = _run("config", *scope, "--get", key, root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read {key}: {result.stderr.strip()}")
	return result.stdout.strip() or None


def pending_remote(*, root: Path | None = None) -> str | None:
	return _setting(_PENDING_REMOTE, root=root, local=True)


def remember_pending_remote(address: str | None, *, root: Path | None = None) -> None:
	if address is None:
		if pending_remote(root=root) is not None:
			_git("config", "--local", "--unset", _PENDING_REMOTE, root=root)
	else:
		_git("config", "--local", _PENDING_REMOTE, address, root=root)


def display_address(address: str, *, abbreviate: bool = True) -> str:
	shown = _SIGN_IN.sub("://", address)
	return shown.removesuffix(".git") if abbreviate else shown


def same_repository(left: str, *, right: str) -> bool:
	return _repository_key(left) == _repository_key(right)


def _repository_key(address: str) -> str:
	text = address.strip()
	if "://" in text:
		host, _, path = text.split("://", 1)[1].partition("/")
		host = host.rsplit("@", 1)[-1]
	elif not Path(text).drive and (scp := _SCP_ADDRESS.match(text)):
		host, path = scp[1], scp[2]
	else:
		return str(Path(text).resolve())
	return f"{host.lower()}/{path.strip('/').removesuffix('.git')}"


def repository_name(address: str) -> str:
	return Path(_repository_key(address)).name.removesuffix(".git")


@dataclass(frozen=True)
class RemoteNames:
	branches: dict[str, str]
	tags: dict[str, str]


def remote_names(
	*, read: Callable[[], dict[str, str]] | None = None, root: Path | None = None
) -> RemoteNames:
	if read is None:
		listed = _remote_git("ls-remote", "--refs", REMOTE_NAME, root=root)
		held = {}
		for line in listed.splitlines():
			value, ref = line.split("\t", 1)
			held[ref] = value
	else:
		held = read()
	return RemoteNames(
		branches={ref.removeprefix("refs/heads/"): value for ref, value in held.items() if ref.startswith("refs/heads/")},
		tags={ref.removeprefix("refs/tags/"): value for ref, value in held.items() if ref.startswith("refs/tags/")},
	)


def _ref(kind: str, *, name: str, root: Path | None) -> str:
	ref = f"refs/{kind}/{name}"
	if _run("check-ref-format", ref, root=root).returncode:
		raise ValueError(f"Invalid name: {name}")
	return ref


def push(
	*, branches: dict[str, str | None], tags: list[str], send: Callable[..., None] | None = None,
	root: Path | None = None,
) -> None:
	# Build only ordinary, non-forcing updates. In particular, an empty
	# request must not fall through to Git's configured default push.
	specs = []
	for name, commit in branches.items():
		ref = _ref("heads", name=name, root=root)
		if commit is not None:
			held = commit_of(commit, id_only=True, root=root)
			if held is None:
				raise ValueError(f"Invalid commit id: {commit}")
			commit = held
		specs.append(f"{commit or ref}:{ref}")
	for name in tags:
		ref = _ref("tags", name=name, root=root)
		specs.append(f"{ref}:{ref}")
	if not specs:
		return
	# Both transports pass these arguments after the remote address.
	# An inherited push.followTags must never publish an unrequested tag.
	updates = ["--no-follow-tags", *specs]
	if send is None:
		_remote_git("push", REMOTE_NAME, *updates, root=root)
	else:
		send(refspecs=updates)


def follow_branch(
	name: str, *, tag: str | None = None, receive: Callable[..., None] | None = None, root: Path | None = None
) -> None:
	# A local branch as the destination rejects a move backwards or under an open folder.
	ref = _ref("heads", name=name, root=root)
	specs = [f"{ref}:{ref}"]
	if tag is not None:
		ref = _ref("tags", name=tag, root=root)
		specs.append(f"{ref}:{ref}")
	if receive is None:
		_remote_git("fetch", REMOTE_NAME, *specs, root=root)
	else:
		receive(refspecs=specs)


def remote_branch_commit(name: str, *, seconds: int = 60, root: Path | None = None) -> str:
	ref = _ref("heads", name=name, root=root)
	tracking = f"refs/remotes/{REMOTE_NAME}/{name}"
	_remote_git("fetch", REMOTE_NAME, f"{ref}:{tracking}", seconds=seconds, root=root)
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

def current_commit(*, root: Path | None = None) -> str:
	return _git("rev-parse", "--verify", "HEAD", root=root).strip()


def commit_of(name: str, *, id_only: bool = False, root: Path | None = None) -> str | None:
	if id_only:
		# An approval can name an abbreviated id. A branch or tag with
		# that spelling must never redirect the approval to another commit.
		if not valid_commit_id(name):
			return None
		matches = _git("rev-parse", f"--disambiguate={name.lower()}", root=root).splitlines()
		if len(matches) != 1:
			return None
		name = matches[0]
		if _git("cat-file", "-t", name, root=root).strip() != "commit":
			return None
		return name
	result = _run("rev-parse", "-q", "--verify", "--end-of-options", f"{name}^{{commit}}", root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read the commit: {result.stderr.strip()}")
	return result.stdout.strip()


def branch_commit(name: str, *, root: Path | None = None) -> str | None:
	return commit_of(_ref("heads", name=name, root=root), root=root)


def valid_branch_name(name: str, *, root: Path | None = None) -> bool:
	result = _run("check-ref-format", "--branch", name, root=root)
	# A shorthand for another name, such as @{-1}, is no name of its own.
	return result.returncode == 0 and result.stdout.rstrip("\n") == name


def valid_commit_id(name: str) -> bool:
	return re.fullmatch(r"[0-9a-fA-F]{7,64}", name) is not None


def common_commit(*, left: str, right: str, root: Path | None = None) -> str | None:
	result = _run("merge-base", left, right, root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not compare the histories: {result.stderr.strip()}")
	return result.stdout.strip()


def is_ancestor(*, ancestor: str, descendant: str, root: Path | None = None) -> bool:
	result = _run("merge-base", "--is-ancestor", ancestor, descendant, root=root)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-base failed: {result.stderr.strip()}")
	return result.returncode == 0


def current_version_control_branch(*, root: Path | None = None) -> str | None:
	result = _run("symbolic-ref", "-q", "HEAD", root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read the open `@Version Control Branch`: {result.stderr.strip()}")
	return result.stdout.strip().removeprefix("refs/heads/")


def advance_branch(name: str, *, expected: str, commit: str, root: Path | None = None) -> None:
	# The old value is part of the write. Even an intervening move onto
	# another ancestor of the new commit invalidates the caller's review.
	if not is_ancestor(ancestor=expected, descendant=commit, root=root):
		raise RuntimeError(f"Moving `{name}` there would lose history.")
	if any(tree.version_control_branch == name for tree in registered_worktrees(root=root).values()):
		raise RuntimeError(f"`{name}` is open in a folder.")
	_git("update-ref", f"refs/heads/{name}", commit, expected, root=root)


def integrate_branch(
	name: str, *, expected: str, commit: str, title: str, summary: str, root: Path | None = None
) -> str:
	if not is_ancestor(ancestor=expected, descendant=commit, root=root):
		raise RuntimeError(f"The work lacks part of the history of `{name}`.")
	merged = _git(
		"commit-tree", f"{commit}^{{tree}}", "-p", expected, "-p", commit,
		"-m", title, "-m", summary, root=root,
	).strip()
	advance_branch(name, expected=expected, commit=merged, root=root)
	return merged


# ---------------------------------------------------------------------------
# `@Version Control - History` and `@Version Control - Lineage`
# ---------------------------------------------------------------------------

def commits(
	*, since: str | None, until: str, integrations_only: bool = False, root: Path | None = None
) -> list[tuple[str, str]]:
	options = ["--first-parent", "--merges"] if integrations_only else []
	span = until if since is None else f"{since}..{until}"
	return _titles(*options, span, root=root)


def first_commits(commit: str, *, root: Path | None = None) -> list[tuple[str, str]]:
	return _titles("--max-parents=0", commit, root=root)


def _titles(*args: str, root: Path | None) -> list[tuple[str, str]]:
	listed = _git("log", "-z", "--format=%H%x00%s", *args, "--", root=root)
	parts = listed.removesuffix("\0").split("\0") if listed else []
	return list(zip(parts[::2], parts[1::2], strict=True))


def commit_count(*, since: str, until: str, root: Path | None = None) -> int:
	return int(_git("rev-list", "--count", f"{since}..{until}", "--", root=root))


def changed_paths(*, old: str, new: str, removed_only: bool = False, root: Path | None = None) -> list[str]:
	options = ["--diff-filter=D"] if removed_only else []
	return _paths("diff", "--name-only", "--no-renames", "-z", *options, old, new, "--", root=root)


def same_files(*, left: str, right: str, root: Path | None = None) -> bool:
	trees = _git("rev-parse", f"{left}^{{tree}}", f"{right}^{{tree}}", root=root).splitlines()
	return trees[0] == trees[1]


def join_history(commit: str, *, expected: str, message: str, root: Path | None = None) -> str:
	# The files, including any work on disk, stay as they were.
	joined = _git(
		"commit-tree", f"{expected}^{{tree}}", "-p", expected, "-p", commit, "-m", message, root=root
	).strip()
	_git("update-ref", "-m", message.splitlines()[0], "HEAD", joined, expected, root=root)
	return joined


def holds_path(path: str, *, commit: str, root: Path | None = None) -> bool:
	return bool(_paths("--literal-pathspecs", "ls-tree", "--name-only", "-z", commit, "--", path, root=root))


def text_at(path: str, *, commit: str, root: Path | None = None) -> str | None:
	if not holds_path(path, commit=commit, root=root):
		return None
	return _git("cat-file", "blob", f"{commit}:{path}", root=root)


def folders_at(path: str, *, commit: str, root: Path | None = None) -> list[str] | None:
	if not holds_path(path, commit=commit, root=root):
		return None
	return _paths("ls-tree", "-d", "--name-only", "-z", f"{commit}:{path}", root=root)


def revert(commit: str, *, root: Path | None = None) -> list[str]:
	# Reverse the change relative to the receiving line, including for a
	# titled merge. Applying the patch leaves the index out of the operation.
	if merge_in_progress(root=root):
		raise RuntimeError("A merge is open in this folder.")
	held = commit_of(commit, root=root)
	if held is None or not is_ancestor(ancestor=held, descendant=current_commit(root=root), root=root):
		raise RuntimeError("The current history does not include that commit.")
	parents = _git("rev-list", "-1", "--parents", held, "--", root=root).split()[1:]
	span = [parents[0], held] if parents else ["--root", held]
	paths = _paths("diff-tree", "-r", "--no-commit-id", "--name-only", "--no-renames", "-z", *span, root=root)
	if not paths:
		return []
	if set(paths).intersection(uncommitted_paths(root=root)):
		raise RuntimeError("The reversal would affect unfinished work.")
	patch = _binary(
		"diff-tree", "-r", "-p", "--no-commit-id", "--binary", "--no-renames", "--no-ext-diff",
		"--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", *span, root=root,
	)
	_binary("apply", "--reverse", "--whitespace=nowarn", "-", root=root, data=patch)
	return paths


def tags(*, prefix: str = "", root: Path | None = None) -> dict[str, str]:
	listed = _git("for-each-ref", "--format=%(objectname) %(refname:strip=2)", "refs/tags", root=root)
	found = {}
	for line in listed.splitlines():
		held, _, name = line.partition(" ")
		if name.startswith(prefix):
			found[name] = held
	return found


def make_tag(name: str, *, commit: str, root: Path | None = None) -> None:
	# Keep a plain tag even where a machine signs tags by default.
	_git("tag", "--no-sign", "--", name, commit, root=root)


# ---------------------------------------------------------------------------
# Paths and `@Version Control - Commit`
# ---------------------------------------------------------------------------

def ignore_files(
	groups: list[tuple[str, tuple[str, ...], tuple[str, ...]]], *, ignored_source: str, searchable_source: str
) -> dict[str, str]:
	ignored = [f"# {ignored_source}", "# An ignore line of your own goes in .git/info/exclude."]
	searchable = [
		f"# {searchable_source}",
		"# ripgrep and the search of the IDE leave out what .gitignore lists, and each line here brings a path back into both.",
	]
	for label, patterns, exceptions in groups:
		if patterns:
			ignored.extend(["", f"# {label}", *patterns])
		if exceptions:
			searchable.extend(["", f"# {label}", *("!" + line for line in exceptions)])
	return {".gitignore": "\n".join(ignored) + "\n", ".ignore": "\n".join(searchable) + "\n"}


def listed_paths(
	*, name: str | None = None, under: str | None = None, root: Path | None = None
) -> list[str]:
	# The index can list the same path for both sides of a conflict.
	prefix = f"{under}/" if under else ""
	paths = [f"{prefix}*/{name}", f"{prefix}{name}"] if name else [prefix] if prefix else []
	listed = _paths("ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", *paths, root=root)
	return list(dict.fromkeys(listed))


def ignored_paths(
	*, under: str, folder: str, name: str | None = None, root: Path | None = None
) -> list[str]:
	# Narrow the walk to the requested folders rather than traversing every
	# ignored dependency, build output and cache on disk.
	pattern = f":(glob){under}/**/{folder}/**"
	if name is not None:
		pattern += f"/{name}"
	return _paths("ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", pattern, root=root)


def folders_under(path: str, *, commit: str, root: Path | None = None) -> list[str]:
	return _paths(
		"--literal-pathspecs", "ls-tree", "-r", "-d", "--name-only", "-z", commit, "--", path, root=root
	)


def tracked_paths(*, root: Path | None = None) -> list[str]:
	return sorted(set(_paths("ls-files", "--cached", "-z", root=root)))


def move_path(path: str, *, destination: str, root: Path | None = None) -> None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	target = folder / destination
	if target.exists() or target.is_symlink():
		raise ValueError(f"destination already exists: {destination}")
	_git("mv", "--", path, destination, root=root)


def commit_paths(paths: list[str], *, message: str, root: Path | None = None) -> str:
	# Even a commit that would have nothing to do must refuse here. An
	# addition to the index of an open merge could be lost on abort.
	if merge_in_progress(root=root):
		raise RuntimeError("A merge is open in this folder. Conclude or abort the merge first.")
	commit = _commit_paths(paths, message=message, root=root)
	if commit is None:
		raise RuntimeError("There is no commit and no change to commit.")
	return commit


def _commit_paths(
	paths: list[str], *, message: str, root: Path | None, history: Path | None = None
) -> str | None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	options = ["--literal-pathspecs"]
	if history is not None:
		options.extend([f"--git-dir={history}", f"--work-tree={folder}"])

	def git(*args: str, inputs: list[str] | None = None) -> str:
		# One commit even for a list longer than the command line can hold.
		# A name containing a line break or a wildcard is still one literal name.
		if inputs is None:
			return _git(*options, *args, root=folder)
		return _git(
			*options, *args, "--pathspec-from-file=-", "--pathspec-file-nul",
			root=folder, stdin_text="\0".join(inputs),
		)

	def current() -> str | None:
		result = _run(*options, "rev-parse", "-q", "--verify", "HEAD", root=folder)
		if result.returncode == 1:
			return None
		if result.returncode:
			raise RuntimeError(f"Could not read the current commit: {result.stderr.strip()}")
		return result.stdout.strip()

	named = []
	for path in paths:
		pure = PurePosixPath(path)
		if not path or "\0" in path or pure.is_absolute() or ".." in pure.parts:
			raise ValueError(f"Expected a path inside the folder: {path!r}")
		# Git lists what changed as `notes/one`, so `notes/` and `./notes` have
		# to read as `notes` before the two are compared.
		named.append(pure.as_posix())
	asked = list(dict.fromkeys(named))
	head = current()
	if not asked:
		return head
	present = [path for path in asked if (folder / path).exists() or (folder / path).is_symlink()]
	if present:
		# A separate history can track files ignored by the main repository.
		force = ["--force"] if history is not None else []
		git("add", *force, inputs=present)
	selected = set(present)
	# A move may have removed a path this repository never held.
	if head and len(present) != len(asked):
		for path in asked:
			if path not in selected and git("ls-tree", "-z", "--name-only", head, "--", path):
				selected.add(path)
	if not selected:
		return head
	if head:
		changed = git("diff", "--name-only", "--no-renames", "-z", head, "--").split("\0")
		if not any(
			path in selected or any(parent.as_posix() in selected for parent in PurePosixPath(path).parents)
			for path in changed if path
		):
			return head
	# The index can hold work outside this request. --only leaves it there.
	command = ["commit"] if history is None else ["-c", "commit.gpgsign=false", "commit", "--no-verify"]
	git(*command, "--only", "-q", "-m", message, inputs=[path for path in asked if path in selected])
	return current()


def _prepared_paths(*, root: Path | None = None) -> list[str]:
	return sorted(set(_paths("diff", "--cached", "--name-only", "--no-renames", "-z", root=root)))


def describe_uncommitted(*, root: Path | None = None) -> str:
	# Do not make a caller parse status letters or the extra path Git
	# supplies for a rename. Keep the existing display for a dirty source.
	lines = []
	changes = iter(_paths("status", "--porcelain", "-z", root=root))
	for entry in changes:
		lines.append(entry)
		if "R" in entry[:2] or "C" in entry[:2]:
			next(changes)
	return "\n".join(lines)


def uncommitted_paths(*, tracked_only: bool = False, root: Path | None = None) -> list[str]:
	# The working copy can match the last commit even while the index holds
	# an edit. Include both comparisons, also in a repository with no commits.
	paths = set(_prepared_paths(root=root))
	paths.update(_paths("diff", "--name-only", "--no-renames", "-z", root=root))
	if not tracked_only:
		paths.update(_paths("ls-files", "--others", "--exclude-standard", "-z", root=root))
	return sorted(paths)


def untracked_in_the_way(*, old: str, new: str, root: Path | None = None) -> list[str]:
	# Each path `new` holds and `old` lacks, where the folder holds a file git
	# does not track. Git writes a tracked file over an ignored one without a
	# word, and refuses over an untracked one, so each is named before
	# anything moves. Git is asked what is untracked, since on a disk that
	# folds case a file renamed by case alone is on disk already.
	arriving = _paths(
		"diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", old, new, root=root
	)
	if not arriving:
		return []
	untracked = _paths("ls-files", "--others", "--directory", "-z", root=root)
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
	common = _git("rev-parse", "--path-format=absolute", "--git-common-dir", root=root)
	return Path(common.removesuffix("\n")).resolve() / name


@dataclass(frozen=True)
class PrivateHistory:
	folder: Path
	location: Path

	def _git(self, *args: str, stdin_text: str | None = None) -> str:
		return _git(
			"--literal-pathspecs", f"--git-dir={self.location}", f"--work-tree={self.folder}",
			*args, root=self.folder, stdin_text=stdin_text,
		)

	def _commit(self, name: str) -> str | None:
		result = _run(
			f"--git-dir={self.location}", "rev-parse", "--verify", "-q", "--end-of-options",
			f"{name}^{{commit}}", root=self.folder,
		)
		if result.returncode == 1:
			return None
		if result.returncode:
			raise RuntimeError(f"Could not read the private history: {result.stderr.strip()}")
		return result.stdout.strip()

	def tracked_paths(self) -> list[str]:
		return [path for path in self._git("ls-files", "-z").split("\0") if path]

	def commit_paths(self, paths: list[str], *, message: str) -> str | None:
		return _commit_paths(paths, message=message, root=self.folder, history=self.location)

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
		_git("init", "-q", "--bare", f"--initial-branch={name}", str(location), root=folder)
		history._git("config", "status.showUntrackedFiles", "no")
	return history


# ---------------------------------------------------------------------------
# `@Version Control - Merge`
# ---------------------------------------------------------------------------

def merge_blockers(commit: str, *, head: str, root: Path | None = None) -> list[str]:
	base = common_commit(left=head, right=commit, root=root)
	if base is None:
		raise RuntimeError("The two versions share no history.")
	incoming = set(changed_paths(old=base, new=commit, root=root))
	return sorted(set(_prepared_paths(root=root)) | (set(uncommitted_paths(root=root)) & incoming))


def merge_in_progress(*, root: Path | None = None) -> bool:
	return merging_commit(root=root) is not None


def merging_commit(*, root: Path | None = None) -> str | None:
	# In a linked worktree the state belongs to that folder alone.
	return commit_of("MERGE_HEAD", root=root)


def fast_forward(commit: str, *, expected: str, root: Path | None = None) -> None:
	if current_commit(root=root) != expected:
		raise RuntimeError("The open folder moved while the work was reviewed.")
	# Git reports success for an older target that is already part of
	# this history. That would leave the caller at the wrong version.
	if not is_ancestor(ancestor=expected, descendant=commit, root=root):
		raise RuntimeError("The requested version would leave out local history.")
	_git("merge", "--ff-only", "--no-overwrite-ignore", "-q", commit, root=root)


def preview_merge(*, head: str, commit: str, root: Path | None = None) -> tuple[str, list[str]]:
	# The tree the merge would give, and each path that conflicts in it. Exit
	# 1 is a conflicted preview. The tree's id comes first, and the names
	# follow it. Nothing on disk is touched.
	result = _run(
		"merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", head, commit,
		root=root,
	)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-tree failed: {result.stderr.strip()}")
	tree, *names = result.stdout.split("\0")
	return tree.strip(), sorted({name for name in names if name})


def begin_merge(
	commit: str, *, expected: str, name: str | None = None, message: str | None = None,
	root: Path | None = None,
) -> None:
	# Settle the id before anything opens. A name could have moved since the
	# preview, and a short id would not match the open merge below.
	incoming = commit_of(commit, id_only=True, root=root)
	if incoming is None:
		raise ValueError(f"Invalid commit id: {commit}")
	if current_commit(root=root) != expected:
		raise RuntimeError("The open folder moved after the preview.")
	# Git refuses to lose other unfinished work, but a merge writes over an
	# ignored file without a word and an abort then deletes it.
	merged, _ = preview_merge(head=expected, commit=incoming, root=root)
	in_the_way = untracked_in_the_way(old=expected, new=merged, root=root)
	if in_the_way:
		raise RuntimeError(f"The merge would overwrite untracked files: {', '.join(in_the_way)}")
	# The name contributes only to the message.
	if message is None and name is not None:
		here = current_version_control_branch(root=root)
		message = f"Merge branch '{name}'"
		if here is not None and here != "master":
			message += f" into {here}"
	said = [] if message is None else ["-m", message]
	result = _run("merge", "--no-commit", "--no-ff", *said, incoming, root=root)
	# Git also exits 1 after opening a merge with conflicts. A refusal to
	# start can leave another writer's merge open. Never abort that one.
	if result.returncode not in (0, 1) or merging_commit(root=root) != incoming:
		detail = (result.stderr or result.stdout).strip()
		raise RuntimeError(f"The merge refused to start: {detail}")


def conflicting_paths(*, root: Path | None = None) -> list[str]:
	return sorted(set(_paths("diff", "--name-only", "--diff-filter=U", "-z", root=root)))


def keep_local_files(paths: set[str], *, root: Path | None = None) -> None:
	# Only touch actual conflicts. A path missing from stage 2 was removed
	# locally. A failed read of a present file must never imply deletion.
	own: dict[str, bool] = {}
	for entry in _paths("ls-files", "--unmerged", "-z", root=root):
		info, _, path = entry.partition("\t")
		if path in paths:
			own[path] = own.get(path, False) or info.endswith(" 2")
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	for path, present in own.items():
		if present:
			_git("--literal-pathspecs", "restore", "--ours", "--worktree", "--", path, root=root)
		else:
			(folder / path).unlink(missing_ok=True)


def unresolved_paths(*, excluding: set[str], root: Path | None = None) -> list[str]:
	# Inspect even a file someone already marked resolved by hand.
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	paths = set(conflicting_paths(root=root)) | set(_prepared_paths(root=root))
	return [
		path for path in sorted(paths - excluding)
		if (item := folder / path).is_file() and not item.is_symlink() and _has_marker(item.read_bytes())
	]


def _resolved_on_disk(*, root: Path | None) -> set[str]:
	# If someone prepared a version with markers and then resolved them
	# on disk, conclude with that resolution. Other edits stay out.
	edited = set(_paths("diff", "--name-only", "--no-renames", "-z", root=root))
	candidates = edited.intersection(_prepared_paths(root=root)).difference(conflicting_paths(root=root))
	if not candidates:
		return set()
	resolved = set()
	for path in candidates.intersection(tracked_paths(root=root)):
		data = _binary("cat-file", "blob", f":{path}", root=root)
		if _has_marker(data):
			resolved.add(path)
	return resolved


def _binary(*args: str, root: Path | None, data: bytes | None = None) -> bytes:
	try:
		result = subprocess.run(
			["git", "-C", str(root or py_bootstrap.GROVE_FOLDER_ROOT), *args],
			capture_output=True, input=data,
		)
	except OSError as exc:
		raise RuntimeError(f"Could not run Git: {exc}") from None
	if result.returncode:
		raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
	return result.stdout


def _has_marker(data: bytes) -> bool:
	return any(line.startswith((b"<<<<<<< ", b">>>>>>> ")) for line in data.splitlines())


def finish_merge(*, include: set[str], root: Path | None = None) -> None:
	if not merge_in_progress(root=root):
		raise RuntimeError("No merge is open in this folder.")
	# Take the edits to the conflicting files and the requested outputs,
	# never other work in the folder.
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	tracked = set(tracked_paths(root=root)) if include else set()
	paths = set(conflicting_paths(root=root)) | _resolved_on_disk(root=root) | {
		path for path in include if path in tracked or (folder / path).exists()
	}
	if paths:
		_git(
			"--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
			root=root, stdin_text="\0".join(sorted(paths)),
		)
	# Omit the commented list of conflicts even when no editor opens.
	_git("commit", "--no-edit", "--cleanup=strip", "-q", root=root)


def abort_merge(*, root: Path | None = None) -> None:
	_git("merge", "--abort", root=root)


# ---------------------------------------------------------------------------
# `@Version Control Worktree`
# ---------------------------------------------------------------------------

def primary_worktree(*, root: Path | None = None) -> Path:
	first = next(iter(registered_worktrees(root=root)), None)
	if first is None:
		raise RuntimeError("Could not locate the primary folder.")
	return first


def is_linked_worktree(*, root: Path | None = None) -> bool:
	common = _git("rev-parse", "--path-format=absolute", "--git-common-dir", root=root)
	return worktree_state_folder(root=root) != Path(common.removesuffix("\n")).resolve()


def open_worktree(folder: Path, *, name: str, commit: str, root: Path | None = None) -> None:
	_git("worktree", "add", "-q", "-b", name, "--", str(folder), commit, root=root)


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
		_git("worktree", "remove", *options, "--", str(location), root=root)
	except RuntimeError:
		# A process can keep a file open past the removal. Once registration
		# ends it is safe for the caller to report the leftover folder.
		if location in registered_worktrees(root=root):
			raise


def delete_branch(name: str, *, expected: str, root: Path | None = None) -> None:
	if any(tree.version_control_branch == name for tree in registered_worktrees(root=root).values()):
		raise RuntimeError(f"`{name}` is still open in a folder.")
	_git("update-ref", "-d", f"refs/heads/{name}", expected, root=root)


def worktree_state_folder(*, root: Path | None = None) -> Path:
	location = _git("rev-parse", "--path-format=absolute", "--git-dir", root=root)
	return Path(location.removesuffix("\n")).resolve()


def worktree_root(*, root: Path | None = None) -> Path | None:
	result = _run("rev-parse", "--show-toplevel", root=root)
	if result.returncode == 0:
		return Path(result.stdout.removesuffix("\n")).resolve()
	# Git fails alike where there is no repository and where it cannot read the
	# one it found. Only the second leaves a `.git` at or above the folder.
	here = (root or py_bootstrap.GROVE_FOLDER_ROOT).resolve()
	if any((folder / ".git").exists() for folder in (here, *here.parents)):
		raise RuntimeError(f"Could not read the repository: {result.stderr.strip()}")
	return None


@dataclass(frozen=True)
class Worktree:
	version_control_branch: str | None
	bare: bool
	gone: bool


def registered_worktrees(*, root: Path | None = None) -> dict[Path, Worktree]:
	found: dict[Path, Worktree] = {}
	listed = _git("worktree", "list", "--porcelain", "-z", root=root)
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
