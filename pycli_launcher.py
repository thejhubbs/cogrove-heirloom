# Grove Python launcher 1
"""Locate one `@Grove` and start its committed Python entry.

Installed once per `@Machine`. Everything after the first read, including
which Python and which commands to use, belongs to the selected commit.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path


_ENTRY = b"# Grove Python entry 1"
USAGE = "usage: pycli [-C <path>] <py_cli_command> [args...]"


def split_args(argv: list[str]) -> tuple[Path | None, list[str]]:
	# Only a leading `-C` belongs to the launcher; everything after it
	# names a `@Py Script` or a `@Py Service` and gives its arguments, and
	# is forwarded untouched.
	if len(argv) >= 2 and argv[0] == "-C":
		return Path(argv[1]), argv[2:]
	if argv and argv[0].startswith("-C") and len(argv[0]) > 2:
		return Path(argv[0][2:]), argv[1:]
	return None, argv


def _worktree(start: Path, *, revision: str) -> tuple[Path, str]:
	# A linked worktree has its own HEAD. Even when a draft hides either
	# startup file, never continue into the enclosing worktree.
	found = subprocess.run(
		["git", "-C", str(start), "rev-parse", "--show-toplevel", "--verify", revision],
		capture_output=True,
	)
	if found.returncode:
		detail = os.fsdecode(found.stderr).strip()
		raise RuntimeError(f"no `@Grove` found with a commit from {start}: {detail}\n{USAGE}")
	folder, commit = os.fsdecode(found.stdout).removesuffix("\n").rsplit("\n", 1)
	return Path(folder).resolve(), commit


def _read_entry(root: Path, *, commit: str) -> bytes:
	read = subprocess.run(
		["git", "-C", str(root), "cat-file", "blob", f"{commit}:py_entry.py"],
		capture_output=True,
	)
	if read.returncode:
		raise RuntimeError(f"cannot read py_entry.py in {root} at {commit}: {os.fsdecode(read.stderr).strip()}")
	if read.stdout.partition(b"\n")[0].removesuffix(b"\r") != _ENTRY:
		raise RuntimeError(f"unrecognized py_entry.py in {root} at {commit}. Check the versions of pycli and this `@Grove`.")
	return read.stdout


def main(argv: list[str] | None = None) -> int:
	args = list(sys.argv[1:] if argv is None else argv)
	start_arg, forwarded = split_args(args)
	start = Path.cwd() if start_arg is None else start_arg.resolve()
	if not start.is_dir():
		print(f"pycli: -C {start_arg}: not a directory", file=sys.stderr)
		return 1
	return _run(forwarded, start=start)


def _run(forwarded: list[str], *, start: Path, from_clone: str | None = None) -> int:
	try:
		if from_clone is not None and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", from_clone):
			raise RuntimeError("start in the clone with its full commit id")
		root, commit = _worktree(start, revision=from_clone or "HEAD")
		source = _read_entry(root, commit=commit)
		# Importing py_entry by name here would execute the saved file.
		entry = {"__name__": "py_entry"}
		exec(compile(source, f"{commit}:py_entry.py", "exec"), entry)
		if from_clone is not None and forwarded[:1] == ["--install-launcher"]:
			install = entry.get("install_launcher")
			if not callable(install):
				raise RuntimeError(f"py_entry.py in {root} at {commit} cannot install the launcher")
			return install(root=root, commit=commit, argv=forwarded[1:])
		begin = entry.get("start")
		if not callable(begin):
			raise RuntimeError(f"py_entry.py in {root} at {commit} does not define start")
		return begin(root=root, commit=commit, cwd=start, argv=forwarded)
	except (OSError, RuntimeError, ValueError, SyntaxError) as exc:
		print(f"pycli: {exc}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	# Only the first call from a clone brings the id that supplied this
	# file. The installed console script enters main() directly.
	if sys.argv[1:2] == ["--from-clone"]:
		commit = sys.argv[2] if len(sys.argv) >= 3 else ""
		sys.exit(_run(sys.argv[3:], start=Path.cwd(), from_clone=commit))
	sys.exit(main())
