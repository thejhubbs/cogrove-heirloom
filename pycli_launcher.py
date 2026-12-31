# Grove Python launcher 1
"""Locate one `@Grove` and start its committed Python entry.

A caller can carry this file or use an installed copy. After the first read,
the selected commit chooses the interpreter and commands.
"""

from __future__ import annotations

import os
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


def read_entry(root: Path, *, commit: str) -> bytes:
	read = subprocess.run(
		["git", "-C", str(root), "cat-file", "blob", f"{commit}:py_entry.py"],
		capture_output=True,
	)
	if read.returncode:
		raise RuntimeError(f"cannot read py_entry.py in {root} at {commit}: {os.fsdecode(read.stderr).strip()}")
	if read.stdout.partition(b"\n")[0].removesuffix(b"\r") != _ENTRY:
		raise RuntimeError(f"unrecognized py_entry.py in {root} at {commit}. Check the versions of pycli and this `@Grove`.")
	return read.stdout


def main(argv: list[str] | None = None, *, revision: str = "HEAD") -> int:
	start_arg, forwarded = split_args(list(sys.argv[1:] if argv is None else argv))
	start = Path.cwd() if start_arg is None else start_arg.resolve()
	if not start.is_dir():
		print(f"pycli: -C {start_arg}: not a directory", file=sys.stderr)
		return 1
	try:
		root, commit = _worktree(start, revision=revision)
		source = read_entry(root, commit=commit)
		# Importing py_entry by name here would execute the saved file.
		entry = {"__name__": "py_entry"}
		exec(compile(source, f"{commit}:py_entry.py", "exec"), entry)
		return entry["start"](root=root, commit=commit, cwd=start, argv=forwarded)
	except (OSError, RuntimeError, ValueError, SyntaxError) as exc:
		print(f"pycli: {exc}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	# A caller that has already chosen a commit gives its id first. Servers
	# started from an earlier commit look for this option and for the first
	# line of this file, so both keep their exact words.
	if sys.argv[1:2] == ["--from-clone"]:
		sys.exit(main(sys.argv[3:], revision=sys.argv[2]))
	sys.exit(main())
