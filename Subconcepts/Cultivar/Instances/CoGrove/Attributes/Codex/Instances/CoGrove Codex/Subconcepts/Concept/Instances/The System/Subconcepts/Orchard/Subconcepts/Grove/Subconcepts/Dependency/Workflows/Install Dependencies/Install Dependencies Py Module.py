import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TextIO

import py_bootstrap

import dependency_py_module
import heading_hook_py_module
import py_lib_py_module
import orchard_py_module
import ts_module_py_module
import version_control_py_module


# No third-party imports. This runs before the packages it installs exist.

LOCKFILE_NAME = "requirements.lock"
NODE_PACKAGE_FILE_NAME = "package.json"
NODE_LOCKFILE_NAME = "package-lock.json"
_PYTHON_VERSION_FILE = ".python-version"
_NODE_VERSION_FILE = ".nvmrc"
_PYPROJECT = "pyproject.toml"
_IGNORE = "`@Install Dependencies - Provides a Heading Hook - Keeps Files Out of Version Control`"

_DECLARED_PREFIX = "# declared:"
_FLOOR_RE = re.compile(r">=[ \t]*(\d+(?:\.\d+)*)")
_PYTHON = "python"
# Each `@Command` whose floor `package.json` gives under `engines`.
_NODE = "node"
_NPM = "npm"
# Reject broken declarations before changing the environment. Pip and npm
# resolve the versions. These checks need to run even without either tool.
_PIP_RELEASE = r"v?(?:\d+!)?\d+(?:\.\d+)*"
_PIP_VERSION = (
	_PIP_RELEASE
	+ r"(?:[-._]?(?:a|b|c|rc|alpha|beta|pre|preview)[-._]?\d*)?"
	r"(?:-\d+|[-._]?(?:post|rev|r)[-._]?\d*)?(?:[-._]?dev[-._]?\d*)?"
)
_PIP_BOUND = re.compile(
	rf"(?:(?:<=|>=|<|>|~=){_PIP_VERSION}|!=(?:{_PIP_RELEASE}\.\*|{_PIP_VERSION}(?:\+[\w.-]+)?))",
	re.IGNORECASE,
)
_NPM_VERSION = r"v?(?:\d+|[xX*])(?:\.(?:\d+|[xX*])){0,2}(?:-[\w.-]+)?(?:\+[\w.-]+)?"
_NPM_BOUND = rf"(?:(?:[<>]=?|~>?|=|\^) ?)?{_NPM_VERSION}"
_NPM_RANGE = re.compile(rf"(?:{_NPM_VERSION} - {_NPM_VERSION}|{_NPM_BOUND}(?: {_NPM_BOUND})*)")
_NPM_OPTIONS = ["--include=dev", "--engine-strict", "--no-audit", "--no-fund"]


class InstallDependenciesError(RuntimeError):
	pass


class NeedsBasePython(Exception):
	# `@Install Dependencies Py Script` catches this and starts again under the
	# base interpreter.
	pass


@dataclass(frozen=True)
class _PackageDeclaration:
	name: str
	specifier: str
	path: str


@dataclass(frozen=True)
class _CommandDeclaration:
	name: str
	floor: tuple[int, ...]
	path: str


@dataclass(frozen=True)
class _IdeExtensionDeclaration:
	name: str
	path: str


@dataclass(frozen=True)
class _GitIgnoreDeclaration:
	concept: str
	path: Path
	lines: tuple[str, ...]
	keep_searchable: tuple[str, ...]


@dataclass
class Declarations:
	packages: list[_PackageDeclaration] = field(default_factory=list)
	npm_packages: list[_PackageDeclaration] = field(default_factory=list)
	git_ignores: list[_GitIgnoreDeclaration] = field(default_factory=list)
	commands: list[_CommandDeclaration] = field(default_factory=list)
	ide_extensions: list[_IdeExtensionDeclaration] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Names and ranges
# ---------------------------------------------------------------------------

def normalize_pip_name(name: str) -> str:
	return re.sub(r"[-_.]+", "-", name).lower()


def _split_requirement(requirement: str) -> tuple[str, str]:
	match = re.match(
		r"\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)",
		requirement,
	)
	if match is None:
		raise InstallDependenciesError(
			f"not a pip requirement: {requirement!r}"
		)
	name = match.group(1)
	specifier = "".join(requirement[match.end():].split())
	return name, specifier


def _clean_specifier(mdai_heading_body_text: str, *, path: str, package: str) -> str:
	specifier = "".join(mdai_heading_body_text.split())
	if not specifier:
		return ""
	if specifier.startswith("=="):
		raise InstallDependenciesError(
			f"{path} declares {package} as {specifier}, an exact version. "
			"Exact versions belong in requirements.lock; write a range."
		)
	if any(
		not _PIP_BOUND.fullmatch(bound) or (bound.startswith("~=") and "." not in bound)
		for bound in specifier.split(",")
	):
		raise InstallDependenciesError(
			f"{path} declares {package} with {specifier!r}, "
			"which is not a pip version range."
		)
	return specifier


def requirement_tokens(declarations: Declarations) -> list[str]:
	# Ranges ride along with the name. An `@Mdai Heading` whose `@Mdai Heading - Body`
	# changes `<7` to `<8` keeps the name `croniter`; a name-only `# declared:` line
	# would reuse a lock that `@Mdai Heading - Body` no longer allows.
	specifiers: dict[str, list[str]] = {}
	for package in declarations.packages:
		_add_specifier(specifiers, name=package.name, specifier=package.specifier)
	tokens: list[str] = []
	for name in sorted(specifiers):
		parts = specifiers[name]
		tokens.append(name + ",".join(parts) if parts else name)
	return tokens


def _add_specifier(specifiers: dict[str, list[str]], *, name: str, specifier: str) -> None:
	bucket = specifiers.setdefault(normalize_pip_name(name), [])
	if specifier and specifier not in bucket:
		bucket.append(specifier)


def describe_declarations(declarations: Declarations) -> str:
	parts: list[str] = []
	for package in declarations.packages:
		label = package.name + package.specifier if package.specifier else package.name
		parts.append(f"{label} ({package.path})")
	return ", ".join(parts)


# ---------------------------------------------------------------------------
# Reading declarations
# ---------------------------------------------------------------------------

def _refuse_unmoved_files(root: Path) -> None:
	# A sync can run this installer before the reader sees the update notes.
	# Look for surviving files by location alone, including untracked ones.
	cultivars = root / py_bootstrap.CULTIVAR_INSTANCES
	old = list(cultivars.glob("*/Attributes/Dependency/Instances/*/*.mdai"))
	old.extend(cultivars.glob("*/Attributes/Codex/Instances/*/Subconcepts/Concept/Instances/The System/"
		"Subconcepts/Orchard/Subconcepts/Grove/Subconcepts/*/**/Grove Dependency Instance.mdai"))
	if old:
		raise InstallDependenciesError(
			"Move the declarations in " + ", ".join(sorted(path.relative_to(root).as_posix() for path in old))
			+ ". Put each requirement under Depends On on the file that needs it, each ignore line under "
			"Keeps Files Out of Version Control on a shared file and each peer under Uses on the `@Promise Facet` of the `@Cultivar`. "
			"Remove the emptied files and run pycli install_what_arrived_py_script again. Nothing has been written."
		)


def collect_declarations(root: Path) -> Declarations:
	_refuse_unmoved_files(root)
	try:
		return dependency_py_module.read_declarations(
			root,
			before=[
				heading_hook_py_module.Hook(
					reference=dependency_py_module.DEPENDS_ON, respond=_requirements, on_error="fail",
				),
				heading_hook_py_module.Hook(
					reference=_IGNORE, respond=lambda answer, _: _ignore(answer, root=root), on_error="fail",
				),
			],
			combine=_combine,
		)
	except ValueError as exc:
		raise InstallDependenciesError(str(exc)) from exc


def _requirements(answer: dict, _) -> Declarations:
	declarations = Declarations()
	for item in dependency_py_module.requirements_in(answer):
		name, value, path = item.name, item.value, item.path
		if item.kind == "Python Packages":
			specifier = _clean_specifier(value, path=path, package=name)
			declarations.packages.append(_PackageDeclaration(name, specifier, path))
		elif item.kind == "Npm Packages":
			# A range such as >=1.2 <2 needs its space.
			specifier = " ".join(value.split())
			if specifier and any(not _NPM_RANGE.fullmatch(part.strip()) for part in specifier.split("||")):
				raise InstallDependenciesError(f"{path} declares {name} with an invalid npm range {specifier!r}")
			declarations.npm_packages.append(_PackageDeclaration(name, specifier, path))
		elif item.kind == "Commands":
			floor = _floor(value, path=path, command=name)
			declarations.commands.append(_CommandDeclaration(name, floor, path))
		elif item.kind == "IDE Extensions":
			declarations.ide_extensions.append(_IdeExtensionDeclaration(name, path))
	return declarations


def _ignore(answer: dict, *, root: Path) -> Declarations:
	path = answer["path"]
	section = dependency_py_module.section(answer, hook=_IGNORE)
	if py_lib_py_module.is_artifact_path(path):
		raise InstallDependenciesError(f"{path} is private. Declare ignore lines on a shared file.")
	children = section.mdai_headings
	if len(children) > 1 or any(child.level != 3 or child.mdai_heading.casefold() != "keep searchable" or child.mdai_headings for child in children):
		raise InstallDependenciesError(f"{path} allows only Keep Searchable under {section.mdai_heading}")
	return Declarations(git_ignores=[_GitIgnoreDeclaration(
		concept=answer["concept"],
		path=root / path,
		lines=_fenced_lines(section.mdai_heading_body_text_lines, path=path),
		keep_searchable=_fenced_lines(children[0].mdai_heading_body_text_lines, path=path) if children else (),
	)])


def _combine(groups: list[Declarations]) -> Declarations:
	declarations = Declarations()
	for group in groups:
		declarations.packages.extend(group.packages)
		declarations.npm_packages.extend(group.npm_packages)
		declarations.commands.extend(group.commands)
		declarations.ide_extensions.extend(group.ide_extensions)
		declarations.git_ignores.extend(group.git_ignores)
	return declarations


@dataclass(frozen=True)
class DeclaredIdeExtension:
	name: str
	paths: tuple[str, ...]


def declared_ide_extensions(declarations: Declarations) -> list[DeclaredIdeExtension]:
	# Reading commands and packages before installation must work without the editor.
	import ide_extension_management_py_module as extensions

	names: dict[str, str] = {}
	paths: dict[str, list[str]] = {}
	for extension in declarations.ide_extensions:
		try:
			key = extensions.extension_key(extension.name)
		except ValueError as exc:
			raise InstallDependenciesError(f"{extension.path}: {exc}") from exc
		names.setdefault(key, extension.name)
		paths.setdefault(key, []).append(extension.path)
	return [
		DeclaredIdeExtension(name=names[key], paths=tuple(dict.fromkeys(paths[key])))
		for key in sorted(names)
	]


def _floor(mdai_heading_body_text: str, *, path: str, command: str) -> tuple[int, ...]:
	text = "".join(mdai_heading_body_text.split())
	if not text:
		return ()
	match = _FLOOR_RE.fullmatch(text)
	if match is None:
		raise InstallDependenciesError(
			f"{path} declares {command} with {text!r}, "
			"which is not a lowest version; write one as `>=22.12`"
		)
	return tuple(int(piece) for piece in match.group(1).split("."))


@dataclass(frozen=True)
class DeclaredCommand:
	name: str
	floor: tuple[int, ...]
	paths: tuple[str, ...]


def declared_commands(declarations: Declarations) -> list[DeclaredCommand]:
	# More than one file may declare one `@Command`, and the highest floor holds.
	floors: dict[str, tuple[int, ...]] = {}
	paths: dict[str, list[str]] = {}
	for command in declarations.commands:
		floors[command.name] = max(floors.get(command.name, ()), command.floor)
		paths.setdefault(command.name, []).append(command.path)
	return [
		DeclaredCommand(name=name, floor=floors[name], paths=tuple(dict.fromkeys(paths[name])))
		for name in sorted(floors)
	]


def _floors(declarations: Declarations) -> dict[str, tuple[int, ...]]:
	return {command.name: command.floor for command in declared_commands(declarations) if command.floor}


def _dotted(floor: tuple[int, ...]) -> str:
	return ".".join(str(part) for part in floor)


def _fenced_lines(lines: tuple[str, ...], *, path: str) -> tuple[str, ...]:
	collected: list[str] = []
	in_fence = False
	for line in lines:
		if line.lstrip().startswith("```"):
			in_fence = not in_fence
			continue
		if in_fence and line.strip():
			collected.append(line)
	if in_fence or not collected:
		raise InstallDependenciesError(f"{path} needs a closed fence holding its ignore lines")
	return tuple(collected)


# ---------------------------------------------------------------------------
# Lockfile
# ---------------------------------------------------------------------------

def _declared_line(tokens: list[str]) -> str:
	return _DECLARED_PREFIX + " " + " ".join(tokens)


def declared_tokens(text: str) -> list[str] | None:
	for line in text.splitlines():
		stripped = line.strip()
		if stripped.startswith(_DECLARED_PREFIX):
			rest = stripped[len(_DECLARED_PREFIX):].strip()
			return rest.split() if rest else []
		if stripped.startswith("#") or not stripped:
			continue
		return None
	return None


def _committed(source: py_lib_py_module.CommittedFiles, *, name: str) -> str:
	try:
		return source.read_text(source.root / name)
	except FileNotFoundError as exc:
		raise InstallDependenciesError(f"{name}, which is missing at {source.commit[:12]}") from exc


def _python_pins(text: str, *, declarations: Declarations) -> dict[str, str]:
	if declared_tokens(text) != requirement_tokens(declarations):
		raise InstallDependenciesError(
			f"{LOCKFILE_NAME}, which was resolved from another declared set. "
			f"Required here: {describe_declarations(declarations)}"
		)
	pins = _pinned_versions(text)
	missing = {normalize_pip_name(item.name) for item in declarations.packages} - pins.keys()
	if missing:
		raise InstallDependenciesError(
			f"{', '.join(sorted(missing))} missing from {LOCKFILE_NAME}. Required here: {describe_declarations(declarations)}"
		)
	return pins


def python_versions(commit: str) -> dict[str, str]:
	text = version_control_py_module.file_bytes_at(LOCKFILE_NAME, commit=commit).decode("utf-8")
	return _pinned_versions(text)


def _pinned_versions(text: str) -> dict[str, str]:
	pins = {}
	for line in text.splitlines():
		line = line.strip()
		if not line or line.startswith("#"):
			continue
		name, separator, version = line.partition("==")
		if not separator or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name) or not re.fullmatch(
			rf"{_PIP_VERSION}(?:\+[\w.-]+)?", version, re.IGNORECASE
		):
			raise InstallDependenciesError(f"{LOCKFILE_NAME} needs one exact version per line, found {line!r}")
		key = normalize_pip_name(name)
		if key in pins:
			raise InstallDependenciesError(f"{LOCKFILE_NAME} names {name} twice")
		pins[key] = version
	return pins


def _cultivar_name(root: Path) -> str | None:
	path = root / "pyproject.toml"
	if not path.is_file():
		return None
	data = tomllib.loads(path.read_text(encoding="utf-8"))
	name = (data.get("project") or {}).get("name")
	return name if isinstance(name, str) else None


def _write_lock(root: Path, *, tokens: list[str], freeze: str) -> None:
	# `pip freeze` from the `@Grove` `@Folder - Root` also lists this package's egg-info
	# (`py-cli`). That name is not installed in the venv, and a later
	# `pip install -r` would try to download it.
	own = _cultivar_name(root)
	own_norm = normalize_pip_name(own) if own else None
	lines = [_declared_line(tokens)]
	for line in freeze.splitlines():
		stripped = line.strip()
		if not stripped or stripped.startswith("#") or stripped.startswith("-e"):
			continue
		name, _specifier = _split_requirement(stripped)
		if own_norm is not None and normalize_pip_name(name) == own_norm:
			continue
		lines.append(stripped)
	(root / LOCKFILE_NAME).write_text(
		"\n".join(lines) + "\n",
		encoding="utf-8",
		newline="\n",
	)


# ---------------------------------------------------------------------------
# Virtualenv
# ---------------------------------------------------------------------------

def venv_python(root: Path) -> Path | None:
	# Same path as `py_entry.py`.
	candidate = root / ".venv/bin/python"
	return candidate if candidate.is_file() else None


def _cfg_value(root: Path, *, key: str) -> str | None:
	cfg = root / ".venv/pyvenv.cfg"
	if not cfg.is_file():
		return None
	prefix = key + " = "
	for line in cfg.read_text(encoding="utf-8").splitlines():
		if line.startswith(prefix):
			return line[len(prefix):].strip()
	return None


def base_python(root: Path) -> Path | None:
	venv = (root / ".venv").resolve()
	executable = _cfg_value(root, key="executable")
	if executable:
		candidate = Path(executable)
		if candidate.is_file() and not _inside(candidate, venv=venv):
			return candidate
	home = _cfg_value(root, key="home")
	if not home:
		return None
	for name in ("python3", "python"):
		candidate = Path(home) / name
		if candidate.is_file() and not _inside(candidate, venv=venv):
			return candidate
	return None


def _inside(path: Path, *, venv: Path) -> bool:
	resolved = path.resolve()
	return resolved == venv or resolved.is_relative_to(venv)


def _running_in_venv(root: Path) -> bool:
	return _inside(Path(sys.prefix), venv=(root / ".venv").resolve())


def venv_usable(root: Path) -> bool:
	python = venv_python(root)
	if python is None:
		return False
	home = _cfg_value(root, key="home")
	if home is not None and not Path(home).exists():
		return False
	result = subprocess.run(
		[str(python), "-I", "-c", "import sys"],
		capture_output=True,
		text=True,
	)
	return result.returncode == 0


def rerun_with_base_python(
	file: Path, *, root: Path | None = None
) -> int:
	root = _root(root)
	base = base_python(root)
	if base is None:
		raise InstallDependenciesError(
			"the install has to rebuild .venv from a Python outside it, "
			"and pyvenv.cfg does not name one that exists"
		)
	completed = subprocess.run([str(base), str(file), *sys.argv[1:]])
	return completed.returncode


def _create_venv(root: Path) -> Path:
	if _running_in_venv(root):
		raise InstallDependenciesError(
			"refusing to rebuild .venv from the interpreter inside it"
		)
	venv = root / ".venv"
	print("Creating .venv", file=sys.stderr)
	result = subprocess.run(
		[sys.executable, "-m", "venv", str(venv)],
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
	)
	if result.returncode != 0:
		detail = (result.stderr or result.stdout or "python -m venv failed").strip()
		raise InstallDependenciesError(detail)
	python = venv_python(root)
	if python is None:
		raise InstallDependenciesError("venv created but its Python is missing")
	return python


def _pip_env(root: Path) -> dict[str, str]:
	# PIP_USER=1 makes pip refuse a venv install. Drop it for this call.
	env = dict(os.environ)
	env.pop("PIP_USER", None)
	env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
	env["PYTHONUTF8"] = "1"
	env["VIRTUAL_ENV"] = str((root / ".venv").resolve())
	return env


def _run_pip(
	python: Path, *, args: list[str], root: Path, quiet: bool = False
) -> subprocess.CompletedProcess[str]:
	if not quiet:
		print("pip " + " ".join(args), file=sys.stderr)
	result = subprocess.run(
		[str(python), "-I", "-m", "pip", *args],
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		env=_pip_env(root),
	)
	if quiet:
		return result
	if result.stdout:
		print(result.stdout, file=sys.stderr, end="")
		if not result.stdout.endswith("\n"):
			print(file=sys.stderr)
	if result.stderr:
		print(result.stderr, file=sys.stderr, end="")
		if not result.stderr.endswith("\n"):
			print(file=sys.stderr)
	return result


def _pip_failed(result: subprocess.CompletedProcess[str], *, declarations: Declarations) -> str:
	detail = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
	if len(detail) > 8000:
		detail = detail[-8000:]
	who = describe_declarations(declarations)
	return f"pip install failed.\n{detail}\nDeclared by: {who}"


def _distribution_versions(python: Path) -> dict[str, str]:
	# Ask the target Python in isolation. Import names need not be distribution
	# names, and importing a package could run its code.
	result = subprocess.run(
		[str(python), "-I", "-c", (
			"import importlib.metadata, json; "
			"print(json.dumps({d.name: d.version for d in importlib.metadata.distributions() if d.name}))"
		)],
		capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=20,
	)
	if result.returncode:
		raise InstallDependenciesError((result.stderr or f"{python} exited {result.returncode}").strip())
	return {
		normalize_pip_name(name): version
		for name, version in json.loads(result.stdout).items()
	}


def _python_problem(root: Path, *, pins: dict[str, str], declarations: Declarations) -> str | None:
	python = venv_python(root)
	if python is None or not venv_usable(root):
		reason = "no .venv" if python is None else ".venv Python will not start"
		required = ", ".join(
			f"{item.name}=={pins[normalize_pip_name(item.name)]} ({item.path})" for item in declarations.packages
		)
		return f"{reason}. Required here: {required}" if required else reason
	present = _distribution_versions(python)
	# A new virtual environment supplies pip. Any other extra could hide an
	# indirect requirement that the author left out of requirements.lock.
	problems = []
	for name in sorted(pins.keys() | (present.keys() - {"pip"})):
		if name not in present:
			problem = f"missing from .venv, locked at {pins[name]}"
		elif name not in pins:
			problem = f"installed at {present[name]}, missing from {LOCKFILE_NAME}"
		elif present[name] != pins[name]:
			problem = f"installed at {present[name]}, locked at {pins[name]}"
		else:
			continue
		files = [item.path for item in declarations.packages if normalize_pip_name(item.name) == name]
		problems.append(f"{name} {problem}" + (f" ({', '.join(dict.fromkeys(files))})" if files else ""))
	if problems:
		return ", ".join(problems)
	# The names and versions agree. Ask pip about the ranges and the
	# requirements of the packages themselves without fetching anything.
	return _pip_problem(root, python=python, pins=pins, declarations=declarations)


def _pip_problem(root: Path, *, python: Path, pins: dict[str, str], declarations: Declarations) -> str | None:
	tokens = requirement_tokens(declarations)
	if tokens:
		check = _run_pip(
			python, root=root, quiet=True,
			args=["install", "--dry-run", "--no-index", "--no-deps", "--quiet", *tokens, *_exact(pins)],
		)
		if check.returncode:
			return _pip_failed(check, declarations=declarations)
	check = _run_pip(python, root=root, quiet=True, args=["check"])
	if check.returncode:
		return f"pip check failed for {LOCKFILE_NAME}: {(check.stdout + check.stderr).strip()}"
	return None


def _exact(pins: dict[str, str]) -> list[str]:
	return [f"{name}=={version}" for name, version in pins.items()]


def _install_python(root: Path, *, pins: dict[str, str], declarations: Declarations) -> None:
	python = _create_venv(root)
	if pins:
		result = _run_pip(
			python, args=["install", "--require-virtualenv", "--no-deps", *_exact(pins)], root=root,
		)
		if result.returncode:
			raise InstallDependenciesError(_pip_failed(result, declarations=declarations))
	if problem := _python_problem(root, pins=pins, declarations=declarations):
		raise InstallDependenciesError(problem)


# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------

def _install_launcher(source: py_lib_py_module.CommittedFiles) -> None:
	# A timer or service can start while this install runs, long after the
	# call that set it up has gone. Replace the whole file in one step.
	launcher = source.root / ".venv/bin/pycli_launcher.py"
	data = source.read_text(source.root / launcher.name).encode("utf-8")
	if not launcher.is_symlink() and launcher.is_file() and launcher.read_bytes() == data:
		return
	with TemporaryDirectory(dir=launcher.parent) as staging:
		copy = Path(staging) / launcher.name
		copy.write_bytes(data)
		copy.replace(launcher)


def _resolution_needed(packages: str, *, detail: str, declarations: Declarations) -> str:
	if packages == _NPM:
		detail = _node_detail(detail, declarations=declarations)
	return f"{detail}. Have the author run pycli install_dependencies_py_script --resolve {packages} and commit the choices."


def _node_detail(detail: str, *, declarations: Declarations, pins: dict | None = None) -> str:
	files = [item for item in declarations.npm_packages if item.name in detail]
	if not files:
		files = declarations.npm_packages
	versions = {path.removeprefix("node_modules/"): item["version"] for path, item in (pins or {}).items()}
	who = ", ".join(f"{item.name}@{versions.get(item.name, item.specifier or '*')} ({item.path})" for item in files)
	return f"{detail}. Required here: {who}" if who else detail


def verify_packages(root: Path, *, packages: str, declarations: Declarations) -> None:
	source = py_lib_py_module.CommittedFiles(root=root)
	if packages == _PYTHON:
		try:
			pins = _python_pins(_committed(source, name=LOCKFILE_NAME), declarations=declarations)
		except InstallDependenciesError as exc:
			raise InstallDependenciesError(_resolution_needed(packages, detail=str(exc), declarations=declarations)) from exc
		problem = _python_problem(root, pins=pins, declarations=declarations)
	elif packages == _NPM:
		with TemporaryDirectory() as directory:
			folder = Path(directory)
			try:
				pins = _node_pins(folder, source=source, declarations=declarations)
			except InstallDependenciesError as exc:
				raise InstallDependenciesError(_resolution_needed(packages, detail=str(exc), declarations=declarations)) from exc
			problem = _installed_node_problem(root, folder=folder, pins=pins)
			if problem:
				problem = _node_detail(problem, declarations=declarations, pins=pins)
	else:
		raise ValueError(f"Expected python or npm, got {packages!r}")
	if problem:
		raise InstallDependenciesError(problem)


# ---------------------------------------------------------------------------
# One installation in the working folder
# ---------------------------------------------------------------------------

_CHANGE_SECONDS = 30
_CHANGING = "The packages in this folder are changing. Try again after installation."


def _package_lock(root: Path, *, name: str) -> TextIO:
	cache = root / ".cache"
	cache.mkdir(parents=True, exist_ok=True)
	return (cache / name).open("a")


@contextmanager
def using_packages(root: Path | None = None, *, packages: str) -> Iterator[Callable[[], bool]]:
	root = py_bootstrap.GROVE_FOLDER_ROOT if root is None else root
	# Keep the installation still from the first comparison through the last
	# import. A service needs to know when to finish and let the writer in.
	with _package_lock(root, name="packages-changing") as notice, _package_lock(root, name="packages-in-use") as users:
		def changing() -> bool:
			try:
				fcntl.flock(notice, fcntl.LOCK_SH | fcntl.LOCK_NB)
			except BlockingIOError:
				return True
			fcntl.flock(notice, fcntl.LOCK_UN)
			return False

		try:
			fcntl.flock(users, fcntl.LOCK_SH | fcntl.LOCK_NB)
		except BlockingIOError:
			raise InstallDependenciesError(_CHANGING) from None
		if changing():
			raise InstallDependenciesError(_CHANGING)
		try:
			verify_packages(root, packages=packages, declarations=collect_declarations(root))
		except InstallDependenciesError as exc:
			raise InstallDependenciesError(f"{exc}. Run pycli install_dependencies_py_script.") from exc
		yield changing


@contextmanager
def changing_packages(root: Path) -> Iterator[None]:
	# Announce first so a steady stream of new calls cannot hold up the
	# change. Closing either file releases its lock, even on a failed install.
	with _package_lock(root, name="packages-changing") as notice, _package_lock(root, name="packages-in-use") as users:
		until = time.monotonic() + _CHANGE_SECONDS
		for lock in (notice, users):
			while True:
				try:
					fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
					break
				except BlockingIOError:
					if time.monotonic() >= until:
						raise InstallDependenciesError(
							"Packages are still in use. Let the running calls finish and try again."
						) from None
					time.sleep(0.05)
		yield


@contextmanager
def _replacing(path: Path, *, folder: Path) -> Iterator[None]:
	# venv launchers keep absolute paths. Build at the final name and put
	# the previous installation back if either package manager refuses.
	previous = folder / ("previous-" + path.name)
	if path.exists() or path.is_symlink():
		path.rename(previous)
	try:
		yield
	except BaseException:
		if path.exists() or path.is_symlink():
			path.rename(folder / ("failed-" + path.name))
		if previous.exists() or previous.is_symlink():
			previous.rename(path)
		raise


def install(root: Path | None = None) -> dict:
	root = _root(root)
	with heading_hook_py_module.one_scan():
		declarations = collect_declarations(root)
	ranges = npm_ranges(declarations)
	extension_ids = [item.name for item in declared_ide_extensions(declarations)]
	_refuse_unfenced_keep_searchable(root, declarations=declarations)
	floors = _floors(declarations)
	heirloom = _in_heirloom(root)
	source = py_lib_py_module.CommittedFiles(root=root)
	problems = []
	if heirloom:
		problems.extend(
			f"{name}, which the declarations change"
			for name in [
				*_stale_ignore_files(root, declarations=declarations),
				*_stale_version_files(root, floors=floors, source=source),
			]
		)
	with TemporaryDirectory(dir=root / ".cache" if (root / ".cache").is_dir() else root) as directory:
		folder = Path(directory)
		try:
			python_pins = _python_pins(_committed(source, name=LOCKFILE_NAME), declarations=declarations)
		except InstallDependenciesError as exc:
			problems.append(_resolution_needed(_PYTHON, detail=str(exc), declarations=declarations))
		try:
			node_pins = _node_pins(folder, source=source, declarations=declarations)
		except InstallDependenciesError as exc:
			problems.append(_resolution_needed(_NPM, detail=str(exc), declarations=declarations))
		if problems:
			raise InstallDependenciesError(" ".join(problems) + " The install has written nothing.")
		rebuild = _python_problem(root, pins=python_pins, declarations=declarations)
		if rebuild and _running_in_venv(root):
			raise NeedsBasePython()
		version_files_written = [] if heirloom else _write_version_files(root, floors=floors, source=source)
		ignore_files_written = [] if heirloom else _write_ignore_files(root, declarations=declarations)
		recommended_extensions_written = _recommend(root, extension_ids=extension_ids, tracked=source.paths) is not None
		ts_module_py_module.write_tsconfig_paths(root, paths=source.paths)
		update_node = _installed_node_problem(root, folder=folder, pins=node_pins)
		if update_node:
			_run_npm(folder, args=["ci", *_NPM_OPTIONS])
			if problem := _node_problem(folder, pins=node_pins):
				raise InstallDependenciesError(_node_detail(problem, declarations=declarations, pins=node_pins))
		elif _engines(floors):
			# ls checks the packages, but only the installer enforces engines.
			_run_npm(folder, args=["ci", "--dry-run", "--offline", "--ignore-scripts", *_NPM_OPTIONS])
		with ExitStack() as replacing:
			if rebuild or update_node:
				replacing.enter_context(changing_packages(root))
			if rebuild:
				replacing.enter_context(_replacing(root / ".venv", folder=folder))
				_install_python(root, pins=python_pins, declarations=declarations)
			_install_launcher(source)
			if update_node:
				replacing.enter_context(_replacing(root / "node_modules", folder=folder))
				(folder / "node_modules").mkdir(exist_ok=True)
				(folder / "node_modules").rename(root / "node_modules")
	return {
		"mode": "lock",
		"lockfile": LOCKFILE_NAME,
		"venv": ".venv",
		"declared": requirement_tokens(declarations),
		"ignore_files_written": ignore_files_written,
		"version_files_written": version_files_written,
		"recommended_extensions_written": recommended_extensions_written,
		"npm_declared": ranges,
		"package_json_written": False,
	}


# ---------------------------------------------------------------------------
# Choosing package versions
# ---------------------------------------------------------------------------

def _saved_shared_files(root: Path) -> dict[str, bytes]:
	files = {}
	for path in version_control_py_module.listed_paths(under=py_bootstrap.CULTIVAR_INSTANCES, root=root):
		if not path.endswith(".mdai") or py_lib_py_module.is_artifact_path(path):
			continue
		file = root / path
		if file.is_symlink():
			raise InstallDependenciesError(f"Cannot resolve from a symbolic link: {path}")
		if file.is_file():
			files[path] = file.read_bytes()
	return files


def _resolve_python(folder: Path, *, declarations: Declarations) -> None:
	tokens = requirement_tokens(declarations)
	python = _create_venv(folder)
	if tokens:
		result = _run_pip(python, args=["install", "--require-virtualenv", *tokens], root=folder)
		if result.returncode:
			raise InstallDependenciesError(_pip_failed(result, declarations=declarations))
	freeze = _run_pip(python, args=["freeze"], root=folder)
	if freeze.returncode:
		raise InstallDependenciesError(_pip_failed(freeze, declarations=declarations))
	_write_lock(folder, tokens=tokens, freeze=freeze.stdout)
	pins = _python_pins((folder / LOCKFILE_NAME).read_text(encoding="utf-8"), declarations=declarations)
	if problem := _python_problem(folder, pins=pins, declarations=declarations):
		raise InstallDependenciesError(problem)


def _protect_drafts(source: py_lib_py_module.CommittedFiles, *, names: list[str]) -> None:
	for name in names:
		path = source.root / name
		held = source.read_text(path).encode("utf-8") if name in source.paths else None
		if path.is_symlink() or path.is_dir() or (path.read_bytes() if path.is_file() else None) != held:
			raise InstallDependenciesError(f"{name} has uncommitted changes. Writing it would replace them.")


def resolve(root: Path | None = None, *, packages: str) -> dict:
	root = _root(root)
	if packages not in (_PYTHON, _NPM, "both"):
		raise InstallDependenciesError("Choose --resolve python, npm or both")
	if _in_heirloom(root):
		raise InstallDependenciesError("Resolve in the author’s `@Grove`. An `@Heirloom` takes the committed versions.")
	source = py_lib_py_module.CommittedFiles(root=root)
	names = []
	if packages != _NPM:
		names.append(LOCKFILE_NAME)
	if packages != _PYTHON:
		names.extend([NODE_PACKAGE_FILE_NAME, NODE_LOCKFILE_NAME])
	_protect_drafts(source, names=names)
	with heading_hook_py_module.one_scan(shared_files=_saved_shared_files(root)):
		declarations = collect_declarations(root)
	with TemporaryDirectory(dir=root / ".cache" if (root / ".cache").is_dir() else root) as directory:
		folder = Path(directory)
		if LOCKFILE_NAME in names:
			_resolve_python(folder, declarations=declarations)
		if NODE_LOCKFILE_NAME in names:
			_write_package_json(folder, text=_package_json_text(npm_ranges(declarations), floors=_floors(declarations)))
			if NODE_LOCKFILE_NAME in source.paths:
				(folder / NODE_LOCKFILE_NAME).write_text(_committed(source, name=NODE_LOCKFILE_NAME), encoding="utf-8")
			_run_npm(folder, args=["install", "--package-lock-only", "--ignore-scripts", *_NPM_OPTIONS])
			_read_node_lock(folder)
		# Resolution can take a while. Check for edits again before replacing
		# any file, and only write once both choices have succeeded.
		_protect_drafts(source, names=names)
		written = []
		for name in names:
			path = root / name
			if not path.is_file() or path.read_bytes() != (folder / name).read_bytes():
				(folder / name).replace(path)
				written.append(name)
	return {"mode": "resolve", "packages": packages, "files_written": written}


def _root(root: Path | None) -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT if root is None else root


# ---------------------------------------------------------------------------
# Ignore files
# ---------------------------------------------------------------------------

def _render_ignore_files(declarations: Declarations) -> dict[str, str]:
	# The two files are shared. Only the name of a shared `@Concept` goes in either.
	def source(heading: str) -> str:
		return f"pycli install_dependencies_py_script writes this file whole from {heading} on shared files."

	groups: dict[str, tuple[list[str], list[str]]] = {}
	for group in declarations.git_ignores:
		lines, searchable = groups.setdefault(group.concept, ([], []))
		lines.extend(group.lines)
		searchable.extend(group.keep_searchable)
	return version_control_py_module.ignore_files(
		[(concept, tuple(lines), tuple(keep)) for concept, (lines, keep) in groups.items()],
		ignored_source=source("Keeps Files Out of Version Control"),
		searchable_source=source("Keep Searchable"),
	)


def _stale_ignore_files(root: Path, *, declarations: Declarations) -> dict[str, str]:
	# Each ignore file whose lines differ from the declarations, with the text
	# the declarations give it.
	stale: dict[str, str] = {}
	for name, text in _render_ignore_files(declarations).items():
		path = root / name
		held = path.read_text(encoding="utf-8") if path.is_file() else ""
		if held.splitlines() != text.splitlines():
			stale[name] = text
	return stale


def _write_ignore_files(root: Path, *, declarations: Declarations) -> list[str]:
	stale = _stale_ignore_files(root, declarations=declarations)
	for name, text in stale.items():
		(root / name).write_text(text, encoding="utf-8", newline="\n")
	return list(stale)


def _refuse_unfenced_keep_searchable(root: Path, *, declarations: Declarations) -> None:
	# Only a path excluded from the history needs to be made searchable again.
	unfenced = [
		f"{_shown_path(git_ignore.path, root=root)} holds {line!r}"
		for git_ignore in declarations.git_ignores
		for line in git_ignore.keep_searchable
		if line not in git_ignore.lines
	]
	if unfenced:
		raise InstallDependenciesError(
			"Each line of a Keep Searchable is a line of the first fence under Keeps Files Out of Version Control, and "
			+ "; ".join(unfenced)
			+ " under Keep Searchable alone. Write each such line in that first fence as well, or cut it."
		)


def _shown_path(path: Path, *, root: Path) -> str:
	return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


# ---------------------------------------------------------------------------
# Version files
# ---------------------------------------------------------------------------

def _python_minimum(text: str) -> str:
	try:
		project = tomllib.loads(text).get("project")
	except tomllib.TOMLDecodeError as exc:
		raise InstallDependenciesError(f"Cannot read {_PYPROJECT}: {exc}") from exc
	if not isinstance(project, dict) or "requires-python" not in project:
		raise InstallDependenciesError(f"{_PYPROJECT} holds no requires-python line under [project]")
	value = project["requires-python"]
	match = _FLOOR_RE.fullmatch(value.strip()) if isinstance(value, str) else None
	if not match:
		raise InstallDependenciesError(
			f"{_PYPROJECT} needs one minimum such as '>=3.14' in project.requires-python. "
			"Review the requirement before replacing it."
		)
	return match[1]


def _replace_minimum(text: str, *, previous: str, floor: str) -> str:
	# The same minimum can appear in a comment, a string or another table.
	# Accept an edit only when TOML sees the change in project.requires-python.
	for match in _FLOOR_RE.finditer(text):
		if match[1] == previous:
			edited = text[:match.start(1)] + floor + text[match.end(1):]
			if _python_minimum(edited) == floor:
				return edited
	raise InstallDependenciesError(f"Cannot locate the minimum in {_PYPROJECT} project.requires-python")


def _stale_version_files(
	root: Path, *, floors: dict[str, tuple[int, ...]], source: py_lib_py_module.CommittedFiles | None = None,
) -> dict[str, str]:
	stale: dict[str, str] = {}

	def whole(name: str, *, floor: str) -> None:
		path = root / name
		if not path.is_file() or path.read_text(encoding="utf-8") != floor + "\n":
			stale[name] = floor + "\n"

	if _PYTHON in floors:
		floor = _dotted(floors[_PYTHON])
		whole(_PYTHON_VERSION_FILE, floor=floor)
		path = root / _PYPROJECT
		if path.is_symlink():
			raise InstallDependenciesError(f"Cannot write the Python minimum through a symbolic link: {_PYPROJECT}")
		try:
			if source is not None:
				held = _committed(source, name=_PYPROJECT)
			else:
				held = path.read_text(encoding="utf-8", newline="") if path.is_file() else ""
		except UnicodeDecodeError as exc:
			raise InstallDependenciesError(f"Cannot read {_PYPROJECT} as UTF-8: {exc}") from exc
		previous = _python_minimum(held)
		if previous != floor:
			edited = _replace_minimum(held, previous=previous, floor=floor)
			if not path.is_file() or path.read_bytes() != edited.encode("utf-8"):
				stale[_PYPROJECT] = edited
	if _NODE in floors:
		whole(_NODE_VERSION_FILE, floor=_dotted(floors[_NODE]))
	return stale


def _write_version_files(
	root: Path, *, floors: dict[str, tuple[int, ...]], source: py_lib_py_module.CommittedFiles | None = None,
) -> list[str]:
	stale = _stale_version_files(root, floors=floors, source=source)
	if source is not None and _PYPROJECT in stale:
		_protect_drafts(source, names=[_PYPROJECT])
	for name, text in stale.items():
		(root / name).write_text(text, encoding="utf-8", newline="\n")
	return list(stale)


# ---------------------------------------------------------------------------
# Recommended extensions
# ---------------------------------------------------------------------------

def _recommend(root: Path, *, extension_ids: list[str], tracked: tuple[str, ...] = ()) -> str | None:
	import ide_extension_management_py_module as extensions
	import ide_py_module

	try:
		if tracked and ide_py_module.recommended_extensions_path() in tracked:
			return None
		return extensions.recommend(root, extension_ids=extension_ids)
	except ide_py_module.IdeError as exc:
		raise InstallDependenciesError(str(exc)) from exc


# ---------------------------------------------------------------------------
# Node packages
# ---------------------------------------------------------------------------

# The name is fixed, so the lockfile npm writes is the same in a `@Folder` of
# any name.
_PACKAGE_JSON_HEAD = {"name": "grove", "private": True, "type": "module"}
_ANY_VERSION = "*"
def npm_ranges(declarations: Declarations) -> dict[str, str]:
	given: dict[str, list[_PackageDeclaration]] = {}
	for package in declarations.npm_packages:
		given.setdefault(package.name, []).append(package)
	ranges: dict[str, str] = {}
	conflicts: list[str] = []
	for name in sorted(given):
		held = {package.specifier or _ANY_VERSION for package in given[name]}
		if len(held) == 1:
			(ranges[name],) = held
			continue
		conflicts.append(
			f"{name} is given "
			+ " and ".join(f"{package.specifier or _ANY_VERSION} by {package.path}" for package in given[name])
		)
	if conflicts:
		raise InstallDependenciesError(
			"Each npm package takes one range, and "
			+ "; ".join(conflicts)
			+ ". Give each one range in every file that declares it."
		)
	return ranges


def _engines(floors: dict[str, tuple[int, ...]]) -> dict[str, str]:
	return {name: ">=" + _dotted(floors[name]) for name in (_NODE, _NPM) if name in floors}


def _package_json_text(ranges: dict[str, str], *, floors: dict[str, tuple[int, ...]]) -> str:
	# The way npm writes it: npm writes the lockfile with the indent and line
	# ending it finds here.
	package = dict(_PACKAGE_JSON_HEAD)
	engines = _engines(floors)
	if engines:
		package["engines"] = engines
	package["devDependencies"] = ranges
	return json.dumps(package, indent=2, ensure_ascii=False) + "\n"


def _package_json_stale(root: Path, *, text: str) -> bool:
	path = root / NODE_PACKAGE_FILE_NAME
	return not path.is_file() or path.read_bytes() != text.encode("utf-8")


def _write_package_json(root: Path, *, text: str) -> bool:
	if not _package_json_stale(root, text=text):
		return False
	(root / NODE_PACKAGE_FILE_NAME).write_bytes(text.encode("utf-8"))
	return True


def _npm() -> str:
	npm = shutil.which("npm")
	if npm is None:
		raise InstallDependenciesError("npm is not on PATH; install Node.js")
	return npm


def _npm_tree(folder: Path, *, locked: bool) -> dict:
	args = ["ls", "--all", "--include=dev", "--json", "--package-lock-only" if locked else "--long"]
	result = subprocess.run(
		[_npm(), *args], cwd=str(folder), capture_output=True, text=True,
		encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
	)
	try:
		tree = json.loads(result.stdout)
	except json.JSONDecodeError:
		tree = None
	if not isinstance(tree, dict):
		raise InstallDependenciesError(f"npm ls exits {result.returncode}: {result.stderr.strip()[-500:] or 'no tree'}")
	issues = tree.get("problems") or []
	if issues:
		more = f", and {len(issues) - 1} more" if len(issues) > 1 else ""
		raise InstallDependenciesError(f"npm ls finds {issues[0].replace(str(folder) + '/', '')}{more}")
	if result.returncode:
		raise InstallDependenciesError(f"npm ls exits {result.returncode}: {result.stderr.strip()[-500:] or 'no details'}")
	return tree


def _node_pins(folder: Path, *, source: py_lib_py_module.CommittedFiles, declarations: Declarations) -> dict:
	manifest = _committed(source, name=NODE_PACKAGE_FILE_NAME)
	if manifest != _package_json_text(npm_ranges(declarations), floors=_floors(declarations)):
		raise InstallDependenciesError(f"{NODE_PACKAGE_FILE_NAME}, which the declarations change")
	lock = _committed(source, name=NODE_LOCKFILE_NAME)
	(folder / NODE_PACKAGE_FILE_NAME).write_text(manifest, encoding="utf-8")
	(folder / NODE_LOCKFILE_NAME).write_text(lock, encoding="utf-8")
	return _read_node_lock(folder)


def _read_node_lock(folder: Path) -> dict:
	manifest = json.loads((folder / NODE_PACKAGE_FILE_NAME).read_bytes())
	try:
		packages = json.loads((folder / NODE_LOCKFILE_NAME).read_bytes())["packages"]
		entry = packages[""]
		if any(entry.get(key, {}) != manifest.get(key, {}) for key in ("name", "devDependencies", "engines")):
			raise InstallDependenciesError(f"{NODE_LOCKFILE_NAME} was resolved from a different {NODE_PACKAGE_FILE_NAME}")
		del packages[""]
		if any(not isinstance(item, dict) or not item.get("version") for item in packages.values()):
			raise InstallDependenciesError(f"{NODE_LOCKFILE_NAME} needs a version for every package")
	except (KeyError, TypeError, AttributeError, ValueError) as exc:
		raise InstallDependenciesError(f"Could not read {NODE_LOCKFILE_NAME}: {exc}") from exc
	try:
		_npm_tree(folder, locked=True)
	except InstallDependenciesError as exc:
		raise InstallDependenciesError(
			f"{NODE_LOCKFILE_NAME}, which does not lock what {NODE_PACKAGE_FILE_NAME} asks for ({exc})"
		) from exc
	return packages


def _node_problem(folder: Path, *, pins: dict) -> str | None:
	# npm knows which optional packages apply here. The same name may have
	# several versions in different folders, so match by installation path.
	try:
		tree = _npm_tree(folder, locked=False)
	except InstallDependenciesError as exc:
		return str(exc)
	present = {}

	def visit(node: dict) -> None:
		for item in node.get("dependencies", {}).values():
			if item.get("version") and item.get("path"):
				present[Path(item["path"]).relative_to(folder).as_posix()] = item["version"]
			visit(item)

	visit(tree)
	problems = []
	for path in sorted(pins.keys() | present.keys()):
		if path not in pins:
			problems.append(f"{path} installed at {present[path]}, missing from {NODE_LOCKFILE_NAME}")
		elif path not in present:
			if not pins[path].get("optional"):
				problems.append(f"{path} missing, locked at {pins[path]['version']}")
		elif present[path] != pins[path]["version"]:
			problems.append(f"{path} installed at {present[path]}, locked at {pins[path]['version']}")
	return ", ".join(problems) or None


def _installed_node_problem(root: Path, *, folder: Path, pins: dict) -> str | None:
	installed = root / "node_modules"
	if not installed.is_dir():
		return "no node_modules/" if pins else None

	# A linked node_modules can look entirely extraneous to npm when a
	# tool writes its cache. Its hidden lock can also mask a changed version.
	# Give npm just the installed manifests in their actual arrangement.
	def skip(path: str, names: list[str]) -> list[str]:
		name = Path(path).name
		if name == "node_modules" or name.startswith("@"):
			return [item for item in names if item.startswith(".")]
		return [item for item in names if item not in (NODE_PACKAGE_FILE_NAME, "node_modules")]

	copy = shutil.copytree(installed, folder / "node_modules", symlinks=True, ignore=skip)
	try:
		return _node_problem(folder, pins=pins)
	finally:
		shutil.rmtree(copy)


def _run_npm(root: Path, *, args: list[str]) -> None:
	npm = _npm()
	command_line = " ".join(["npm", *args])
	print(f"{root.name}: {command_line}", file=sys.stderr)
	result = subprocess.run(
		[npm, *args],
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		stdin=subprocess.DEVNULL,
	)
	output = (result.stdout or "") + (result.stderr or "")
	if output and "--dry-run" not in args:
		print(output, file=sys.stderr, end="" if output.endswith("\n") else "\n")
	if result.returncode != 0:
		raise InstallDependenciesError(f"{command_line} failed: {output.strip()[-2000:]}")


# ---------------------------------------------------------------------------
# An `@Heirloom`
# ---------------------------------------------------------------------------

def _in_heirloom(root: Path) -> bool:
	try:
		place, _orchard = orchard_py_module.orchard_place(root=root)
	except RuntimeError:
		# An `@Heirloom` is a clone, so a folder with no repository is none.
		return False
	return place == orchard_py_module.HEIRLOOM_GROVE
