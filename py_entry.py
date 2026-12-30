# Grove Python entry 1
"""Prepare the code for one `@Py CLI - Command` and start its interpreter.

The launcher loads `start` from Git before any import from the `@Grove`.
In the prepared folder this file runs as a script beside py_bootstrap.py.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory


def _git(*args: str, root: Path, data: bytes | None = None) -> bytes:
	# `@Git Py Module` itself needs the code we are about to read.
	result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, input=data)
	if result.returncode:
		raise RuntimeError(os.fsdecode(result.stderr).strip() or f"git {args[0]} failed")
	return result.stdout


def install_launcher(*, root: Path, commit: str, argv: list[str]) -> int:
	# pip builds in its source folder. Keep drafts, other build files and
	# all build outputs apart from the two files this package needs.
	if argv not in ([], ["--break-system-packages"]):
		raise RuntimeError("usage: --install-launcher [--break-system-packages]")
	if sys.prefix != sys.base_prefix:
		raise RuntimeError("install the launcher with the Python of the machine, outside any .venv")
	with TemporaryDirectory() as package:
		for name in ("pyproject.toml", "pycli_launcher.py"):
			data = _git("cat-file", "blob", f"{commit}:{name}", root=root)
			(Path(package) / name).write_bytes(data)
		env = dict(os.environ)
		env.pop("PYTHONPATH", None)
		env.pop("PYTHONHOME", None)
		command = [sys.executable, "-m", "pip", "install", "--user", *argv, "."]
		return subprocess.run(command, cwd=package, env=env).returncode


def _copy_code(code: Path, *, root: Path, commit: str) -> None:
	# Keep regular files as stored, with no checkout filters, links into
	# the working folder or dependence on the index.
	files = []
	for row in _git("ls-tree", "-rz", commit, root=root).split(b"\0"):
		if not row:
			continue
		info, path = row.split(b"\t", 1)
		mode, kind, oid = info.split()
		if kind != b"blob" or mode not in (b"100644", b"100755"):
			continue
		relative = Path(os.fsdecode(path))
		if relative.anchor or ".." in relative.parts:
			raise RuntimeError(f"invalid path in {commit}: {relative}")
		files.append((oid, code / relative, mode))

	request = b"".join(oid + b"\n" for oid, _, _ in files)
	objects = BytesIO(_git("cat-file", "--batch", root=root, data=request))
	for oid, dest, mode in files:
		name, kind, size = objects.readline().split()
		data = objects.read(int(size))
		if name != oid or kind != b"blob" or objects.read(1) != b"\n":
			raise RuntimeError(f"cannot read {dest} at {commit}")
		dest.parent.mkdir(parents=True, exist_ok=True)
		with dest.open("xb") as file:
			file.write(data)
		if mode == b"100755":
			dest.chmod(0o755)
	for required in ("py_entry.py", "py_bootstrap.py"):
		if not (code / required).is_file():
			raise RuntimeError(f"missing {required} in {root} at {commit}")


def start(*, root: Path, commit: str, cwd: Path, argv: list[str]) -> int:
	calls = root / ".cache/pycli"
	if calls.resolve() != calls:
		raise RuntimeError(f"the folder for running commands must be inside {root}: {calls}")
	calls.mkdir(parents=True, exist_ok=True)

	# A service may still import code as it stops. Forward the signal to
	# its group and keep the copy until the service itself has exited.
	child = None

	def forward(signum, frame):
		if child is None:
			raise SystemExit(128 + signum)
		try:
			# A new call that runs past its deadline has no time left to
			# shut down. Kill its group and let the launcher remove the copy.
			os.killpg(child.pid, signal.SIGKILL if signum == signal.SIGALRM else signum)
		except ProcessLookupError:
			pass

	previous = {}
	if os.name == "posix" and threading.current_thread() is threading.main_thread():
		for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGALRM):
			previous[sig] = signal.signal(sig, forward)
	try:
		with TemporaryDirectory(dir=calls) as run:
			code = Path(run) / commit
			_copy_code(code, root=root, commit=commit)
			python = Path(sys.executable)
			if not _inspects_dependencies(argv):
				python = venv_python(root) or python
			# Ignore inherited PYTHONPATH. The entry imports its own neighbors.
			command = [str(python), "-E", "-B", str(code / "py_entry.py"), *argv]
			with subprocess.Popen(command, cwd=cwd, start_new_session=bool(previous)) as child:
				status = child.wait()
				return 128 - status if status < 0 else status
	finally:
		for sig, handler in previous.items():
			signal.signal(sig, handler)


def below_the_floor(version: tuple, *, floor_text: str) -> str:
	# What a Python older than the floor is told, and nothing for a Python
	# that is new enough.
	floor = tuple(int(part) for part in floor_text.strip().split(".")[:2])
	if tuple(version[:2]) >= floor:
		return ""
	return (
		"this is Python {0}, and this `@Grove` needs Python {1} or newer; the `@Instance` "
		"of the `@Operating System` of this `@Machine` says how to install one"
	).format(".".join(str(part) for part in version[:3]), ".".join(str(part) for part in floor))


# Check the floor before importing code that needs that version of Python.
def _refuse_an_old_python() -> None:
	floor_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".python-version")
	try:
		with open(floor_file) as held:
			said = below_the_floor(tuple(sys.version_info), floor_text=held.read())
	except (OSError, ValueError):
		return
	if said:
		# As `emit_error` prints it, which is not imported yet.
		print(json.dumps({"error": said}, indent=2))
		sys.exit(1)


_INSTALL_PY_SCRIPT = "install_dependencies_py_script"
# Each `@Py Script` that runs on the Python of the `@Machine` when `.venv` is missing:
# file the requirements for this machine, check the folder or create the environment.
_NO_VENV_PY_SCRIPTS = (
	_INSTALL_PY_SCRIPT, "operating_system_py_script", "set_up_an_orchard_py_script",
)


def _inspects_dependencies(argv: list[str]) -> bool:
	# The interpreter under inspection may be present but unable to start.
	return argv[:1] == [_INSTALL_PY_SCRIPT] and "--check" in argv[1:]


def venv_python(root: Path) -> Path | None:
	# Same path as `@Install Dependencies`.
	candidate = root / ".venv/bin/python"
	return candidate if candidate.is_file() else None


def same_interpreter(*, left: Path, right: Path) -> bool:
	return os.path.abspath(left) == os.path.abspath(right)


def interpreter_action(root: Path, *, executable: Path, argv: list[str]) -> str:
	# `rerun` into `.venv`, `refuse` when it is missing, or `continue`.
	if _inspects_dependencies(argv):
		return "continue"
	venv = venv_python(root)
	if venv is not None and not same_interpreter(left=executable, right=venv):
		return "rerun"
	# The whole installation starts by creating the environment.
	# Its --concepts step alone needs the packages already in it.
	if venv is None and argv == ["install_what_arrived_py_script"]:
		return "continue"
	if venv is None and (not argv or argv[0] not in _NO_VENV_PY_SCRIPTS):
		return "refuse"
	return "continue"


def main(argv: list[str] | None = None) -> int:
	_refuse_an_old_python()

	import py_bootstrap
	import py_cli_py_module
	from py_lib_py_module import configure_utf8_stdout, emit_error

	configure_utf8_stdout()
	args = list(sys.argv[1:] if argv is None else argv)
	root = py_bootstrap.GROVE_FOLDER_ROOT
	action = interpreter_action(root, executable=Path(sys.executable), argv=args)
	if action == "rerun":
		venv = venv_python(root)
		assert venv is not None
		completed = subprocess.run(
			[str(venv), str(Path(__file__).resolve()), *args]
		)
		return completed.returncode
	if action == "refuse":
		emit_error(
			"no .venv in this `@Grove`; run install_dependencies_py_script"
		)
		return 1
	return py_cli_py_module.dispatch(args, replace_process=py_bootstrap.CALL_COMMIT is not None)


if __name__ == "__main__":
	sys.exit(main())
