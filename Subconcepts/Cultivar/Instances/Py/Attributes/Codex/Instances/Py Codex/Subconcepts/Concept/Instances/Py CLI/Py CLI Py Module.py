import difflib
import json
import os
import shutil
import signal
import site
import subprocess
import sys
import sysconfig
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import py_bootstrap

import mdai_file_py_module
import cultivar_py_module
import py_lib_py_module

LAUNCHER = "pycli_launcher.py"

_PY_SCRIPT_FACET = "Py Script"
_SERVICE_FACET = "Py Service"

_EXECUTABLE_WRAPPER_GLOB = "* Wrapper.mdai"
_EDITABLE_MARKERS = ("py_cli", "py-cli")


@dataclass(frozen=True)
class PyCliCommand:
	cultivar: str
	name: str
	concept: str
	facet: str
	path: Path
	definition: str


def discover_py_cli_commands() -> list[PyCliCommand]:
	found: list[PyCliCommand] = []
	for cultivar_root in cultivar_py_module.iter_peer_cultivars(py_bootstrap.CODE_FOLDER):
		for executable_wrapper in cultivar_root.rglob(_EXECUTABLE_WRAPPER_GLOB):
			concept = executable_wrapper.parent.name
			for facet in (_PY_SCRIPT_FACET, _SERVICE_FACET):
				if executable_wrapper.name != f"{concept} {facet} Wrapper.mdai":
					continue
				# The definition and executable come from the same folder.
				definition = mdai_file_py_module.MdaiFile.from_path(executable_wrapper).definition
				found.append(
					PyCliCommand(
						cultivar=cultivar_root.name,
						name=py_lib_py_module.identifier_from_concept(f"{concept} {facet}"),
						concept=concept,
						facet=facet,
						path=executable_wrapper.parent / f"{concept} {facet}.py",
						definition=definition or "",
					)
				)
	return sorted(found, key=lambda s: (s.cultivar, s.name))


def _print_by_cultivar(py_cli_commands: list[PyCliCommand], *, width: int) -> None:
	groups: dict[str, list[PyCliCommand]] = {}
	for s in py_cli_commands:
		groups.setdefault(s.cultivar, []).append(s)
	for cultivar in sorted(groups):
		print()
		print(f"  {cultivar}:")
		for s in groups[cultivar]:
			if s.definition:
				print(f"	{s.name:<{width}}  {s.definition}")
			else:
				print(f"	{s.name}")


def print_help(py_cli_commands: list[PyCliCommand]) -> None:
	print("usage: pycli <py_cli_command> [args...]")
	print()
	print("The CLI for the CoGrove lineage. Walks the tree of each")
	print("`@Cultivar` for each `@Py Script Wrapper` and `@Py Service Wrapper`")
	print("and dispatches by subprocess. Each name derives mechanically")
	print("from its `@Concept - Name`.")
	print()
	if not py_cli_commands:
		print("(no `@Py Script` or `@Py Service` discovered)")
		return
	width = max(len(s.name) for s in py_cli_commands)
	print("Each `@Py Script`, by `@Cultivar`:")
	_print_by_cultivar([s for s in py_cli_commands if s.facet == _PY_SCRIPT_FACET], width=width)
	services = [s for s in py_cli_commands if s.facet == _SERVICE_FACET]
	if services:
		print()
		print("Each `@Py Service`, by `@Cultivar`, which runs until it is stopped:")
		_print_by_cultivar(services, width=width)
	print()
	print("Help for one: pycli <py_cli_command> --help")


def suggest(name: str, *, py_cli_commands: list[PyCliCommand]) -> list[str]:
	return difflib.get_close_matches(
		name, [s.name for s in py_cli_commands], n=3, cutoff=0.5
	)


def run_command(
	name: str,
	*,
	root: Path,
	args: Sequence[str] = (),
	path: str | None = None,
	timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
	# Keep this call's launcher until the next call finishes. The working
	# folder alone tells it where to choose a commit and an interpreter.
	launcher = py_bootstrap.CODE_FOLDER / LAUNCHER
	# Consume the launcher options here, so even a name starting with
	# a dash goes on to dispatch in this folder.
	command = [sys.executable, "-I", str(launcher), "-C", ".", name, *args]
	env = dict(os.environ)
	for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONPYCACHEPREFIX", "VIRTUAL_ENV"):
		env.pop(key, None)
	env["PYTHONUTF8"] = "1"
	if path:
		env["PATH"] = path
	with subprocess.Popen(
		command, cwd=root, env=env, stdin=subprocess.DEVNULL,
		stdout=subprocess.PIPE, stderr=subprocess.PIPE,
		text=True, encoding="utf-8", errors="replace",
	) as running:
		try:
			out, err = running.communicate(timeout=timeout)
		except subprocess.TimeoutExpired:
			# Killing the launcher alone would leave the command running.
			if os.name == "posix":
				running.send_signal(signal.SIGALRM)
			else:
				running.kill()
			raise
	return subprocess.CompletedProcess(command, running.returncode, stdout=out, stderr=err)


def run_py_script(name: str, *, root: Path, args: Sequence[str] = ()) -> dict:
	print(f"{root.name}: {name}", file=sys.stderr)
	result = run_command(name, root=root, args=args)
	if result.stderr:
		print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
	try:
		payload = json.loads(result.stdout)
	except json.JSONDecodeError:
		payload = None
	if result.returncode:
		said = payload.get("error") if isinstance(payload, dict) else None
		detail = said or (result.stdout or result.stderr).strip() or f"exit {result.returncode}"
		raise RuntimeError(f"{name} failed in {root}: {detail}")
	if not isinstance(payload, dict):
		raise RuntimeError(f"{name} in {root} returned non-JSON stdout: {result.stdout!r}")
	return payload


def child_env() -> dict[str, str]:
	# Only the selected code supplies imports, even on a registry miss.
	env = dict(os.environ)
	env.pop("PYTHONHOME", None)
	env.pop("PYTHONPYCACHEPREFIX", None)
	env["PYTHONPATH"] = str(py_bootstrap.CODE_FOLDER)
	return env


def dispatch(argv: list[str] | None = None, *, replace_process: bool = False) -> int:
	args = list(sys.argv[1:] if argv is None else argv)
	py_cli_commands = discover_py_cli_commands()

	if not args or args[0] in ("--help", "-h"):
		print_help(py_cli_commands)
		return 0

	name, *rest = args
	matches = [s for s in py_cli_commands if s.name == name]
	if not matches:
		print(f"ERROR: no `@Py Script` or `@Py Service` is named {name!r}", file=sys.stderr)
		suggestions = suggest(name, py_cli_commands=py_cli_commands)
		if suggestions:
			print(f"Did you mean: {', '.join(suggestions)}?", file=sys.stderr)
		return 1
	if len(matches) > 1:
		print(
			f"ERROR: {name!r} resolves to more than one `@Concept`:",
			file=sys.stderr,
		)
		for s in matches:
			print(f"  {s.cultivar}: {s.path}", file=sys.stderr)
		return 1

	target = matches[0]
	if not target.path.is_file():
		print(
			f"ERROR: `@{target.facet}` not found for `@{target.concept}`: "
			f"{target.path}",
			file=sys.stderr,
		)
		return 1
	command = [sys.executable, str(target.path), *rest]
	if replace_process and os.name == "posix":
		# The launcher waits for this process before removing the code.
		os.execve(sys.executable, command, child_env())
	return subprocess.run(command, env=child_env()).returncode


# ---------------------------------------------------------------------------
# The installed launcher
# ---------------------------------------------------------------------------

def _site_packages_folders() -> list[Path]:
	folders: list[Path] = []
	try:
		folders.append(Path(site.getusersitepackages()))
	except Exception:  # noqa: BLE001 - `site` can refuse under odd embeddings
		pass
	try:
		folders.extend(Path(item) for item in site.getsitepackages())
	except Exception:  # noqa: BLE001
		pass
	return [folder for folder in folders if folder.is_dir()]


def _editable_leftovers(folders: list[Path]) -> list[Path]:
	# A wheel install leaves only `pycli_launcher.py` and a dist-info. An
	# editable install leaves a `.pth` or `.egg-link` naming the package,
	# and that file pins `pycli` to one checkout.
	found: list[Path] = []
	for folder in folders:
		for child in folder.iterdir():
			name = child.name.lower()
			if child.suffix in {".pth", ".egg-link"} and any(
				marker in name for marker in _EDITABLE_MARKERS
			):
				found.append(child)
	return found


def before_install(args: str) -> str:
	# The same first read as `@Py CLI - Before Installation`. Each line
	# the report gives must work without pycli or an active environment.
	return (
		'commit=$(git rev-parse --verify HEAD) && '
		'launcher=$(git cat-file blob "${commit}:pycli_launcher.py") && '
		r"""case "$launcher" in '# Grove Python launcher 1'$'\n'*) true ;; """
		'*) echo "pycli: incompatible launcher in $PWD at $commit" >&2; false ;; esac && '
		'python -I -c "$launcher" --from-clone "$commit" ' + args
	)


def _pip_install() -> str:
	# An `@Operating System` that manages its own Python refuses a user install without
	# the override. The launcher is one stdlib file in the user site.
	marker = Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED"
	override = " --break-system-packages" if marker.is_file() else ""
	return before_install(f"--install-launcher{override}")


def check_launcher(source: py_lib_py_module.CommittedFiles) -> tuple[str, str]:
	on_path = shutil.which("pycli")
	folders = _site_packages_folders()
	leftovers = _editable_leftovers(folders)
	if leftovers:
		listed = ", ".join(str(path) for path in leftovers)
		return "fail", (
			f"editable py-cli install left at {listed}; "
			f"use its Python to run `python -m pip uninstall py-cli`, then run {_pip_install()}"
		)
	if on_path is None:
		return "fail", (
			"pycli is not on PATH. Check that PATH includes Python's user scripts folder. "
			f"If pycli is missing, run {_pip_install()}"
		)
	installed = next(
		(folder / LAUNCHER for folder in folders if (folder / LAUNCHER).is_file()),
		None,
	)
	if installed is None:
		return "warn", f"pycli at {on_path}, but no {LAUNCHER} in a `site-packages` folder. Check the install before running {_pip_install()}"
	own = source.read_text(source.root / LAUNCHER)
	if installed.read_text(encoding="utf-8") != own.replace("\r\n", "\n"):
		return "warn", (
			f"installed {installed} differs from {LAUNCHER} at {source.commit[:12]}. "
			f"Before refreshing a shared launcher, check `@Py CLI - Install`. To refresh it, run {_pip_install()}"
		)
	return "ok", f"pycli at {on_path}; launcher {installed}"
