import json
import os
import shutil
import signal
import string
import subprocess
import sys
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import py_bootstrap
import version_control_py_module
import version_control_worktree_py_module


def configure_utf8_stdout() -> None:
	try:
		sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
	except (AttributeError, OSError):
		pass


def configure_line_buffered_stderr() -> None:
	try:
		sys.stderr.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
	except (AttributeError, OSError):
		pass


def emit_json(payload: Any) -> None:
	if payload is None:
		payload = {}
	print(json.dumps(payload, indent=2, ensure_ascii=False))


def emit_error(message: str) -> None:
	emit_json({"error": message})


def refused(base: dict, *, reason: str, status: str = "refused", **extra: object) -> dict:
	return {**base, "ok": False, "status": status, "reason": reason, **extra}


def emit_result(result: dict) -> int:
	if result["ok"]:
		emit_json(result)
		return 0
	emit_json({"error": result["reason"], **result})
	return 1


def said(exc: BaseException) -> str:
	return str(exc).strip() or type(exc).__name__


def _answer_stops(answer: Callable | signal.Handlers) -> None:
	for stop in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
		signal.signal(stop, answer)


def _interrupt(_signum: int, _frame: object) -> None:
	# The first stop counts. Another one must not break into the undo.
	_answer_stops(signal.SIG_IGN)
	raise KeyboardInterrupt


def run_main(main: Callable[[], int | None]) -> int:
	if os.name == "posix":
		# A stop lets a call put back what it had set aside. Only after a
		# `KeyboardInterrupt` does Python give the program it waits for a
		# moment to end. After any other exception it kills the program, and
		# a killed program leaves its locks behind.
		_answer_stops(_interrupt)
	# Backstop for the exit-code contract: an exception the `@Py Script` or
	# the `@Py Service` did not anticipate still leaves as `{"error": ...}`
	# with exit 1. The traceback goes to stderr, which the contract leaves
	# free.
	try:
		code = main()
	except Exception as exc:
		traceback.print_exc()
		emit_error(said(exc))
		return 1
	return 0 if code is None else code


def grove_path(path: Path) -> str:
	return path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix()


def write_whole(path: Path, *, text: str) -> bool:
	data = text.encode("utf-8")
	if path.is_file() and not path.is_symlink() and path.read_bytes() == data:
		return False
	path.parent.mkdir(parents=True, exist_ok=True)
	# Moved into place once it is finished, so no reader finds half of it. A
	# folder for each write keeps two writers from sharing one draft.
	with TemporaryDirectory(dir=path.parent) as folder:
		new = Path(folder) / path.name
		new.write_bytes(data)
		new.replace(path)
	return True


# A file that holds a secret value is its owner's alone.
_CLOSED_MODE = 0o600


def write_closed(path: Path, *, content: bytes) -> None:
	# The mode is set before a byte is written, so no value sits in a file
	# another user reads, whatever the umask and however open the file stood.
	descriptor = os.open(path, os.O_WRONLY | os.O_CREAT, _CLOSED_MODE)
	with open(descriptor, "wb") as handle:
		os.fchmod(descriptor, _CLOSED_MODE)
		os.ftruncate(descriptor, 0)
		handle.write(content)


def copy_missing(source: Path, *, target: Path) -> bool:
	# A concurrent edit takes precedence even if it appeared while the copy ran.
	if target.exists():
		return False
	target.parent.mkdir(parents=True, exist_ok=True)
	with TemporaryDirectory(dir=target.parent) as folder:
		partial = Path(folder) / target.name
		shutil.copy2(source, partial)
		try:
			os.link(partial, target)
		except FileExistsError:
			return False
		except OSError:
			# A filesystem without hard links. Only the moment between the
			# check and the rename is left for an edit to appear in.
			if target.exists():
				return False
			partial.replace(target)
	return True


def primary_grove_folder(*, root: Path | None = None) -> Path:
	return version_control_worktree_py_module.primary_worktree(root=root)


def is_work_grove(*, root: Path | None = None) -> bool:
	return version_control_worktree_py_module.is_linked_worktree(root=root)


ARTIFACTS_COLLECTOR = "Artifacts"


def is_artifact_path(rel: str) -> bool:
	if rel.split("/", 1)[0] == ARTIFACTS_COLLECTOR:
		return True
	prefix = py_bootstrap.CULTIVAR_INSTANCES + "/"
	return rel.startswith(prefix) and ARTIFACTS_COLLECTOR in rel[len(prefix):].split("/")


class CommittedFiles:
	"""Read names and text from the last commit at the start of one call."""

	def __init__(self, *, root: Path | None = None) -> None:
		self.root = root or py_bootstrap.GROVE_FOLDER_ROOT
		self._files: dict[str, bytes] | None = None
		if py_bootstrap.CALL_COMMIT is not None and self.root.resolve() == py_bootstrap.GROVE_FOLDER_ROOT:
			self.commit = py_bootstrap.CALL_COMMIT
		else:
			self.commit = version_control_py_module.current_commit(root=self.root)

	@cached_property
	def paths(self) -> tuple[str, ...]:
		if self._files is not None:
			return tuple(sorted(self._files))
		return tuple(version_control_py_module.tracked_paths(commit=self.commit, root=self.root))

	def named(self, filename: str) -> Path:
		matches = [path for path in self.paths if path == filename or path.endswith(f"/{filename}")]
		if len(matches) != 1:
			raise RuntimeError(f"Expected one {filename} at {self.commit}, found {matches}")
		return self.root / matches[0]

	def read_all(self) -> dict[str, bytes]:
		if self._files is None:
			self._files = version_control_py_module.files_at(commit=self.commit, root=self.root)
		return self._files.copy()

	def read_text(self, path: Path) -> str:
		rel = path.relative_to(self.root).as_posix()
		if self._files is None:
			text = version_control_py_module.text_at(rel, commit=self.commit, root=self.root)
		else:
			data = self._files.get(rel)
			text = data.decode("utf-8") if data is not None else None
		if text is None:
			raise FileNotFoundError(f"Missing {rel} at {self.commit}")
		return text


_current_files: ContextVar[CommittedFiles | None] = ContextVar("current_files", default=None)


@contextmanager
def one_commit() -> Iterator[CommittedFiles]:
	source = _current_files.get()
	if source is not None and source.root == py_bootstrap.GROVE_FOLDER_ROOT:
		yield source
		return
	source = CommittedFiles()
	token = _current_files.set(source)
	try:
		yield source
	finally:
		_current_files.reset(token)


def listed_paths(name: str | None = None) -> list[str]:
	# `@Artifact History` keeps these files separately, but the ecosystem
	# still includes them.
	listed = version_control_py_module.listed_paths(name=name)
	artifacts = version_control_py_module.ignored_paths(
		under=py_bootstrap.CULTIVAR_INSTANCES, folder=ARTIFACTS_COLLECTOR, name=name
	)
	return list(dict.fromkeys(listed + artifacts))


def listed_files() -> list[Path]:
	return [py_bootstrap.GROVE_FOLDER_ROOT / p for p in listed_paths()]


def listed_set() -> set[Path]:
	return {p.resolve() for p in listed_files()}


def identifier_from_concept(concept: str) -> str:
	return concept.lower().replace(" ", "_")


def url_name_from_concept(concept: str) -> str:
	return identifier_from_concept(concept).replace("_", "-")


# One label of a hostname, the part between two dots, as RFC 1123 bounds it.
_HOSTNAME_LABEL_LIMIT = 63
_HOSTNAME_LABEL_CHARACTERS = frozenset(string.ascii_letters + string.digits + "-")


def is_hostname_label(label: str) -> bool:
	return (
		0 < len(label) <= _HOSTNAME_LABEL_LIMIT
		and _HOSTNAME_LABEL_CHARACTERS.issuperset(label)
		and not label.startswith("-")
		and not label.endswith("-")
	)


# A `@Command - Run` that has not ended by then is given up on.
_COMMAND_RUN_SECONDS = 60


def run_command_line(argv: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
	try:
		return subprocess.run(
			list(argv),
			input=stdin,
			stdin=subprocess.DEVNULL if stdin is None else None,
			capture_output=True,
			text=True,
			timeout=_COMMAND_RUN_SECONDS,
		)
	except (OSError, subprocess.TimeoutExpired) as exc:
		# A `@Command - Run` whose `@Command` is not found, or that never ends, has
		# failed like any other.
		return subprocess.CompletedProcess(list(argv), returncode=127, stdout="", stderr=str(exc))


def last_line(result: subprocess.CompletedProcess[str]) -> str:
	lines = (result.stderr or result.stdout).strip().splitlines()
	return lines[-1] if lines else f"exit {result.returncode}"
