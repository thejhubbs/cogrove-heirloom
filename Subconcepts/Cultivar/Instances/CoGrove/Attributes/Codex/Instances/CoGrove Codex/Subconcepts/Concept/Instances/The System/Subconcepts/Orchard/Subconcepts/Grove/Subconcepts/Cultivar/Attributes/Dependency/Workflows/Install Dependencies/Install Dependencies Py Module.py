import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import py_bootstrap

import concept_py_module
import ide_py_module
import mdai_file_py_module
import orchard_py_module
import cultivar_py_module


# No third-party imports. This runs before the packages it installs exist.

LOCKFILE_NAME = "requirements.lock"
NODE_PACKAGE_FILE_NAME = "package.json"
NODE_LOCKFILE_NAME = "package-lock.json"
_PYTHON_VERSION_FILE = ".python-version"
_NODE_VERSION_FILE = ".nvmrc"
_PYPROJECT = "pyproject.toml"
# The plain-text name `@Grove Dependency Instance` is read under, where each
# `@Dependency` is read under the name of its `@Cultivar`.
GROVE_DEPENDENCY_INSTANCE = "Grove Dependency Instance"

_GROVE_DEPENDENCY = "Grove Dependency"
_INSTANCES_COLLECTOR = "Instances"

_DECLARED_PREFIX = "# declared:"
_COMMANDS_MDAI_BODY_SECTION = "Commands"
_IDE_EXTENSIONS_MDAI_BODY_SECTION = "IDE Extensions"
_FLOOR_RE = re.compile(r">=(\d+(?:\.\d+)*)")
_PYTHON = "python"
# Each `@Command` whose floor `package.json` gives under `engines`.
_NODE = "node"
_NPM = "npm"
_REQUIRES_PYTHON_RE = re.compile(r"^requires-python\s*=.*$", re.MULTILINE)
_SPECIFIER_RE = re.compile(
	r"^(?:<=|>=|~=|!=|<|>)[^,]+(?:,(?:<=|>=|~=|!=|<|>)[^,]+)*$"
)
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
	cultivar: str


@dataclass(frozen=True)
class _CommandDeclaration:
	name: str
	floor: tuple[int, ...]
	cultivar: str


@dataclass(frozen=True)
class _IdeExtensionDeclaration:
	name: str
	cultivar: str


@dataclass(frozen=True)
class _GitIgnoreDeclaration:
	cultivar: str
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


def _clean_specifier(mdai_heading_body_text: str, *, cultivar: str, package: str) -> str:
	specifier = "".join(mdai_heading_body_text.split())
	if not specifier:
		return ""
	if specifier.startswith("=="):
		raise InstallDependenciesError(
			f"{cultivar} declares {package} as {specifier}, an exact version. "
			"Exact versions belong in requirements.lock; write a range."
		)
	if _SPECIFIER_RE.fullmatch(specifier) is None:
		raise InstallDependenciesError(
			f"{cultivar} declares {package} with {specifier!r}, "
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
		parts.append(f"{label} ({package.cultivar})")
	return ", ".join(parts)


# ---------------------------------------------------------------------------
# Reading declarations
# ---------------------------------------------------------------------------

def dependency_files(root: Path) -> list[tuple[str, Path]]:
	# The one walk. Check a Grove reads these same files.
	found: list[tuple[str, Path]] = []
	for cultivar_root in cultivar_py_module.iter_peer_cultivars(root):
		path = _dependency_file(cultivar_root)
		if path is None:
			continue
		found.append((cultivar_root.name, path))
	grove = grove_dependency_file(root)
	if grove.is_file():
		found.append((GROVE_DEPENDENCY_INSTANCE, grove))
	return found


def grove_dependency_file(root: Path) -> Path:
	# `@Grove Dependency Instance` sits at the same place in whichever `@Grove`
	# `root` is.
	collector = concept_py_module.Concept.parse(_GROVE_DEPENDENCY).collector(_INSTANCES_COLLECTOR)
	return (
		root
		/ collector.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
		/ f"{GROVE_DEPENDENCY_INSTANCE}/{GROVE_DEPENDENCY_INSTANCE}.mdai"
	)


def collect_declarations(root: Path) -> Declarations:
	declarations = Declarations()
	for cultivar, path in dependency_files(root):
		packages, npm_packages, commands, git_ignore = _read_dependency(path, cultivar=cultivar)
		declarations.packages.extend(packages)
		declarations.npm_packages.extend(npm_packages)
		declarations.commands.extend(commands)
		declarations.ide_extensions.extend(_read_ide_extensions(path, cultivar=cultivar))
		if git_ignore is not None:
			declarations.git_ignores.append(git_ignore)
	return declarations


def _dependency_file(cultivar_root: Path) -> Path | None:
	name = cultivar_root.name
	path = cultivar_root / (
		f"Attributes/Dependency/Instances/{name} Dependency/{name} Dependency.mdai"
	)
	return path if path.is_file() else None


def _read_dependency(
	path: Path, *, cultivar: str
) -> tuple[
	list[_PackageDeclaration], list[_PackageDeclaration], list[_CommandDeclaration], _GitIgnoreDeclaration | None
]:
	document = mdai_file_py_module.MdaiFile.from_path(path)
	packages: list[_PackageDeclaration] = []
	mdai_body_section = document.get_mdai_heading("Python Packages", required=False)
	if mdai_body_section is not None:
		for child in mdai_body_section.mdai_headings:
			name = child.mdai_heading.strip()
			specifier = _clean_specifier(child.mdai_heading_body_text, cultivar=cultivar, package=name)
			packages.append(
				_PackageDeclaration(name=name, specifier=specifier, cultivar=cultivar)
			)
	npm_packages: list[_PackageDeclaration] = []
	mdai_body_section = document.get_mdai_heading("Npm Packages", required=False)
	if mdai_body_section is not None:
		for child in mdai_body_section.mdai_headings:
			npm_packages.append(
				_PackageDeclaration(
					name=child.mdai_heading.strip(),
					# An npm range can hold a space, as `>=1.2 <2` does.
					specifier=" ".join(child.mdai_heading_body_text.split()),
					cultivar=cultivar,
				)
			)
	commands: list[_CommandDeclaration] = []
	mdai_body_section = document.get_mdai_heading(_COMMANDS_MDAI_BODY_SECTION, required=False)
	if mdai_body_section is not None:
		for child in mdai_body_section.mdai_headings:
			name = child.mdai_heading.strip()
			commands.append(
				_CommandDeclaration(
					name=name,
					floor=_floor(child.mdai_heading_body_text, cultivar=cultivar, command=name),
					cultivar=cultivar,
				)
			)
	git_ignore = document.get_mdai_heading("Git Ignore", required=False)
	if git_ignore is None:
		return packages, npm_packages, commands, None
	keep_searchable = git_ignore.get_mdai_heading("Keep Searchable", required=False)
	return packages, npm_packages, commands, _GitIgnoreDeclaration(
		cultivar=cultivar,
		path=path,
		lines=_fenced_lines(git_ignore.mdai_heading_body_text_lines),
		keep_searchable=(
			_fenced_lines(keep_searchable.mdai_heading_body_text_lines)
			if keep_searchable is not None
			else ()
		),
	)


def _read_ide_extensions(path: Path, *, cultivar: str) -> list[_IdeExtensionDeclaration]:
	document = mdai_file_py_module.MdaiFile.from_path(path)
	mdai_body_section = document.get_mdai_heading(_IDE_EXTENSIONS_MDAI_BODY_SECTION, required=False)
	if mdai_body_section is None:
		return []
	return [
		_IdeExtensionDeclaration(name=child.mdai_heading.strip(), cultivar=cultivar)
		for child in mdai_body_section.mdai_headings
	]


@dataclass(frozen=True)
class DeclaredIdeExtension:
	name: str
	cultivars: tuple[str, ...]


def declared_ide_extensions(declarations: Declarations) -> list[DeclaredIdeExtension]:
	# Names compare without case, and the first spelling read is the one kept.
	names: dict[str, str] = {}
	cultivars: dict[str, list[str]] = {}
	for extension in declarations.ide_extensions:
		key = extension.name.casefold()
		names.setdefault(key, extension.name)
		cultivars.setdefault(key, []).append(extension.cultivar)
	return [
		DeclaredIdeExtension(name=names[key], cultivars=tuple(cultivars[key]))
		for key in sorted(names)
	]


def _floor(mdai_heading_body_text: str, *, cultivar: str, command: str) -> tuple[int, ...]:
	text = "".join(mdai_heading_body_text.split())
	if not text:
		return ()
	match = _FLOOR_RE.fullmatch(text)
	if match is None:
		raise InstallDependenciesError(
			f"{cultivar} declares {command} with {text!r}, "
			"which is not a lowest version; write one as `>=22.12`"
		)
	return tuple(int(piece) for piece in match.group(1).split("."))


@dataclass(frozen=True)
class DeclaredCommand:
	name: str
	floor: tuple[int, ...]
	cultivars: tuple[str, ...]


def declared_commands(declarations: Declarations) -> list[DeclaredCommand]:
	# More than one `@Cultivar` may declare one `@Command`, and the highest floor holds.
	floors: dict[str, tuple[int, ...]] = {}
	cultivars: dict[str, list[str]] = {}
	for command in declarations.commands:
		floors[command.name] = max(floors.get(command.name, ()), command.floor)
		cultivars.setdefault(command.name, []).append(command.cultivar)
	return [
		DeclaredCommand(name=name, floor=floors[name], cultivars=tuple(cultivars[name]))
		for name in sorted(floors)
	]


def _floors(declarations: Declarations) -> dict[str, tuple[int, ...]]:
	return {command.name: command.floor for command in declared_commands(declarations) if command.floor}


def _dotted(floor: tuple[int, ...]) -> str:
	return ".".join(str(part) for part in floor)


def _fenced_lines(lines: tuple[str, ...]) -> tuple[str, ...]:
	collected: list[str] = []
	in_fence = False
	for line in lines:
		if line.lstrip().startswith("```"):
			in_fence = not in_fence
			continue
		if in_fence and line.strip():
			collected.append(line)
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
	# Same path as `py_entry.py` and `pycli_launcher.py`.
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

def install(root: Path | None = None) -> dict:
	root = _root(root)
	declarations = collect_declarations(root)
	tokens = requirement_tokens(declarations)
	# Before anything is written: an npm package given two ranges, or a line of
	# Keep Searchable that its Git Ignore does not hold, stops the run.
	npm_ranges = _npm_ranges(declarations)
	_refuse_unfenced_keep_searchable(root, declarations=declarations)
	floors = _floors(declarations)
	package_json_text = _package_json_text(npm_ranges, floors=floors)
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
	recommended_extensions_written = _write_recommended_extensions(root, declarations=declarations)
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
		"npm_declared": npm_ranges,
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

_GITIGNORE = ".gitignore"
_IGNORE = ".ignore"

# Each file says what writes it, so whoever opens it to add a line puts the
# line where it lasts.
_IGNORE_FILE_HEADERS: dict[str, tuple[str, ...]] = {
	_GITIGNORE: (
		"# pycli install_dependencies_py_script writes this file whole, from the Git Ignore of each Dependency and of the Grove Dependency Instance.",
		"# An ignore line of your own goes in .git/info/exclude.",
	),
	_IGNORE: (
		"# pycli install_dependencies_py_script writes this file whole, from the Keep Searchable of each Dependency and of the Grove Dependency Instance.",
		"# ripgrep and the search of the IDE leave out what .gitignore lists, and each line here brings a path back into both.",
	),
}


def _render_ignore_files(declarations: Declarations) -> dict[str, str]:
	# One group per `@Cultivar`, so a change to the lines of one merges beside
	# a change to the lines of another.
	files = {name: list(header) for name, header in _IGNORE_FILE_HEADERS.items()}
	for git_ignore in declarations.git_ignores:
		_add_group(files[_GITIGNORE], cultivar=git_ignore.cultivar, lines=git_ignore.lines)
		_add_group(
			files[_IGNORE],
			cultivar=git_ignore.cultivar,
			lines=tuple("!" + line for line in git_ignore.keep_searchable),
		)
	return {name: "\n".join(lines) + "\n" for name, lines in files.items()}


def _add_group(file_lines: list[str], *, cultivar: str, lines: tuple[str, ...]) -> None:
	if lines:
		file_lines.extend(["", f"# {cultivar}", *lines])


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
	# `.ignore` brings back only what `.gitignore` leaves out, so a line of
	# Keep Searchable that its Git Ignore does not hold brings back nothing.
	unfenced = [
		f"{_shown_path(git_ignore.path, root=root)} holds {line!r}"
		for git_ignore in declarations.git_ignores
		for line in git_ignore.keep_searchable
		if line not in git_ignore.lines
	]
	if unfenced:
		raise InstallDependenciesError(
			"Each line of a Keep Searchable is a line of the Git Ignore above it, and "
			+ "; ".join(unfenced)
			+ " under Keep Searchable alone. Write each such line in its Git Ignore as well, or cut it."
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

def _recommended_extensions_text(declarations: Declarations) -> str:
	return ide_py_module.recommended_extensions_text(
		[extension.name for extension in declared_ide_extensions(declarations)]
	)


def _recommended_extensions_stale(root: Path, *, declarations: Declarations) -> bool:
	path = root / ide_py_module.recommended_extensions_path()
	held = path.read_text(encoding="utf-8") if path.is_file() else None
	return held != _recommended_extensions_text(declarations)


def _write_recommended_extensions(root: Path, *, declarations: Declarations) -> bool:
	if not _recommended_extensions_stale(root, declarations=declarations):
		return False
	path = root / ide_py_module.recommended_extensions_path()
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(_recommended_extensions_text(declarations), encoding="utf-8", newline="\n")
	return True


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


def _npm_ranges(declarations: Declarations) -> dict[str, str]:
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
			+ " and ".join(f"{package.specifier or _ANY_VERSION} by {package.cultivar}" for package in given[name])
		)
	if conflicts:
		raise InstallDependenciesError(
			"Each npm package takes one range, and "
			+ "; ".join(conflicts)
			+ ". Give each one range in every `@Dependency` that declares it."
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
	# Each file git tracks that the install would have to write, and why.
	found = [
		f"{name}, which the declarations change"
		for name in [
			*_stale_ignore_files(root, declarations=declarations),
			*_stale_version_files(root, floors=floors),
		]
	]
	if _recommended_extensions_stale(root, declarations=declarations):
		found.append(f"{ide_py_module.recommended_extensions_path()}, which the declarations change")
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
			"An `@Heirloom` keeps each file git tracks as cloned, and the install would have to write "
			+ "; ".join(found)
			+ ". The install has written nothing."
		)
