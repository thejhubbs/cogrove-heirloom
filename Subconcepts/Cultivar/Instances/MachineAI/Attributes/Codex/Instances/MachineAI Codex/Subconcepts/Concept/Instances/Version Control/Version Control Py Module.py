import os
import re
from collections.abc import Mapping
from pathlib import Path

import git_py_module
import py_bootstrap


SYSTEM_NAME = "git"


# ---------------------------------------------------------------------------
# `@Version Control - History` and `@Version Control - Lineage`
# ---------------------------------------------------------------------------

def current_commit(*, root: Path | None = None) -> str:
	return git_py_module.read("rev-parse", "--verify", "HEAD", root=root).strip()


def commit_of(name: str, *, id_only: bool = False, root: Path | None = None) -> str | None:
	if id_only:
		# An approval can name an abbreviated id. A branch or tag with
		# that spelling must never redirect the approval to another commit.
		if not valid_commit_id(name):
			return None
		matches = git_py_module.read("rev-parse", f"--disambiguate={name.lower()}", root=root).splitlines()
		if len(matches) != 1:
			return None
		name = matches[0]
		if git_py_module.read("cat-file", "-t", name, root=root).strip() != "commit":
			return None
		return name
	result = git_py_module.run("rev-parse", "-q", "--verify", "--end-of-options", f"{name}^{{commit}}", root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read the commit: {result.stderr.strip()}")
	return result.stdout.strip()


def valid_commit_id(name: str) -> bool:
	return re.fullmatch(r"[0-9a-fA-F]{7,64}", name) is not None


def common_commit(*, left: str, right: str, root: Path | None = None) -> str | None:
	result = git_py_module.run("merge-base", left, right, root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not compare the histories: {result.stderr.strip()}")
	return result.stdout.strip()


def is_ancestor(*, ancestor: str, descendant: str, root: Path | None = None) -> bool:
	result = git_py_module.run("merge-base", "--is-ancestor", ancestor, descendant, root=root)
	if result.returncode not in (0, 1):
		raise RuntimeError(f"git merge-base failed: {result.stderr.strip()}")
	return result.returncode == 0


def commits(
	*, since: str | None, until: str, integrations_only: bool = False, root: Path | None = None
) -> list[tuple[str, str]]:
	options = ["--first-parent", "--merges"] if integrations_only else []
	span = until if since is None else f"{since}..{until}"
	return _titles(*options, span, root=root)


def first_commits(commit: str, *, root: Path | None = None) -> list[tuple[str, str]]:
	return _titles("--max-parents=0", commit, root=root)


def _titles(*args: str, root: Path | None) -> list[tuple[str, str]]:
	listed = git_py_module.read("log", "-z", "--format=%H%x00%s", *args, "--", root=root)
	parts = listed.removesuffix("\0").split("\0") if listed else []
	return list(zip(parts[::2], parts[1::2], strict=True))


def commit_count(*, since: str, until: str, root: Path | None = None) -> int:
	return int(git_py_module.read("rev-list", "--count", f"{since}..{until}", "--", root=root))


def changed_paths(*, old: str, new: str, removed_only: bool = False, root: Path | None = None) -> list[str]:
	options = ["--diff-filter=D"] if removed_only else []
	return git_py_module.read_paths("diff", "--name-only", "--no-renames", "-z", *options, old, new, "--", root=root)


def same_files(*, left: str, right: str, root: Path | None = None) -> bool:
	trees = git_py_module.read("rev-parse", f"{left}^{{tree}}", f"{right}^{{tree}}", root=root).splitlines()
	return trees[0] == trees[1]


def join_history(commit: str, *, expected: str, message: str, root: Path | None = None) -> str:
	# The files, including any work on disk, stay as they were.
	joined = git_py_module.read(
		"commit-tree", f"{expected}^{{tree}}", "-p", expected, "-p", commit, "-m", message, root=root
	).strip()
	git_py_module.read("update-ref", "-m", message.splitlines()[0], "HEAD", joined, expected, root=root)
	return joined


def holds_path(path: str, *, commit: str, root: Path | None = None) -> bool:
	return bool(git_py_module.read_paths("--literal-pathspecs", "ls-tree", "--name-only", "-z", commit, "--", path, root=root))


def files_at(*, commit: str, root: Path | None = None) -> dict[str, bytes]:
	return git_py_module.files_at(commit=commit, root=root)


def folder_at(path: str, *, commit: str, root: Path | None = None) -> dict[str, str | None]:
	# Keep the distinction between a regular file and a symbolic link. Only
	# a link needs its bytes to describe the contents of the folder.
	if not valid_commit_id(commit):
		raise ValueError(f"Expected a commit id: {commit!r}")
	if not path or any(part in ("", ".", "..") for part in path.split("/")):
		raise ValueError(f"Expected a path below the root: {path!r}")
	prefix = path + "/"
	entries = git_py_module.read_paths("--literal-pathspecs", "ls-tree", "-rz", commit, "--", prefix, root=root)
	files: dict[str, str | None] = {}
	for entry in entries:
		info, filename = entry.split("\t", 1)
		mode, kind, oid = info.split()
		if not filename.startswith(prefix) or kind != "blob" or mode not in ("100644", "100755", "120000"):
			raise RuntimeError(f"Unsupported entry in {path}: {filename}")
		target = None
		if mode == "120000":
			target = os.fsdecode(git_py_module.read_bytes("cat-file", "blob", oid, root=root))
		files[filename.removeprefix(prefix)] = target
	return files


def file_bytes_at(path: str, *, commit: str, root: Path | None = None) -> bytes:
	if not valid_commit_id(commit):
		raise ValueError(f"Expected a commit id: {commit!r}")
	return git_py_module.read_bytes("cat-file", "blob", f"{commit}:{path}", root=root)


def text_at(path: str, *, commit: str, root: Path | None = None) -> str | None:
	if not holds_path(path, commit=commit, root=root):
		return None
	return git_py_module.read_bytes("cat-file", "blob", f"{commit}:{path}", root=root).decode("utf-8")


def paths_containing(
	text: str, *, commit: str, pattern: str, root: Path | None = None
) -> list[str]:
	if not valid_commit_id(commit):
		raise ValueError(f"Expected a commit id: {commit!r}")
	result = git_py_module.run(
		"grep", "--no-color", "--no-textconv", "-F", "-l", "-z", "-e", text, commit, "--", pattern, root=root
	)
	if result.returncode == 1:
		return []
	if result.returncode:
		raise RuntimeError(f"Could not search {commit}: {result.stderr.strip()}")
	return [entry.removeprefix(f"{commit}:") for entry in result.stdout.split("\0") if entry]


def folders_at(path: str, *, commit: str, root: Path | None = None) -> list[str] | None:
	if not holds_path(path, commit=commit, root=root):
		return None
	return git_py_module.read_paths("ls-tree", "-d", "--name-only", "-z", f"{commit}:{path}", root=root)


def folders_under(path: str, *, commit: str, root: Path | None = None) -> list[str]:
	return git_py_module.read_paths(
		"--literal-pathspecs", "ls-tree", "-r", "-d", "--name-only", "-z", commit, "--", path, root=root
	)


# ---------------------------------------------------------------------------
# `@Version Control - Tag`
# ---------------------------------------------------------------------------

def tags(*, prefix: str = "", root: Path | None = None) -> dict[str, str]:
	listed = git_py_module.read("for-each-ref", "--format=%(objectname) %(refname:strip=2)", "refs/tags", root=root)
	found = {}
	for line in listed.splitlines():
		held, _, name = line.partition(" ")
		if name.startswith(prefix):
			found[name] = held
	return found


def make_tag(name: str, *, commit: str, root: Path | None = None) -> None:
	# Keep a plain tag even where a machine signs tags by default.
	git_py_module.read("tag", "--no-sign", "--", name, commit, root=root)


# ---------------------------------------------------------------------------
# `@Version Control - Ignored`
# ---------------------------------------------------------------------------

_IGNORE = "`@Version Control - Provides a Heading Hook - Keeps Files Out of Version Control`"
_IgnoreGroup = tuple[str, tuple[str, ...], tuple[str, ...]]


def _fenced_lines(lines: tuple[str, ...], *, path: str) -> tuple[str, ...]:
	collected: list[str] = []
	in_fence = False
	for line in lines:
		if line.lstrip().startswith("```"):
			in_fence = not in_fence
			continue
		if in_fence and line.strip():
			collected.append(line)
	if in_fence or not collected:
		raise ValueError(f"{path} needs a closed fence holding its ignore lines")
	return tuple(collected)


def _ignore_group(answer: dict, _) -> _IgnoreGroup:
	import dependency_py_module
	import py_lib_py_module

	path = answer["path"]
	section = dependency_py_module.section(answer, hook=_IGNORE)
	if py_lib_py_module.is_artifact_path(path):
		raise ValueError(f"{path} is private. Declare ignore lines on a shared file.")
	children = section.mdai_headings
	if len(children) > 1 or any(
		child.level != 3 or child.mdai_heading.casefold() != "keep searchable" or child.mdai_headings
		for child in children
	):
		raise ValueError(f"{path} allows only Keep Searchable under {section.mdai_heading}")
	lines = _fenced_lines(section.mdai_heading_body_text_lines, path=path)
	searchable = _fenced_lines(children[0].mdai_heading_body_text_lines, path=path) if children else ()
	missing = [f"{path} holds {line!r}" for line in searchable if line not in lines]
	if missing:
		raise ValueError(
			", ".join(missing) + " under Keep Searchable alone. "
			"Write each such line in the first fence under Keeps Files Out of Version Control as well, or cut it."
		)
	return answer["concept"], lines, searchable


def _render_ignore_files(answers: list[_IgnoreGroup]) -> dict[str, str]:
	def source(heading: str) -> str:
		return f"# pycli install_dependencies_py_script writes this file whole from {heading} on shared files."

	groups: dict[str, tuple[list[str], list[str]]] = {}
	for concept, lines, exceptions in answers:
		patterns, keep = groups.setdefault(concept, ([], []))
		patterns.extend(lines)
		keep.extend(exceptions)
	ignored = [source("Keeps Files Out of Version Control"), "# An ignore line of your own goes in .git/info/exclude."]
	searchable = [
		source("Keep Searchable"),
		"# ripgrep and the search of the IDE leave out what .gitignore lists, and each line here brings a path back into both.",
	]
	for label, (patterns, keep) in groups.items():
		ignored.extend(["", f"# {label}", *patterns])
		if keep:
			searchable.extend(["", f"# {label}", *("!" + line for line in keep)])
	return {".gitignore": "\n".join(ignored) + "\n", ".ignore": "\n".join(searchable) + "\n"}


def ignore_files(root: Path) -> dict[str, str]:
	# `@Heading Hook` uses this module to read the history before it can collect answers.
	import dependency_py_module
	import heading_hook_py_module

	return dependency_py_module.read_declarations(
		root,
		before=[heading_hook_py_module.Hook(reference=_IGNORE, respond=_ignore_group, on_error="fail")],
		combine=_render_ignore_files,
	)


def stale_ignore_files(root: Path, *, expected: dict[str, str]) -> list[str]:
	stale = []
	for name in (".gitignore", ".ignore"):
		path = root / name
		if path.is_symlink() or (path.exists() and not path.is_file()):
			raise ValueError(f"{name} must be a regular file")
		if not path.is_file() or path.read_bytes().splitlines() != expected[name].encode("utf-8").splitlines():
			stale.append(name)
	return stale


def write_ignore_files(root: Path, *, expected: dict[str, str]) -> list[str]:
	stale = stale_ignore_files(root, expected=expected)
	for name in stale:
		(root / name).write_text(expected[name], encoding="utf-8", newline="\n")
	if stale and (remaining := stale_ignore_files(root, expected=expected)):
		raise ValueError(f"After writing, {', '.join(remaining)} still differ from the ignore declarations")
	return stale


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	stale = stale_ignore_files(root, expected=ignore_files(root))
	if stale:
		return "fail", (
			f"{', '.join(stale)} out of date. Run pycli install_dependencies_py_script "
			"in the author's `@Grove` and commit the updated files."
		)
	return "ok", ".gitignore and .ignore match the declarations"


# ---------------------------------------------------------------------------
# Paths and `@Version Control - Commit`
# ---------------------------------------------------------------------------

def listed_paths(
	*, name: str | None = None, under: str | None = None, root: Path | None = None
) -> list[str]:
	# The index can list the same path for both sides of a conflict.
	prefix = f"{under}/" if under else ""
	paths = [f"{prefix}*/{name}", f"{prefix}{name}"] if name else [prefix] if prefix else []
	listed = git_py_module.read_paths("ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", *paths, root=root)
	return list(dict.fromkeys(listed))


def ignored_paths(
	*, under: str, folder: str, include_root: bool = False, name: str | None = None, root: Path | None = None
) -> list[str]:
	# Narrow the walk to the requested folders rather than traversing every
	# ignored dependency, build output and cache on disk.
	patterns = [f":(glob){under}/**/{folder}/**"]
	if include_root:
		patterns.append(f":(glob){folder}/**")
	if name is not None:
		patterns = [f"{pattern}/{name}" for pattern in patterns]
	return git_py_module.read_paths("ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *patterns, root=root)


def tracked_paths(*, commit: str | None = None, root: Path | None = None) -> list[str]:
	if commit is not None:
		if not valid_commit_id(commit):
			raise ValueError(f"Expected a commit id: {commit!r}")
		return sorted(git_py_module.read_paths("ls-tree", "-rz", "--name-only", commit, root=root))
	return sorted(set(git_py_module.read_paths("ls-files", "--cached", "-z", root=root)))


def move_path(path: str, *, destination: str, root: Path | None = None) -> None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	target = folder / destination
	if target.exists():
		raise ValueError(f"destination already exists: {destination}")
	git_py_module.read("mv", "--", path, destination, root=root)


def commit_paths(paths: list[str], *, message: str, root: Path | None = None) -> str:
	# Even a commit that would have nothing to do must refuse here. An
	# addition to the index of an open merge could be lost on abort.
	if merge_in_progress(root=root):
		raise RuntimeError("A merge is open in this folder. Conclude or abort the merge first.")
	commit = git_py_module.commit_paths(paths, message=message, root=root)
	if commit is None:
		raise RuntimeError("There is no commit and no change to commit.")
	return commit


def unstage_paths(paths: list[str], *, root: Path | None = None) -> None:
	# The working files stay as they are. Only the index returns to the
	# current commit, so a failed commit leaves nothing prepared behind it.
	# With no path named, git would return every entry.
	if paths:
		git_py_module.read("--literal-pathspecs", "reset", "-q", "HEAD", "--", *paths, root=root)


def describe_uncommitted(*, root: Path | None = None) -> str:
	# Do not make a caller parse status letters or the extra path Git
	# supplies for a rename. Keep the existing display for a dirty source.
	lines = []
	changes = iter(git_py_module.read_paths("status", "--porcelain", "-z", root=root))
	for entry in changes:
		lines.append(entry)
		if "R" in entry[:2] or "C" in entry[:2]:
			next(changes)
	return "\n".join(lines)


def uncommitted_paths(*, tracked_only: bool = False, root: Path | None = None) -> list[str]:
	# The working copy can match the last commit even while the index holds
	# an edit. Include both comparisons, also in a repository with no commits.
	paths = set(git_py_module.prepared_paths(root=root))
	paths.update(git_py_module.read_paths("diff", "--name-only", "--no-renames", "-z", root=root))
	if not tracked_only:
		paths.update(git_py_module.read_paths("ls-files", "--others", "--exclude-standard", "-z", root=root))
	return sorted(paths)


def merge_in_progress(*, root: Path | None = None) -> bool:
	return merging_commit(root=root) is not None


def merging_commit(*, root: Path | None = None) -> str | None:
	# In a linked worktree the state belongs to that folder alone.
	return commit_of("MERGE_HEAD", root=root)
