import json
import os
import string
import subprocess
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import py_bootstrap
import version_control_py_module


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


def run_main(main: Callable[[], int | None]) -> int:
	# Backstop for the exit-code contract: an exception the `@Py Script` or
	# the `@Py Service` did not anticipate still leaves as `{"error": ...}`
	# with exit 1. The traceback goes to stderr, which the contract leaves
	# free.
	try:
		code = main()
	except Exception as exc:
		traceback.print_exc()
		emit_error(str(exc) or type(exc).__name__)
		return 1
	return 0 if code is None else code


def grove_path(path: Path) -> str:
	return path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix()


# A file that holds a secret value is its owner's alone.
CLOSED_MODE = 0o600


def write_closed(path: Path, *, content: bytes) -> None:
	# The mode is set before a byte is written, so no value sits in a file
	# another user reads, whatever the umask and however open the file stood.
	descriptor = os.open(path, os.O_WRONLY | os.O_CREAT, CLOSED_MODE)
	with open(descriptor, "wb") as handle:
		os.fchmod(descriptor, CLOSED_MODE)
		os.ftruncate(descriptor, 0)
		handle.write(content)


def _git_dirs(root: Path | None) -> tuple[Path, Path]:
	# The git dir of a `@Work Grove` sits under that of the `@Grove` it sits in, which is
	# the common dir they share; in the `@Grove` the two are one.
	stdout = version_control_py_module.run_git("rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir", root=root)
	own, common = (Path(line.strip()).resolve() for line in stdout.splitlines()[:2])
	return own, common


def primary_grove_folder(*, root: Path | None = None) -> Path:
	return _git_dirs(root)[1].parent


def is_work_grove(*, root: Path | None = None) -> bool:
	own, common = _git_dirs(root)
	return own != common


ARTIFACTS_COLLECTOR = "Artifacts"

# The repository of the `@Grove` ignores an `@Artifact`, which `@Artifact History`
# tracks, and it is still part of the `@Cultivar - Ecosystem`. Only its
# collectors are listed: every ignored file would pull in node_modules,
# .venv, and caches.
_ARTIFACTS_PATHSPEC = f":(glob){py_bootstrap.CULTIVAR_INSTANCES}/**/{ARTIFACTS_COLLECTOR}/**"


def is_artifact_path(rel: str) -> bool:
	prefix = py_bootstrap.CULTIVAR_INSTANCES + "/"
	return rel.startswith(prefix) and ARTIFACTS_COLLECTOR in rel[len(prefix):].split("/")


def git_listed_paths(name: str | None = None) -> list[str]:
	listed = ["ls-files", "--cached", "--others", "--exclude-standard", "-z"]
	artifacts = ["ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--"]
	if name is None:
		artifacts.append(_ARTIFACTS_PATHSPEC)
	else:
		listed += ["--", f"*/{name}", name]
		artifacts.append(f"{_ARTIFACTS_PATHSPEC}/{name}")
	stdout = version_control_py_module.run_git(*listed) + version_control_py_module.run_git(*artifacts)
	# Once each: while a merge holds a conflict, git names the unmerged
	# file once for every side of it.
	return list(dict.fromkeys(p for p in stdout.split("\0") if p))


def git_listed_files() -> list[Path]:
	return [py_bootstrap.GROVE_FOLDER_ROOT / p for p in git_listed_paths()]


def git_listed_set() -> set[Path]:
	return {p.resolve() for p in git_listed_files()}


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
