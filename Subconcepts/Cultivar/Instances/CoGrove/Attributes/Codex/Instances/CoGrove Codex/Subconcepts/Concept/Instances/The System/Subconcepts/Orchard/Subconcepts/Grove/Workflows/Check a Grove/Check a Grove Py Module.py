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

from concept_py_module import Concept
import install_dependencies_py_module
import mdai_file_py_module
import coding_agent_harness_py_module
import ide_py_module
import orchard_py_module
import py_lib_py_module
import remote_repository_py_module
import user_profile_py_module
import grove_version_control_py_module
import version_control_py_module


# No third-party imports. This runs on a `@Grove` with nothing installed.

_OK = "ok"
_WARN = "warn"
_FAIL = "fail"

_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_REMOTE_NAME = version_control_py_module.REMOTE_NAME
_VERSION_CONTROL_BRANCH_USES = {
	_MAIN_BRANCH: "`@Main Branch`, which `@Make a Release` moves",
	_STAGING_BRANCH: "`@Staging Branch`, which every folder starts from, brings in and lands on",
}
_LAUNCHER_NAME = "pycli_launcher.py"
_EDITABLE_MARKERS = ("py_cli", "py-cli")
_PY_MODULE_SUFFIX = " Py Module.py"
_PY_SCRIPT_SUFFIX = " Py Script.py"
_CONNECTORS_MDAI_BODY_SECTION = "Connectors"
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")
# An `@Operating System` that splits `venv` out of its Python leaves out `ensurepip`,
# which every new `.venv` needs.
_VENV_MODULE = "ensurepip"
_IDENTITY_KEYS = ("user.name", "user.email")
_EXTENSION_CONCEPT = "CoGrove IDE Extension"
_EXTENSION_INSTALL = "install_a_cogrove_ide_extension_py_script"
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


def _command_version(name: str, *, path: str | None = None, any_exit: bool = False) -> str | None:
	# A `@Command` found on PATH can be one that does not run here, as a Windows
	# copy is under WSL, so it is asked for its version. With `any_exit`, one
	# that starts counts whatever it exits with, and answers no version, since
	# a `@Command` such as `crontab` has no way to give one.
	found = shutil.which(name, path=path)
	if found is None:
		return None
	try:
		result = subprocess.run(
			[found, "--version"],
			capture_output=True,
			text=True,
			stdin=subprocess.DEVNULL,
			timeout=_VERSION_SECONDS,
		)
	except (OSError, subprocess.TimeoutExpired):
		return None
	if result.returncode != 0:
		return "" if any_exit else None
	return (result.stdout or result.stderr).strip()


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
		who = ", ".join(declared.cultivars)
		answer = _command_version(declared.name, path=path, any_exit=not declared.floor)
		if answer is None:
			problems.append(f"{declared.name} not found, or found and unable to run ({who})")
			continue
		version = _version_numbers(answer)
		if version[: len(declared.floor)] < declared.floor:
			held = _dotted(version) if version else "names no version"
			problems.append(
				f"{declared.name} {held}; {_dotted(declared.floor)} or newer is needed ({who})"
			)
			continue
		found.append(f"{declared.name} {_dotted(version)}".strip())
	if problems:
		return _result(name, status=_WARN, detail=f"{'; '.join(problems)}; install each {_SYSTEM_CLEARS}")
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


def _launcher_text(path: Path) -> bytes:
	# The `@Grove` checks out LF; an install made from a CRLF checkout is still
	# the same launcher.
	return path.read_bytes().replace(b"\r\n", b"\n")


def _pip_install() -> str:
	# An `@Operating System` that manages its own Python refuses a user install without
	# the override. The launcher is one stdlib file in the user site.
	marker = Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED"
	override = " --break-system-packages" if marker.is_file() else ""
	return f"pip install --user{override} ."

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
			f"pip uninstall py-cli, then {_pip_install()} from a `@Grove`",
		)
	if on_path is None:
		return _result(
			"launcher",
			status=_FAIL,
			detail=f"pycli is not on PATH; {_pip_install()} from a `@Grove`, "
			"and put Python's user scripts folder on PATH",
		)
	installed = next(
		(folder / _LAUNCHER_NAME for folder in folders if (folder / _LAUNCHER_NAME).is_file()),
		None,
	)
	own = root / _LAUNCHER_NAME
	if installed is None:
		return _result(
			"launcher", status=_WARN, detail=f"pycli at {on_path}, but no {_LAUNCHER_NAME} in a `site-packages` folder"
		)
	if own.is_file() and _launcher_text(installed) != _launcher_text(own):
		return _result(
			"launcher",
			status=_WARN,
			detail=f"installed {installed} differs from the {_LAUNCHER_NAME} of this `@Grove`; "
			f"{_pip_install()} to refresh it",
		)
	return _result("launcher", status=_OK, detail=f"pycli at {on_path}; launcher {installed}")


def _check_git(root: Path) -> dict:
	if not (root / ".git").exists():
		return _result(
			"git",
			status=_FAIL,
			detail="not a git repository; a `@Grove` is planted by `@Create a Grove` or cloned from its remote, "
			"and brings its history",
		)
	head = version_control_py_module.run_git_raw("rev-parse", "--verify", "-q", "HEAD", root=root)
	if head.returncode != 0:
		return _result(
			"git",
			status=_FAIL,
			detail="no commit yet; `@Version Control` needs a HEAD, which a planted or cloned `@Grove` has from its start",
		)
	version_control_branch = _version_control_branch(root)
	where = f" on {version_control_branch}" if version_control_branch else " on a detached HEAD"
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
				f"`@Heirloom - Channel` can be; work is made in a `@Grove` of your own (git switch {_MAIN_BRANCH} "
				f"for each `@Release` or git switch {_STAGING_BRANCH} for each `@Landing`, by `@The User`, once "
				"nothing made here is left to carry out)"
			)
	else:
		warnings = _lacking(root, needed=(_MAIN_BRANCH, _STAGING_BRANCH))
		if version_control_branch != _DEV_BRANCH:
			enter = (
				f"git switch {_DEV_BRANCH}"
				if _has_version_control_branch(root, version_control_branch=_DEV_BRANCH)
				else f"git switch -c {_DEV_BRANCH} {_STAGING_BRANCH}"
			)
			warnings.append(
				f"`@Grove` is{where}, not on the `@Dev Branch`, where Direct work is made ({enter})"
			)
	if warnings:
		return _result("git", status=_WARN, detail="; ".join(warnings))
	return _result("git", status=_OK, detail=f"HEAD {head.stdout.strip()[:12]}{where}")


def _has_version_control_branch(root: Path, *, version_control_branch: str) -> bool:
	found = version_control_py_module.run_git_raw("rev-parse", "--verify", "-q", f"refs/heads/{version_control_branch}", root=root)
	return found.returncode == 0


def _lacking(root: Path, *, needed: tuple[str, ...]) -> list[str]:
	# A clone has only the `@Version Control Branch` it was cloned onto, so each one it lacks
	# is named with the `@Command - Line` that makes it.
	missing = [version_control_branch for version_control_branch in needed if not _has_version_control_branch(root, version_control_branch=version_control_branch)]
	if not missing:
		return []
	remote = _REMOTE_NAME in version_control_py_module.run_git_raw("remote", root=root).stdout.split()
	warnings = []
	for version_control_branch in missing:
		# A missing `@Main Branch` or `@Staging Branch` is fetched from the `@Version Control - Remote`
		# where there is one. Without one, the two start at one commit, so either is made from the other.
		if remote:
			makes = f"git fetch {_REMOTE_NAME} {version_control_branch}:{version_control_branch}"
		elif version_control_branch == _STAGING_BRANCH:
			makes = f"git branch {_STAGING_BRANCH} {_MAIN_BRANCH}"
		elif _has_version_control_branch(root, version_control_branch=_STAGING_BRANCH):
			makes = f"git branch {_MAIN_BRANCH} {_STAGING_BRANCH}"
		else:
			makes = f"git branch -m <first branch> {_MAIN_BRANCH}"
		warnings.append(f"no {_VERSION_CONTROL_BRANCH_USES[version_control_branch]} ({makes})")
	return warnings


def _version_control_branch(root: Path) -> str | None:
	result = version_control_py_module.run_git_raw("symbolic-ref", "-q", "--short", "HEAD", root=root)
	if result.returncode != 0:
		return None
	return result.stdout.strip() or None


def _check_git_identity(root: Path) -> dict:
	missing = [
		key
		for key in _IDENTITY_KEYS
		if not version_control_py_module.run_git_raw("config", "--get", key, root=root).stdout.strip()
	]
	if missing:
		return _result(
			"git identity",
			status=_FAIL,
			detail=f"{' and '.join(missing)} unset, and every commit needs both; "
			"git config --global <key> <value> for each, with `@The User`'s own name and email",
		)
	return _result("git identity", status=_OK, detail=f"{' and '.join(_IDENTITY_KEYS)} are set")


def _check_venv(root: Path) -> dict:
	python = install_dependencies_py_module.venv_python(root)
	if python is None:
		return _result("venv", status=_FAIL, detail="no .venv; run install_dependencies_py_script")
	if not install_dependencies_py_module.venv_usable(root):
		return _result(
			"venv", status=_FAIL, detail=".venv Python will not start; run install_dependencies_py_script"
		)
	declarations = install_dependencies_py_module.collect_declarations(root)
	tokens = install_dependencies_py_module.requirement_tokens(declarations)
	lock = root / install_dependencies_py_module.LOCKFILE_NAME
	if not lock.is_file():
		return _result(
			"venv", status=_WARN, detail="no requirements.lock; run install_dependencies_py_script"
		)
	locked = install_dependencies_py_module.declared_tokens(
		lock.read_text(encoding="utf-8")
	)
	if locked != tokens:
		return _result(
			"venv",
			status=_WARN,
			detail="requirements.lock was resolved from a different declared set; "
			"run install_dependencies_py_script",
		)
	return _result("venv", status=_OK, detail=f".venv current with {len(tokens)} declared requirement(s)")


def _listed_code_files(root: Path) -> list[str]:
	result = version_control_py_module.run_git_raw(
		"ls-files", "--cached", "--others", "--exclude-standard", "-z",
		"--", py_bootstrap.CULTIVAR_INSTANCES,
		root=root,
	)
	if result.returncode != 0:
		raise RuntimeError((result.stderr or "git ls-files failed").strip())
	return [
		item
		for item in result.stdout.split("\0")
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
	if not (root / install_dependencies_py_module.NODE_PACKAGE_FILE_NAME).is_file():
		return _result(name, status=_WARN, detail="no package.json; run install_dependencies_py_script")
	npm = shutil.which("npm")
	if npm is None:
		return _result(
			name, status=_WARN, detail=f"npm is not on PATH, so nothing can say what node_modules/ holds; install it {_SYSTEM_CLEARS}"
		)
	result = subprocess.run(
		[npm, *_NPM_LS],
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		stdin=subprocess.DEVNULL,
	)
	if result.returncode == 0:
		return _result(name, status=_OK, detail="npm ls finds node_modules/ in line with package.json")
	try:
		problems = json.loads(result.stdout).get("problems") or []
	except json.JSONDecodeError:
		problems = []
	if not problems:
		return _result(
			name,
			status=_WARN,
			detail=f"npm ls exits {result.returncode} and names no problem; run install_dependencies_py_script",
		)
	more = f", and {len(problems) - 1} more" if len(problems) > 1 else ""
	return _result(name, status=_WARN, detail=f"npm ls finds {problems[0]}{more}; run install_dependencies_py_script")


def _extension_id() -> str | None:
	try:
		folder = Concept.parse(value=_EXTENSION_CONCEPT).to_folder_path()
	except RuntimeError:
		return None
	package = folder / "package.json"
	if not package.is_file():
		return None
	data = json.loads(package.read_text(encoding="utf-8"))
	return f"{data['publisher']}.{data['name']}"


def _editor_extensions() -> set[str] | None:
	# The `@IDE - CLI` answers only in a shell one of its windows reaches.
	line = ide_py_module.list_extensions_line()
	path = shutil.which(line[0])
	if path is None:
		return None
	try:
		result = subprocess.run(
			[path, *line[1:]],
			capture_output=True,
			text=True,
			stdin=subprocess.DEVNULL,
			timeout=_VERSION_SECONDS,
		)
	except (OSError, subprocess.TimeoutExpired):
		return None
	if result.returncode != 0:
		return None
	return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def _extension_clears(extension: str, *, own: str | None) -> str:
	# `@CoGrove IDE Extension` is packaged here, and no Marketplace holds it.
	if own is not None and extension.casefold() == own.casefold():
		return f"run {_EXTENSION_INSTALL}"
	return f"`{' '.join(ide_py_module.install_extension_line(extension))}`"


def _check_ide_extensions(root: Path) -> dict:
	name = "ide extensions"
	declared = install_dependencies_py_module.declared_ide_extensions(
		install_dependencies_py_module.collect_declarations(root)
	)
	if not declared:
		return _result(name, status=_OK, detail="nothing declared under `@Dependency - IDE Extensions`")
	command = ide_py_module.cli()
	listed = _editor_extensions()
	if listed is None:
		# Nothing tells a shell outside the `@IDE` from one inside it where the
		# `@IDE - CLI` is on no `PATH`, as on a Mac, so both are told the same.
		return _result(
			name,
			status=_WARN,
			detail=(
				f"`{command}` does not answer in this shell, so no extension could be asked for. Outside the "
				f"`@IDE` that is expected. Inside it, the `@Instance` of the `@IDE` says under Quirks what "
				f"puts `{command}` on PATH"
			),
		)
	installed = {extension.casefold() for extension in listed}
	own = _extension_id()
	missing = [
		f"{extension.name} ({', '.join(extension.cultivars)}): {_extension_clears(extension.name, own=own)}"
		for extension in declared
		if extension.name.casefold() not in installed
	]
	if missing:
		return _result(name, status=_WARN, detail=f"not in `{command}`: {'; '.join(missing)}")
	return _result(name, status=_OK, detail=", ".join(extension.name for extension in declared))


def _check_gh_login(root: Path) -> dict:
	name = "gh login"
	# Only a `@Grove` that lands on a `@Remote Repository` signs in to one. The `@Heirloom` is left as
	# cloned, and lands nothing.
	if _REMOTE_NAME not in version_control_py_module.run_git_raw("remote", root=root).stdout.split():
		return _result(name, status=_OK, detail="no `@Remote Repository`, so nothing signs in to one")
	if orchard_py_module.orchard_place(root=root)[0] == orchard_py_module.HEIRLOOM_GROVE:
		return _result(name, status=_OK, detail="`@Heirloom` lands nothing, so nothing signs in to its `@Remote Repository`")
	if not remote_repository_py_module.signed_in():
		return _result(
			name,
			status=_WARN,
			detail="gh auth status fails, so nothing lands or releases on the `@Remote Repository`; "
			f"{remote_repository_py_module.LOGIN_LINE}",
		)
	return _result(name, status=_OK, detail="gh auth status passes")


def _declared_connectors(root: Path) -> dict[str, list[str]]:
	# Names compare without case, and the first spelling read is the one reported.
	names: dict[str, str] = {}
	cultivars: dict[str, list[str]] = {}
	for cultivar, path in install_dependencies_py_module.dependency_files(root):
		document = mdai_file_py_module.MdaiFile.from_path(path)
		mdai_body_section = document.get_mdai_heading(_CONNECTORS_MDAI_BODY_SECTION, required=False)
		if mdai_body_section is None:
			continue
		for child in mdai_body_section.mdai_headings:
			connector = child.mdai_heading.strip()
			key = connector.casefold()
			names.setdefault(key, connector)
			cultivars.setdefault(key, []).append(cultivar)
	return {names[key]: cultivars[key] for key in sorted(names)}


def _check_connectors(root: Path) -> dict:
	name = "connectors"
	declared = _declared_connectors(root)
	if not declared:
		return _result(name, status=_OK, detail="nothing declared under `@Dependency - Connectors`")
	where = coding_agent_harness_py_module.connectors_address()
	on = coding_agent_harness_py_module.connectors_on()
	if on is None:
		return _result(
			name,
			status=_WARN,
			detail="the `@Coding Agent Harness` cannot be asked which connectors are on, so these go unchecked: "
			f"{', '.join(declared)}; each is turned on at {where}",
		)
	turned_on = {connector.casefold() for connector in on}
	missing = [
		f"{connector} ({', '.join(cultivars)})"
		for connector, cultivars in declared.items()
		if connector.casefold() not in turned_on
	]
	if missing:
		return _result(
			name,
			status=_WARN,
			detail=f"not turned on and connected: {'; '.join(missing)}; turn each on at {where}",
		)
	return _result(name, status=_OK, detail=", ".join(declared))


def _check_profile(root: Path) -> dict:
	path = user_profile_py_module.profile_path(root=root)
	if not path.is_file():
		return _result(
			"user profile",
			status=_WARN,
			detail=f"`@{path.stem}` is unfilled; `@Set Up a Grove` fills it",
		)
	editor = user_profile_py_module.editor(root=root)
	if editor is not None and not user_profile_py_module.works_in_ide(root=root):
		return _result(
			"user profile",
			status=_WARN,
			detail=(
				f"`@User Profile - Editor` holds {editor!r}; write "
				f"{user_profile_py_module.IDE_CONCEPT_REFERENCE} there, or leave it out "
				"where `@The User` works in a terminal"
			),
		)
	return _result("user profile", status=_OK, detail=str(path))


def _check_harness(environ: Mapping[str, str]) -> dict:
	if not coding_agent_harness_py_module.detected(environ):
		return _result("harness", status=_WARN, detail=coding_agent_harness_py_module.not_detected_warning())
	return _result("harness", status=_OK, detail=coding_agent_harness_py_module.instance_path().stem)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _guard(*, name: str, run: Callable[[], dict], status: str = _FAIL) -> dict:
	try:
		return run()
	except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
		return _result(name, status=status, detail=f"{type(exc).__name__}: {exc}")


def check(
	*,
	environ: Mapping[str, str] | None = None,
) -> dict:
	# The `@Grove` it runs in, and no other: the interpreter, the launcher,
	# and the harness it reads all belong to this one.
	root = py_bootstrap.GROVE_FOLDER_ROOT
	env: Mapping[str, str] = os.environ if environ is None else environ
	checks = [
		_guard(name="commands", run=lambda: _check_commands(root)),
		_guard(name="python venv", run=lambda: _check_python_venv(root)),
		_guard(name="launcher", run=lambda: _check_launcher(root)),
		_guard(name="git", run=lambda: _check_git(root)),
		_guard(name="git identity", run=lambda: _check_git_identity(root)),
		_guard(name="venv", run=lambda: _check_venv(root)),
		_guard(name="probe caches", run=lambda: _check_probe_caches(root)),
		_guard(name="node modules", run=lambda: _check_node_modules(root)),
		# An extension each person installs in their own editor never fails the `@Grove`.
		_guard(name="ide extensions", run=lambda: _check_ide_extensions(root), status=_WARN),
		_guard(name="gh login", run=lambda: _check_gh_login(root)),
		# A connector each person turns on for themselves never fails the `@Grove`.
		_guard(name="connectors", run=lambda: _check_connectors(root), status=_WARN),
		_guard(name="user profile", run=lambda: _check_profile(root)),
		_guard(name="harness", run=lambda: _check_harness(env)),
	]
	return {
		"ok": all(item["status"] != _FAIL for item in checks),
		"root": str(root),
		"checks": checks,
	}
