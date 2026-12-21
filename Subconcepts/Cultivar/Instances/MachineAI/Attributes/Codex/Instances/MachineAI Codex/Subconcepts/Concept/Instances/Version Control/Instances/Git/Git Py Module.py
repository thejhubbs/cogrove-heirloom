import base64
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import py_bootstrap

if TYPE_CHECKING:
	from version_control_remote_py_module import Access


_SIGN_IN = re.compile(r"://[^/\s]+@")


# ---------------------------------------------------------------------------
# Running git
# ---------------------------------------------------------------------------

def run(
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


def read(*args: str, root: Path | None = None, stdin_text: str | None = None) -> str:
	result = run(*args, root=root, stdin_text=stdin_text)
	if result.returncode:
		detail = (result.stderr or result.stdout).strip()
		raise RuntimeError(f"git {args[0]} failed: {detail}")
	return result.stdout


def read_paths(*args: str, root: Path | None = None) -> list[str]:
	return [p for p in read(*args, root=root).split("\0") if p]


def read_bytes(*args: str, root: Path | None = None, data: bytes | None = None) -> bytes:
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
			mode, kind, oid = info.split()
			if kind != "blob" or mode == "120000":
				raise RuntimeError(f"Expected a regular file at {path}")
			entries.append((oid, path))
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
# Exchanging work with a remote
# ---------------------------------------------------------------------------

def exchange(
	*args: str, access: Access | None = None, seconds: int = 60, root: Path | None = None
) -> str:
	env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
	if access is not None:
		# The sign-in belongs to this one repository, for this call alone.
		# No prompt, saved credentials or secret on the command line.
		env.update({
			"GIT_CONFIG_COUNT": "2",
			"GIT_CONFIG_KEY_0": f"http.{access.address}.extraheader",
			"GIT_CONFIG_VALUE_0": f"Authorization: Basic {_basic(access)}",
			"GIT_CONFIG_KEY_1": "credential.helper",
			"GIT_CONFIG_VALUE_1": "",
		})
	try:
		result = subprocess.run(
			["git", "-C", str(root or py_bootstrap.GROVE_FOLDER_ROOT), *args],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			stdin=subprocess.DEVNULL,
			timeout=seconds,
			env=env,
		)
	except subprocess.TimeoutExpired:
		raise RuntimeError(f"it gave no answer in {seconds} seconds") from None
	except OSError as exc:
		raise RuntimeError(f"Could not run Git: {exc}") from None
	if result.returncode:
		said = _remote_refusal(without_sign_in(result.stderr or result.stdout, access=access))
		raise RuntimeError(said or f"git {args[0]} exited {result.returncode}")
	return result.stdout


def _remote_refusal(output: str) -> str:
	# Git says why on the line it marks, and follows it with advice.
	lines = [line.strip() for line in output.splitlines() if line.strip()]
	marked = [line for line in lines if line.startswith(("fatal:", "error:", "!", "remote:"))]
	said = " ".join(marked or lines[:1])
	return " ".join(said.split())[:500]


def _basic(access: Access) -> str:
	return base64.b64encode(f"{access.username}:{access.password}".encode()).decode("ascii")


def without_sign_in(text: str, *, access: Access | None = None) -> str:
	if access is not None:
		for secret in (_basic(access), access.password):
			if secret:
				text = text.replace(secret, "<token>")
	# An address can carry a sign-in, which is kept out of every report.
	return _SIGN_IN.sub("://", text)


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
