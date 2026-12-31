import os
import re
import signal
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path, PurePosixPath

import py_bootstrap


# ---------------------------------------------------------------------------
# Running git
# ---------------------------------------------------------------------------

def run(
	*args: str, stdin_text: str | None = None, env: dict[str, str] | None = None,
	seconds: int | None = None, root: Path | None = None,
) -> subprocess.CompletedProcess[str]:
	data = stdin_text.encode("utf-8", errors="surrogateescape") if stdin_text is not None else None
	result = _start(*args, data=data, env=env, seconds=seconds, root=root)
	return subprocess.CompletedProcess(
		result.args, result.returncode,
		result.stdout.decode("utf-8", errors="surrogateescape"),
		result.stderr.decode("utf-8", errors="replace"),
	)


def read(*args: str, root: Path | None = None, stdin_text: str | None = None) -> str:
	result = run(*args, root=root, stdin_text=stdin_text)
	if result.returncode:
		detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
		raise RuntimeError(f"git {_command(args)} failed: {detail}")
	return result.stdout


def read_paths(*args: str, root: Path | None = None) -> list[str]:
	return [p for p in read(*args, root=root).split("\0") if p]


def read_bytes(*args: str, root: Path | None = None, data: bytes | None = None) -> bytes:
	result = _start(*args, data=data, root=root)
	if result.returncode:
		raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
	return result.stdout


def _start(
	*args: str, data: bytes | None = None, env: dict[str, str] | None = None,
	seconds: int | None = None, root: Path | None = None,
) -> subprocess.CompletedProcess[bytes]:
	# A stop reaches `git` as well, and one that ends halfway leaves half of the
	# files moved. Two calls move none and can wait for somebody, so they end at
	# once: an exchange with a remote, which alone has a time limit, and a commit
	# with its hooks and its signature.
	stops = nullcontext() if seconds is not None or _command(args) == "commit" else _held_stops()
	# Binary pipes keep line endings intact in filenames, file contents and
	# NUL-separated path lists. A long list can travel over stdin in one call.
	try:
		with stops:
			return subprocess.run(
				["git", "-C", str(root or py_bootstrap.GROVE_FOLDER_ROOT), *args],
				capture_output=True, input=data, env={**os.environ, **(env or {})}, timeout=seconds,
			)
	except subprocess.TimeoutExpired:
		raise RuntimeError(f"git {_command(args)} gave no answer in {seconds} seconds") from None
	except OSError as exc:
		raise RuntimeError(f"Could not run Git: {exc}") from None


def _command(args: tuple[str, ...]) -> str | None:
	# Options for `git` itself can stand before its command.
	return next((arg for arg in args if not arg.startswith("-")), None)


@contextmanager
def _held_stops() -> Iterator[None]:
	if os.name != "posix":
		yield
		return
	# A program started meanwhile holds them back too. The stop arrives here afterwards.
	before = signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGINT, signal.SIGTERM, signal.SIGHUP))
	try:
		yield
	finally:
		signal.pthread_sigmask(signal.SIG_SETMASK, before)


def files_at(*, commit: str, history: Path | None = None, root: Path | None = None) -> dict[str, bytes]:
	if not re.fullmatch(r"[0-9a-fA-F]{7,64}", commit):
		raise ValueError(f"Expected a commit id: {commit!r}")
	options = [f"--git-dir={history}"] if history is not None else []
	# Read the names and objects from one tree. A staged or later change
	# to a path cannot alter the answer, even between the two calls.
	entries = []
	for row in read(*options, "ls-tree", "-rz", commit, root=root).split("\0"):
		if row:
			info, path = row.split("\t", 1)
			entries.append((info.split()[2], path))
	if not entries:
		return {}
	objects = read_bytes(
		*options, "cat-file", "--batch", root=root,
		data="".join(f"{oid}\n" for oid, _ in entries).encode("ascii"),
	)
	contents = {}
	offset = 0
	for oid, path in entries:
		start = objects.index(b"\n", offset) + 1
		header = objects[offset:start - 1].decode("ascii")
		if not header.startswith(f"{oid} blob "):
			raise RuntimeError(f"Could not read {path} in {commit}")
		end = start + int(header.split()[-1])
		contents[path] = objects[start:end]
		offset = end + 1
	return contents


def setting(key: str, *, root: Path | None = None, local: bool = False) -> str | None:
	scope = ["--local"] if local else []
	result = run("config", *scope, "--get", key, root=root)
	if result.returncode == 1:
		return None
	if result.returncode:
		raise RuntimeError(f"Could not read {key}: {result.stderr.strip()}")
	return result.stdout.strip() or None


def ref(kind: str, *, name: str, root: Path | None = None) -> str:
	full = f"refs/{kind}/{name}"
	if run("check-ref-format", full, root=root).returncode:
		raise ValueError(f"Invalid name: {name}")
	return full


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------

def prepared_paths(*, root: Path | None = None) -> list[str]:
	return sorted(set(read_paths("diff", "--cached", "--name-only", "--no-renames", "-z", root=root)))


def commit_paths(
	paths: list[str], *, message: str, history: Path | None = None, root: Path | None = None
) -> str | None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	options = ["--literal-pathspecs"]
	if history is not None:
		options.extend([f"--git-dir={history}", f"--work-tree={folder}"])

	def git(*args: str, inputs: list[str] | None = None) -> str:
		# One commit even for a list longer than the command line can hold.
		# A name containing a line break or a wildcard is still one literal name.
		if inputs is None:
			return read(*options, *args, root=folder)
		return read(
			*options, *args, "--pathspec-from-file=-", "--pathspec-file-nul",
			root=folder, stdin_text="\0".join(inputs),
		)

	def current() -> str | None:
		result = run(*options, "rev-parse", "-q", "--verify", "HEAD", root=folder)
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
	present = [path for path in asked if (folder / path).exists()]
	# What was staged before stays. A moved file would be listed at both of its
	# paths if the index lost the move.
	earlier = set(git("diff", "--cached", "--name-only", "--no-renames", "-z").split("\0"))
	try:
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
		unattended = [] if history is None else ["--no-gpg-sign", "--no-verify"]
		git("commit", *unattended, "--only", "-q", "-m", message, inputs=[path for path in asked if path in selected])
	except BaseException:
		# What this call staged would hold up the next merge.
		with suppress(OSError, RuntimeError):
			# With no path named, `git` would take everything out of the index.
			if own := [path for path in present if path not in earlier]:
				git("reset", "-q", inputs=own)
		raise
	return current()
