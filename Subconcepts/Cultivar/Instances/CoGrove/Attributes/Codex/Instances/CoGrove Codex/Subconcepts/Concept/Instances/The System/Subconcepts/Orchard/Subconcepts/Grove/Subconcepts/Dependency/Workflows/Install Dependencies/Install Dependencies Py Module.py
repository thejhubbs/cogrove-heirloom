import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap

import dependency_py_module
import heading_hook_py_module
import py_lib_py_module
import orchard_py_module
import sync_probe_caches_py_module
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
_FLOOR_RE = re.compile(r">=(\d+(?:\.\d+)*)")
_PYTHON = "python"
# Each `@Command` whose floor `package.json` gives under `engines`.
_NODE = "node"
_NPM = "npm"
_REQUIRES_PYTHON_RE = re.compile(r"^requires-python\s*=.*$", re.MULTILINE)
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
_NETWORK_MARKERS = (
	"Name or service not known",
	"Temporary failure in name resolution",
	"Network is unreachable",
	"getaddrinfo failed",
	"Max retries exceeded",
	"NewConnectionError",
	"Failed to establish a new connection",
	"Connection reset",
	"Connection aborted",
	"Read timed out",
	"timed out",
)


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
			"Keeps Files Out of Version Control on a shared file and each peer under Uses on the cultivar spec. "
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


def _lock_matches(root: Path, *, tokens: list[str]) -> bool:
	lock = root / LOCKFILE_NAME
	if not lock.is_file():
		return False
	return declared_tokens(lock.read_text(encoding="utf-8")) == tokens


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
		[str(python), "-c", "import sys"],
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


def _delete_venv(root: Path) -> None:
	venv = root / ".venv"
	if venv.exists():
		shutil.rmtree(venv)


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
	python: Path, *, args: list[str], root: Path
) -> subprocess.CompletedProcess[str]:
	print("pip " + " ".join(args), file=sys.stderr)
	result = subprocess.run(
		[str(python), "-m", "pip", *args],
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		env=_pip_env(root),
	)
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
	detail = ((result.stderr or "") + "\n" + (result.stdout or "")).strip()
	if len(detail) > 8000:
		detail = detail[-8000:]
	who = describe_declarations(declarations)
	return f"pip install failed.\n{detail}\nDeclared by: {who}"


def _is_network_failure(result: subprocess.CompletedProcess[str]) -> bool:
	output = (result.stderr or "") + (result.stdout or "")
	return any(marker in output for marker in _NETWORK_MARKERS)


# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------

def _install_launcher(root: Path) -> None:
	# A timer or service can start while this install runs, long after the
	# call that set it up has gone. Replace the whole file in one step.
	launcher = root / ".venv/bin/pycli_launcher.py"
	source = py_lib_py_module.CommittedFiles(root=root)
	data = source.read_text(root / launcher.name).encode("utf-8")
	if not launcher.is_symlink() and launcher.is_file() and launcher.read_bytes() == data:
		return
	with TemporaryDirectory(dir=launcher.parent) as staging:
		copy = Path(staging) / launcher.name
		copy.write_bytes(data)
		copy.replace(launcher)


def install(root: Path | None = None) -> dict:
	root = _root(root)
	with heading_hook_py_module.one_scan():
		declarations = collect_declarations(root)
	tokens = requirement_tokens(declarations)
	# Check the npm ranges, extension IDs and Keep Searchable lines before writing anything.
	ranges = npm_ranges(declarations)
	extension_ids = [item.name for item in declared_ide_extensions(declarations)]
	_refuse_unfenced_keep_searchable(root, declarations=declarations)
	floors = _floors(declarations)
	package_json_text = _package_json_text(ranges, floors=floors)
	heirloom = _in_heirloom(root)
	if heirloom:
		# Before anything is written, and before any start under the base Python.
		_refuse_tracked_writes(
			root, declarations=declarations, tokens=tokens, package_json_text=package_json_text, floors=floors
		)
	if _running_in_venv(root) and (
		not _lock_matches(root, tokens=tokens) or not venv_usable(root)
	):
		raise NeedsBasePython()
	# Before pip, which can fail on the network: the ignore files and the
	# version files need nothing but the declarations.
	ignore_files_written = _write_ignore_files(root, declarations=declarations)
	version_files_written = _write_version_files(root, floors=floors)
	recommended_extensions_written = not heirloom and _recommend(root, extension_ids=extension_ids) is not None
	sync_probe_caches_py_module.write_tsconfig_paths(root, paths=py_lib_py_module.CommittedFiles(root=root).paths)
	mode = "lock"
	if _lock_matches(root, tokens=tokens):
		if not venv_usable(root):
			_delete_venv(root)
		python = venv_python(root)
		if python is None:
			python = _create_venv(root)
		if not _install_lock(root, python=python, declarations=declarations, heirloom=heirloom):
			if _running_in_venv(root):
				raise NeedsBasePython()
			_fresh(root, declarations=declarations, tokens=tokens)
			mode = "fresh"
	else:
		_fresh(root, declarations=declarations, tokens=tokens)
		mode = "fresh"
	_install_launcher(root)
	package_json_written = _write_package_json(root, text=package_json_text)
	_run_npm(root, args=_NPM_INSTALL_LOCKED if heirloom else _NPM_INSTALL)
	return {
		"mode": mode,
		"lockfile": LOCKFILE_NAME,
		"venv": ".venv",
		"declared": tokens,
		"ignore_files_written": ignore_files_written,
		"version_files_written": version_files_written,
		"recommended_extensions_written": recommended_extensions_written,
		"npm_declared": ranges,
		"package_json_written": package_json_written,
	}


def _install_lock(
	root: Path, *, python: Path, declarations: Declarations, heirloom: bool
) -> bool:
	result = _run_pip(
		python,
		args=["install", "--require-virtualenv", "-r", str(root / LOCKFILE_NAME)],
		root=root,
	)
	if result.returncode == 0:
		return True
	if _is_network_failure(result):
		raise InstallDependenciesError(_pip_failed(result, declarations=declarations))
	if heirloom:
		# Resolving the set again would write a lockfile the `@Heirloom` tracks.
		raise InstallDependenciesError(
			f"pip will not install {LOCKFILE_NAME} on this `@Machine`, and an `@Heirloom` keeps "
			f"{LOCKFILE_NAME} as cloned, so the set is not resolved again here and "
			f"{LOCKFILE_NAME} is kept.\n" + _pip_failed(result, declarations=declarations)
		)
	(root / LOCKFILE_NAME).unlink(missing_ok=True)
	return False


def _fresh(root: Path, *, declarations: Declarations, tokens: list[str]) -> None:
	_delete_venv(root)
	python = _create_venv(root)
	if tokens:
		result = _run_pip(
			python,
			args=["install", "--require-virtualenv", *tokens],
			root=root,
		)
		if result.returncode != 0:
			raise InstallDependenciesError(_pip_failed(result, declarations=declarations))
	freeze = _run_pip(python, args=["freeze"], root=root)
	if freeze.returncode != 0:
		raise InstallDependenciesError(_pip_failed(freeze, declarations=declarations))
	_write_lock(root, tokens=tokens, freeze=freeze.stdout)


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

def _version_file_texts(root: Path, *, floors: dict[str, tuple[int, ...]]) -> dict[str, str]:
	# `.python-version` and `.nvmrc` each hold the floor, and the
	# `@Remote Quality Gate` runs a release of it. pip and ruff read
	# `requires-python`, and npm reads `engines`.
	texts: dict[str, str] = {}
	python_floor = floors.get(_PYTHON)
	if python_floor is not None:
		pyproject = root / _PYPROJECT
		held = pyproject.read_text(encoding="utf-8") if pyproject.is_file() else ""
		if _REQUIRES_PYTHON_RE.search(held) is None:
			raise InstallDependenciesError(
				f"{_PYPROJECT} holds no requires-python line for the floor of python to be written in"
			)
		texts[_PYTHON_VERSION_FILE] = _dotted(python_floor) + "\n"
		texts[_PYPROJECT] = _REQUIRES_PYTHON_RE.sub(
			f'requires-python = ">={_dotted(python_floor)}"', held, count=1
		)
	node_floor = floors.get(_NODE)
	if node_floor is not None:
		texts[_NODE_VERSION_FILE] = _dotted(node_floor) + "\n"
	return texts


def _stale_version_files(root: Path, *, floors: dict[str, tuple[int, ...]]) -> dict[str, str]:
	stale: dict[str, str] = {}
	for name, text in _version_file_texts(root, floors=floors).items():
		path = root / name
		if not path.is_file() or path.read_text(encoding="utf-8") != text:
			stale[name] = text
	return stale


def _write_version_files(root: Path, *, floors: dict[str, tuple[int, ...]]) -> list[str]:
	stale = _stale_version_files(root, floors=floors)
	for name, text in stale.items():
		(root / name).write_text(text, encoding="utf-8", newline="\n")
	return list(stale)


# ---------------------------------------------------------------------------
# Recommended extensions
# ---------------------------------------------------------------------------

def _recommend(root: Path, *, extension_ids: list[str]) -> str | None:
	import ide_extension_management_py_module as extensions
	import ide_py_module

	try:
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
# The audit is the `@Ts Gate`'s to run.
# `--engine-strict` refuses a node or npm below the floor `engines` gives, so
# no older npm writes package-lock.json.
_NPM_INSTALL = ["install", "--engine-strict", "--no-audit", "--no-fund"]
# Once `_lock_problem` finds none, exactly what package-lock.json locks. With
# `--no-save` npm writes neither package.json nor package-lock.json, whatever
# its version, and unlike `npm ci` it leaves a `node_modules/` that is already
# up to date as it is.
_NPM_INSTALL_LOCKED = ["install", "--no-save", "--engine-strict", "--no-audit", "--no-fund"]
# Reads package.json and package-lock.json alone, and writes nothing.
_NPM_LS_LOCK = ["ls", "--all", "--package-lock-only", "--json"]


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


def _lock_problem(root: Path) -> str | None:
	# npm judges whether package-lock.json locks what package.json asks for:
	# each package there, at a version its range allows.
	result = subprocess.run(
		[_npm(), *_NPM_LS_LOCK],
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		stdin=subprocess.DEVNULL,
	)
	if result.returncode == 0:
		return None
	try:
		answer = json.loads(result.stdout)
	except json.JSONDecodeError:
		answer = None
	answer = answer if isinstance(answer, dict) else {}
	problems = answer.get("problems") or []
	if problems:
		more = f", and {len(problems) - 1} more" if len(problems) > 1 else ""
		return f"npm ls finds {problems[0]}{more}"
	error = answer.get("error")
	summary = error.get("summary") if isinstance(error, dict) else None
	said = summary or (result.stderr or result.stdout).strip()[-500:]
	return f"npm ls exits {result.returncode}: {said}" if said else f"npm ls exits {result.returncode}"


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
	if output:
		print(output, file=sys.stderr, end="" if output.endswith("\n") else "\n")
	if result.returncode != 0:
		raise InstallDependenciesError(f"{command_line} failed in {root}: {output.strip()[-2000:]}")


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


def _tracked_writes(
	root: Path,
	*,
	declarations: Declarations,
	tokens: list[str],
	package_json_text: str,
	floors: dict[str, tuple[int, ...]],
) -> list[str]:
	# Each tracked file that the install would have to write, and why.
	found = [
		f"{name}, which the declarations change"
		for name in [
			*_stale_ignore_files(root, declarations=declarations),
			*_stale_version_files(root, floors=floors),
		]
	]
	if not (root / LOCKFILE_NAME).is_file():
		found.append(f"{LOCKFILE_NAME}, which is missing")
	elif not _lock_matches(root, tokens=tokens):
		found.append(f"{LOCKFILE_NAME}, which was resolved from another declared set")
	if _package_json_stale(root, text=package_json_text):
		# npm reads package.json as it stands, so package-lock.json is judged
		# against it only once it is the one the declarations write.
		found.append(f"{NODE_PACKAGE_FILE_NAME}, which the declarations change")
		return found
	if not (root / NODE_LOCKFILE_NAME).is_file():
		found.append(f"{NODE_LOCKFILE_NAME}, which is missing")
		return found
	problem = _lock_problem(root)
	if problem is not None:
		found.append(
			f"{NODE_LOCKFILE_NAME}, which does not lock what {NODE_PACKAGE_FILE_NAME} asks for ({problem})"
		)
	return found


def _refuse_tracked_writes(
	root: Path,
	*,
	declarations: Declarations,
	tokens: list[str],
	package_json_text: str,
	floors: dict[str, tuple[int, ...]],
) -> None:
	found = _tracked_writes(
		root, declarations=declarations, tokens=tokens, package_json_text=package_json_text, floors=floors
	)
	if found:
		raise InstallDependenciesError(
			"An `@Heirloom` keeps each tracked file as cloned, and the install would have to write "
			+ "; ".join(found)
			+ ". The install has written nothing."
		)
