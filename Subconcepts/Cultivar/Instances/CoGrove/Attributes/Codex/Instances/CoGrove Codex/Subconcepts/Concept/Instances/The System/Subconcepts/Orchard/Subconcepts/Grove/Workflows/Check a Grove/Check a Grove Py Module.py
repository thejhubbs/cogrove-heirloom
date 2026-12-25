import json
import os
import re
import shutil
import site
import subprocess
import sys
import sysconfig
from collections.abc import Callable, Mapping
from pathlib import Path

import py_bootstrap

import heading_hook_py_module
import install_dependencies_py_module
import orchard_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_repository_py_module
import version_control_worktree_py_module


# No third-party imports. This runs on a `@Grove` with nothing installed.

_OK = "ok"
_WARN = "warn"
_FAIL = "fail"

_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_SYSTEM = version_control_py_module.SYSTEM_NAME
_VERSION_CONTROL_BRANCH_USES = {
	_MAIN_BRANCH: "`@Main Branch`, which `@Make a Release` moves",
	_STAGING_BRANCH: "`@Staging Branch`, which every folder starts from, brings in and lands on",
}
_LAUNCHER_NAME = "pycli_launcher.py"
_EDITABLE_MARKERS = ("py_cli", "py-cli")
_PY_MODULE_SUFFIX = " Py Module.py"
_PY_SCRIPT_SUFFIX = " Py Script.py"
_CHECKS_ITS_REQUIREMENTS = "`@Check a Grove - Provides a Heading Hook - Checks Its Requirements`"
_CHECK_HEADING = re.compile(r"### (\S(?:.*\S)?) \((warn|fail) on error\)")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")
# An `@Operating System` that splits `venv` out of its Python leaves out `ensurepip`,
# which every new `.venv` needs.
_VENV_MODULE = "ensurepip"
_VERSION_SECONDS = 20
_SYSTEM_CLEARS = "the way the `@Operating System` `@Instance` of this `@Machine` says, under Package Manager"
# The whole tree: without `--all`, npm reads only the packages `package.json`
# names, and misses one they need that is gone.
_NPM_LS = ("ls", "--all", "--json")


def _result(name: str, *, status: str, detail: str) -> dict:
	return {"name": name, "status": status, "detail": detail}


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _machine_path(root: Path) -> str:
	# A shell that has entered `.venv` finds the `@Grove`'s own `python` and
	# `pip` first, and each of `@Dependency - Commands` is asked of the `@Machine`.
	venv = (root / ".venv").resolve()
	return os.pathsep.join(
		entry
		for entry in os.environ.get("PATH", os.defpath).split(os.pathsep)
		if entry and not Path(entry).resolve().is_relative_to(venv)
	)


def _version_numbers(answer: str) -> tuple[int, ...]:
	# `git version 2.53.0`, `v22.22.1` and `Python 3.14.4` each hold one.
	match = _VERSION_RE.search(answer)
	if match is None:
		return ()
	return tuple(int(piece) for piece in match.group(0).split("."))


def _dotted(numbers: tuple[int, ...]) -> str:
	return ".".join(str(part) for part in numbers)


def _check_commands(root: Path) -> dict:
	name = "commands"
	commands = install_dependencies_py_module.declared_commands(
		install_dependencies_py_module.collect_declarations(root)
	)
	if not commands:
		return _result(name, status=_OK, detail="nothing declared under `@Dependency - Commands`")
	path = _machine_path(root)
	found: list[str] = []
	problems: list[str] = []
	for declared in commands:
		who = ", ".join(declared.paths)
		executable = shutil.which(declared.name, path=path)
		if executable is None:
			problems.append(f"{declared.name} not found on PATH ({who})")
			continue
		try:
			result = subprocess.run(
				[executable, "--version"], capture_output=True, text=True, errors="replace",
				stdin=subprocess.DEVNULL, timeout=_VERSION_SECONDS,
			)
		except (OSError, subprocess.TimeoutExpired) as exc:
			problems.append(f"could not check {executable} ({exc}) ({who})")
			continue
		# A `@Command` such as crontab has no version to give. Starting it is enough.
		if result.returncode and declared.floor:
			problems.append(f"{executable} --version exited {result.returncode} ({who})")
			continue
		version = () if result.returncode else _version_numbers(result.stdout or result.stderr)
		if version[: len(declared.floor)] < declared.floor:
			held = _dotted(version) if version else "names no version"
			problems.append(
				f"{executable} {held}, {_dotted(declared.floor)} or newer is needed ({who})"
			)
			continue
		found.append(f"{declared.name} {_dotted(version)}".strip())
	if problems:
		return _result(
			name, status=_FAIL,
			detail=f"{'; '.join(problems)}. Check the path and version where each `@Command` will run. "
			f"Install missing requirements {_SYSTEM_CLEARS}",
		)
	return _result(name, status=_OK, detail=", ".join(found))


def _missing_modules(python: Path, *, names: tuple[str, ...]) -> list[str]:
	probe = (
		"import importlib.util, sys; "
		"print(' '.join(name for name in sys.argv[1:] if importlib.util.find_spec(name) is None))"
	)
	result = subprocess.run(
		[str(python), "-c", probe, *names],
		capture_output=True,
		text=True,
		stdin=subprocess.DEVNULL,
	)
	if result.returncode != 0:
		raise RuntimeError((result.stderr or f"{python} exited {result.returncode}").strip())
	return result.stdout.split()


def _machine_python(root: Path) -> Path:
	# With a `.venv` the check runs inside it, where pip is always present,
	# so the parts are asked of the Python that `.venv` was made from.
	return install_dependencies_py_module.base_python(root) or Path(sys.executable)


def _check_python_venv(root: Path) -> dict:
	name = "python venv"
	python = _machine_python(root)
	if _missing_modules(python, names=(_VENV_MODULE,)):
		return _result(name, status=_WARN, detail=f"{python} lacks venv; install it {_SYSTEM_CLEARS}")
	return _result(name, status=_OK, detail=f"{python} has venv")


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


def _before_install(args: str) -> str:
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
	return _before_install(f"--install-launcher{override}")


def _check_launcher(root: Path) -> dict:
	on_path = shutil.which("pycli")
	folders = _site_packages_folders()
	leftovers = _editable_leftovers(folders)
	if leftovers:
		listed = ", ".join(str(path) for path in leftovers)
		return _result(
			"launcher",
			status=_FAIL,
			detail=f"editable py-cli install left at {listed}; "
			f"use its Python to run `python -m pip uninstall py-cli`, then run {_pip_install()}",
		)
	if on_path is None:
		return _result(
			"launcher",
			status=_FAIL,
			detail="pycli is not on PATH. Check that PATH includes Python's user scripts folder. "
			f"If pycli is missing, run {_pip_install()}",
		)
	installed = next(
		(folder / _LAUNCHER_NAME for folder in folders if (folder / _LAUNCHER_NAME).is_file()),
		None,
	)
	if installed is None:
		return _result(
			"launcher", status=_WARN,
			detail=f"pycli at {on_path}, but no {_LAUNCHER_NAME} in a `site-packages` folder. Check the install before running {_pip_install()}",
		)
	source = py_lib_py_module.CommittedFiles(root=root)
	own = source.read_text(root / _LAUNCHER_NAME)
	if installed.read_text(encoding="utf-8") != own.replace("\r\n", "\n"):
		return _result(
			"launcher",
			status=_WARN,
			detail=f"installed {installed} differs from {_LAUNCHER_NAME} at {source.commit[:12]}. "
			f"Before refreshing a shared launcher, check `@Py CLI - Install`. To refresh it, run {_pip_install()}",
		)
	return _result("launcher", status=_OK, detail=f"pycli at {on_path}; launcher {installed}")


def _check_repository(root: Path) -> dict:
	try:
		top = version_control_worktree_py_module.worktree_root(root=root)
	except RuntimeError as exc:
		return _result(_SYSTEM, status=_FAIL, detail=" ".join(str(exc).split()))
	if top != root.resolve():
		return _result(
			_SYSTEM,
			status=_FAIL,
			detail="No `@Version Control Repository` here. A `@Grove` is planted by `@Create a Grove` or cloned from its remote, "
			"and brings its history",
		)
	if not version_control_repository_py_module.has_commits(root=root):
		return _result(
			_SYSTEM, status=_FAIL,
			detail="no commit yet. A planted or cloned `@Grove` has a commit from its start",
		)
	head = version_control_py_module.current_commit(root=root)
	version_control_branch = version_control_branch_py_module.current_version_control_branch(root=root)
	where = f" on {version_control_branch}" if version_control_branch else " on no `@Version Control Branch`"
	# Each kind of `@Grove` is held to each `@Version Control Branch` it needs. A `@Work Grove` is
	# on the `@Work Grove - Branch` and needs the `@Staging Branch`, which it starts from and
	# lands on. An `@Heirloom` left as cloned follows the `@Heirloom - Channel` and needs no
	# other `@Version Control Branch`. Each other `@Grove` is checked for the branches it needs for work.
	if py_lib_py_module.is_work_grove(root=root):
		warnings = _lacking(root, needed=(_STAGING_BRANCH,))
	elif orchard_py_module.orchard_place(root=root)[0] == orchard_py_module.HEIRLOOM_GROVE:
		warnings = []
		if version_control_branch not in orchard_py_module.HEIRLOOM_CHANNELS:
			warnings.append(
				f"`@Heirloom` is{where}, not on the `@Main Branch` or the `@Staging Branch`, the two an "
				f"`@Heirloom - Channel` can be; work is made in a `@Grove` of your own ({version_control_branch_py_module.open_branch_instruction(_MAIN_BRANCH)} "
				f"for each `@Release` or {version_control_branch_py_module.open_branch_instruction(_STAGING_BRANCH)} for each `@Landing`, by `@The User`, once "
				"nothing made here is left to carry out)"
			)
	else:
		warnings = _lacking(root, needed=(_MAIN_BRANCH, _STAGING_BRANCH))
		if version_control_branch != _DEV_BRANCH:
			start = None if version_control_branch_py_module.branch_commit(_DEV_BRANCH, root=root) else _STAGING_BRANCH
			enter = version_control_branch_py_module.open_branch_instruction(_DEV_BRANCH, start=start)
			warnings.append(
				f"`@Grove` is{where}, not on the `@Dev Branch`, where Direct work is made ({enter})"
			)
	if warnings:
		return _result(_SYSTEM, status=_WARN, detail="; ".join(warnings))
	return _result(_SYSTEM, status=_OK, detail=f"Commit {head[:12]}{where}")


def _lacking(root: Path, *, needed: tuple[str, ...]) -> list[str]:
	warnings = []
	for name in needed:
		if version_control_branch_py_module.branch_commit(name, root=root) is not None:
			continue
		start = _MAIN_BRANCH if name == _STAGING_BRANCH else _STAGING_BRANCH
		if name == _MAIN_BRANCH and version_control_branch_py_module.branch_commit(start, root=root) is None:
			start = None
		makes = version_control_branch_py_module.missing_branch_instruction(name, start=start, root=root)
		warnings.append(f"no {_VERSION_CONTROL_BRANCH_USES[name]} ({makes})")
	return warnings


def _check_commit_identity(root: Path) -> dict:
	ready, detail = version_control_repository_py_module.commit_identity(root=root)
	return _result(f"{_SYSTEM} identity", status=_OK if ready else _FAIL, detail=detail)


def _distribution_versions(python: Path) -> dict[str, str]:
	# Ask the target Python in isolation. Import names need not be distribution
	# names, and importing a package could run its code.
	result = subprocess.run(
		[str(python), "-I", "-c", (
			"import importlib.metadata, json; "
			"print(json.dumps({d.name: d.version for d in importlib.metadata.distributions() if d.name}))"
		)],
		capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=_VERSION_SECONDS,
	)
	if result.returncode:
		raise RuntimeError((result.stderr or f"{python} exited {result.returncode}").strip())
	return {
		install_dependencies_py_module.normalize_pip_name(name): version
		for name, version in json.loads(result.stdout).items()
	}


def _check_venv(root: Path) -> dict:
	declarations = install_dependencies_py_module.collect_declarations(root)
	tokens = install_dependencies_py_module.requirement_tokens(declarations)
	paths: dict[str, list[str]] = {}
	normalize = install_dependencies_py_module.normalize_pip_name
	for package in declarations.packages:
		paths.setdefault(normalize(package.name), []).append(package.path)

	def problem(detail: str, *, status: str = _FAIL) -> dict:
		return _result("venv", status=status, detail=f"{detail}; run {_before_install('install_dependencies_py_script')}")

	python = install_dependencies_py_module.venv_python(root)
	if python is None or not install_dependencies_py_module.venv_usable(root):
		missing = "no .venv" if python is None else ".venv Python will not start"
		return problem(f"{missing}. Required here: {install_dependencies_py_module.describe_declarations(declarations)}" if paths else missing)

	lock = root / install_dependencies_py_module.LOCKFILE_NAME
	text = lock.read_text(encoding="utf-8") if lock.is_file() else ""
	locked = install_dependencies_py_module.declared_tokens(text)
	if locked != tokens:
		reason = "requirements.lock was resolved from a different declared set" if text else "no requirements.lock"
		if not paths:
			return problem(reason, status=_WARN)
		return problem(f"{reason}. Required here: {install_dependencies_py_module.describe_declarations(declarations)}")

	pins = {}
	for line in text.splitlines():
		name, separator, version = line.partition("==")
		if separator and not name.startswith("#"):
			pins[normalize(name.strip())] = version.strip()
	present = _distribution_versions(python) if paths else {}
	problems = []
	for name, files in sorted(paths.items()):
		if name not in present:
			detail = "missing from .venv"
		elif name not in pins:
			detail = "missing from requirements.lock"
		elif present[name] != pins[name]:
			detail = f"installed at {present[name]}, locked at {pins[name]}"
		else:
			continue
		problems.append(f"{name} {detail} ({', '.join(dict.fromkeys(files))})")
	if problems:
		return problem("; ".join(problems))
	local = root / ".venv/bin/pycli_launcher.py"
	if not local.is_file() or local.is_symlink():
		return problem(f"{local} is missing or is a symbolic link", status=_WARN)
	source = py_lib_py_module.CommittedFiles(root=root)
	if local.read_bytes() != source.read_text(root / _LAUNCHER_NAME).encode("utf-8"):
		return problem(f"{local} differs from {_LAUNCHER_NAME} at {source.commit[:12]}", status=_WARN)
	return _result("venv", status=_OK, detail=f".venv current with {len(tokens)} declared requirement(s)")


def _listed_code_files(root: Path) -> list[str]:
	return [
		item
		for item in version_control_py_module.listed_paths(under=py_bootstrap.CULTIVAR_INSTANCES, root=root)
		if item.endswith((_PY_MODULE_SUFFIX, _PY_SCRIPT_SUFFIX))
	]


def _check_probe_caches(root: Path) -> dict:
	cached: dict[str, Path] = {}
	for name, path in py_bootstrap.parse_centralized_module_cache(root):
		cached[name] = path
	for name, path in py_bootstrap.parse_centralized_script_cache(root):
		cached[name] = path
	cached_paths = {path.resolve() for path in cached.values()}
	missing_entries = [
		item for item in _listed_code_files(root)
		if (root / item).resolve() not in cached_paths
	]
	dead_entries = [
		name for name, path in cached.items() if not path.is_file()
	]
	if missing_entries or dead_entries:
		parts: list[str] = []
		if missing_entries:
			parts.append(f"{len(missing_entries)} file(s) without a cache entry")
		if dead_entries:
			parts.append(f"{len(dead_entries)} entry(ies) whose file is gone")
		return _result(
			"probe caches",
			status=_WARN,
			detail="; ".join(parts) + "; run sync_probe_caches_py_script",
		)
	return _result("probe caches", status=_OK, detail=f"{len(cached)} `@Py Module` and `@Py Script` entries current")


def _check_node_modules(root: Path) -> dict:
	name = "node modules"
	declarations = install_dependencies_py_module.collect_declarations(root)
	ranges = install_dependencies_py_module.npm_ranges(declarations)
	paths: dict[str, list[str]] = {}
	for package in declarations.npm_packages:
		paths.setdefault(package.name, []).append(package.path)

	def problem(detail: str, *, status: str = _FAIL) -> dict:
		return _result(name, status=status, detail=f"{detail}; run {_before_install('install_dependencies_py_script')}")

	manifest = root / install_dependencies_py_module.NODE_PACKAGE_FILE_NAME
	if not manifest.is_file() and not ranges:
		return problem("no package.json", status=_WARN)
	try:
		package_json = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else {}
	except json.JSONDecodeError as exc:
		return problem(f"Could not read package.json: {exc}")
	given = package_json.get("devDependencies", {}) if isinstance(package_json, dict) else None
	if not isinstance(given, dict):
		return problem("Invalid devDependencies in package.json")
	problems = []
	for package_name, expected in ranges.items():
		if given.get(package_name) != expected:
			problems.append(
				f"package.json needs {package_name}@{expected} ({', '.join(dict.fromkeys(paths[package_name]))})"
			)
	extra = sorted(given.keys() - ranges.keys())
	if extra:
		problems.append(f"package.json still declares {', '.join(extra)}")

	npm = shutil.which("npm")
	if npm is None:
		if problems:
			return problem("; ".join(problems))
		return _result(
			name, status=_WARN, detail="npm is not on PATH. Rerun the check where npm can inspect node_modules/"
		)
	if not manifest.is_file():
		return problem("; ".join(problems))
	result = subprocess.run(
		[npm, *_NPM_LS], cwd=str(root), capture_output=True, text=True,
		encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
	)
	try:
		tree = json.loads(result.stdout)
	except json.JSONDecodeError:
		tree = None
	if not isinstance(tree, dict):
		return problem("; ".join([*problems, f"npm ls exits {result.returncode} and names no problem"]))
	installed = tree.get("dependencies") or {}
	for package_name, expected in ranges.items():
		if given.get(package_name) != expected:
			continue
		item = installed.get(package_name) if isinstance(installed, dict) else None
		if not isinstance(item, dict) or not item.get("version") or item.get("missing") or item.get("invalid"):
			problems.append(
				f"{package_name}@{expected} missing or incompatible in node_modules/ "
				f"({', '.join(dict.fromkeys(paths[package_name]))})"
			)
	issues = tree.get("problems") or []
	if issues:
		more = f", and {len(issues) - 1} more" if len(issues) > 1 else ""
		problems.append(f"npm ls finds {issues[0]}{more}")
	elif result.returncode != 0:
		problems.append(f"npm ls exits {result.returncode} and names no problem")
	if problems:
		return problem("; ".join(problems))
	return _result(name, status=_OK, detail="npm ls finds node_modules/ in line with package.json")


def _contribution(section: dict, *, root: Path, environ: Mapping[str, str], on_error: str) -> tuple[str, str]:
	concept = section["concept"]
	module = heading_hook_py_module.consumer_module(section)
	answer = module.check_grove(root=root, environ=environ)
	if not isinstance(answer, tuple) or len(answer) != 2:
		raise ValueError(f"{concept}.check_grove must return (status, detail)")
	status, detail = answer
	if not isinstance(status, str) or status not in (_OK, _WARN, on_error) or not isinstance(detail, str):
		raise ValueError(f"{concept}.check_grove returned an invalid status or detail")
	return status, detail


def _requirement(section: dict, *, root: Path, environ: Mapping[str, str], names: set[str]) -> dict:
	heading = section["answer"].partition("\n")[0]
	match = _CHECK_HEADING.fullmatch(heading)
	if not match or match[1] in names:
		names.add(f"{section['concept']} requirements")
		if match:
			raise ValueError(f"Duplicate check name {match[1]!r}")
		raise ValueError("Expected ### <check name> (warn on error) or ### <check name> (fail on error)")
	name, on_error = match.groups()
	names.add(name)
	try:
		status, detail = _contribution(section, root=root, environ=environ, on_error=on_error)
	except Exception as exc:
		status, detail = on_error, f"{type(exc).__name__}: {exc}"
	return _result(name, status=status, detail=detail)


def _reported(response: heading_hook_py_module.Response) -> dict:
	if response.section is None:
		return _result(
			"requirement checks", status=_FAIL,
			detail=f"Could not collect {response.reference}. Check `@Version Control` and the hook, then rerun. {response.error}",
		)
	if response.value is None:
		return _result(f"{response.section['concept']} requirements", status=_FAIL, detail=response.error)
	return response.value


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _guard(*, name: str, run: Callable[[], dict]) -> dict:
	try:
		return run()
	except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
		return _result(name, status=_FAIL, detail=f"{type(exc).__name__}: {exc}")


def check(
	*,
	environ: Mapping[str, str] | None = None,
) -> dict:
	# The `@Grove` it runs in, and no other: the interpreter, the launcher,
	# and the harness it reads all belong to this one.
	root = py_bootstrap.GROVE_FOLDER_ROOT
	env: Mapping[str, str] = os.environ if environ is None else environ
	names: set[str] = set()

	def built_in_checks(_):
		checks = [
			_guard(name="commands", run=lambda: _check_commands(root)),
			_guard(name="python venv", run=lambda: _check_python_venv(root)),
			_guard(name="launcher", run=lambda: _check_launcher(root)),
			_guard(name=_SYSTEM, run=lambda: _check_repository(root)),
			_guard(name=f"{_SYSTEM} identity", run=lambda: _check_commit_identity(root)),
			_guard(name="venv", run=lambda: _check_venv(root)),
			_guard(name="probe caches", run=lambda: _check_probe_caches(root)),
			_guard(name="node modules", run=lambda: _check_node_modules(root)),
		]
		names.update(item["name"] for item in checks)
		return checks

	with heading_hook_py_module.one_scan():
		report = heading_hook_py_module.run(
			operation=built_in_checks,
			after=[heading_hook_py_module.Hook(
				reference=_CHECKS_ITS_REQUIREMENTS,
				respond=lambda section, _: _requirement(section, root=root, environ=env, names=names),
				on_error="fail",
				problem=lambda check: check["detail"] if check["status"] == _FAIL else None,
			)],
		)
	if report.error is not None:
		raise RuntimeError(report.error)
	return {
		"ok": report.ok and all(item["status"] != _FAIL for item in report.result),
		"root": str(root),
		"checks": [*report.result, *map(_reported, report.after)],
	}
