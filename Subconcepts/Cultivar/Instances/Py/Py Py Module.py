import json
import os
import re
import shutil
import site
import subprocess
import sys
import sysconfig
import tomllib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap

import command_py_module
import dependency_py_module
from install_dependencies_py_module import InstallDependenciesError, committed, replacing
import py_lib_py_module
import version_control_py_module


_HOOK = "`@Py - Provides a Heading Hook - Introduces Py Dependencies`"
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
LOCKFILE_NAME = "requirements.lock"
_PYTHON_VERSION_FILE = ".python-version"
_PYPROJECT = "pyproject.toml"

_DECLARED_PREFIX = "# declared:"
_FLOOR_RE = re.compile(r">=[ \t]*(\d+(?:\.\d+)*)")
_PYTHON = "python"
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
_LAUNCHER_NAME = "pycli_launcher.py"
_EDITABLE_MARKERS = ("py_cli", "py-cli")
# An `@Operating System` that splits `venv` out of its Python leaves out `ensurepip`,
# which every new `.venv` needs.
_VENV_MODULE = "ensurepip"
_SYSTEM_CLEARS = "the way the `@Operating System` `@Instance` of this `@Machine` says, under Package Manager"


def declared_packages(root: Path) -> list[dependency_py_module.Requirement]:
	def read(answer, group):
		items = []
		for entry in dependency_py_module.entries(answer, group=group):
			if not _NAME.fullmatch(entry.name):
				raise ValueError(f"{entry.path} needs an H4 with a valid name under Python Packages, got {entry.name!r}")
			specifier = _clean_specifier(entry.value, path=entry.path, package=entry.name)
			items.append(replace(entry, value=specifier))
		return items

	return dependency_py_module.read_group(
		root, hook=_HOOK, kinds=("Python Packages",), kind="Python Packages", read=read,
	)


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


def requirement_tokens(declarations: list[dependency_py_module.Requirement]) -> list[str]:
	# Ranges ride along with the name. An `@Mdai Heading` whose `@Mdai Heading - Body`
	# changes `<7` to `<8` keeps the name `croniter`; a name-only `# declared:` line
	# would reuse a lock that `@Mdai Heading - Body` no longer allows.
	specifiers: dict[str, list[str]] = {}
	for package in declarations:
		_add_specifier(specifiers, name=package.name, specifier=package.value)
	tokens: list[str] = []
	for name in sorted(specifiers):
		parts = specifiers[name]
		tokens.append(name + ",".join(parts) if parts else name)
	return tokens


def _add_specifier(specifiers: dict[str, list[str]], *, name: str, specifier: str) -> None:
	bucket = specifiers.setdefault(normalize_pip_name(name), [])
	if specifier and specifier not in bucket:
		bucket.append(specifier)


def describe_declarations(declarations: list[dependency_py_module.Requirement]) -> str:
	parts: list[str] = []
	for package in declarations:
		label = package.name + package.value if package.value else package.name
		parts.append(f"{label} ({package.path})")
	return ", ".join(parts)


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


def _python_pins(text: str, *, declarations: list[dependency_py_module.Requirement]) -> dict[str, str]:
	if declared_tokens(text) != requirement_tokens(declarations):
		raise InstallDependenciesError(
			f"{LOCKFILE_NAME}, which was resolved from another declared set. "
			f"Required here: {describe_declarations(declarations)}"
		)
	pins = _pinned_versions(text)
	missing = {normalize_pip_name(item.name) for item in declarations} - pins.keys()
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
	try:
		result = subprocess.run(
			[str(python), "-I", "-c", "import sys"],
			capture_output=True, text=True, timeout=20,
		)
	except (OSError, subprocess.TimeoutExpired):
		return False
	return result.returncode == 0


def rerun_with_base_python(
	file: Path, *, root: Path | None = None
) -> int:
	root = py_bootstrap.GROVE_FOLDER_ROOT if root is None else root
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


def _pip_failed(result: subprocess.CompletedProcess[str], *, declarations: list[dependency_py_module.Requirement]) -> str:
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


def _python_problem(root: Path, *, pins: dict[str, str], declarations: list[dependency_py_module.Requirement]) -> str | None:
	python = venv_python(root)
	if python is None or not venv_usable(root):
		reason = "no .venv" if python is None else ".venv Python will not start"
		required = ", ".join(
			f"{item.name}=={pins[normalize_pip_name(item.name)]} ({item.path})" for item in declarations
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
		files = [item.path for item in declarations if normalize_pip_name(item.name) == name]
		problems.append(f"{name} {problem}" + (f" ({', '.join(dict.fromkeys(files))})" if files else ""))
	if problems:
		return ", ".join(problems)
	# The names and versions agree. Ask pip about the ranges and the
	# requirements of the packages themselves without fetching anything.
	return _pip_problem(root, python=python, pins=pins, declarations=declarations)


def _pip_problem(root: Path, *, python: Path, pins: dict[str, str], declarations: list[dependency_py_module.Requirement]) -> str | None:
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


def _install_python(root: Path, *, pins: dict[str, str], declarations: list[dependency_py_module.Requirement]) -> None:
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


def resolve_packages(folder: Path, *, source: py_lib_py_module.CommittedFiles) -> None:
	declarations = declared_packages(source.root)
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
		if path.is_symlink() or not path.is_file() or path.read_text(encoding="utf-8") != floor + "\n":
			stale[name] = floor + "\n"

	if _PYTHON in floors:
		floor = ".".join(map(str, floors[_PYTHON]))
		whole(_PYTHON_VERSION_FILE, floor=floor)
		path = root / _PYPROJECT
		if path.is_symlink():
			raise InstallDependenciesError(f"Cannot write the Python minimum through a symbolic link: {_PYPROJECT}")
		try:
			if source is not None:
				held = committed(source, name=_PYPROJECT)
			else:
				held = path.read_text(encoding="utf-8", newline="") if path.is_file() else ""
		except UnicodeDecodeError as exc:
			raise InstallDependenciesError(f"Cannot read {_PYPROJECT} as UTF-8: {exc}") from exc
		previous = _python_minimum(held)
		if previous != floor:
			edited = _replace_minimum(held, previous=previous, floor=floor)
			if not path.is_file() or path.read_bytes() != edited.encode("utf-8"):
				stale[_PYPROJECT] = edited
	return stale


def _write_version_files(
	root: Path, *, floors: dict[str, tuple[int, ...]], source: py_lib_py_module.CommittedFiles | None = None,
) -> list[str]:
	stale = _stale_version_files(root, floors=floors, source=source)
	for name, text in stale.items():
		(root / name).write_text(text, encoding="utf-8", newline="\n")
	return list(stale)


def _versions(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	floors = command_py_module.minimums(request.root, names=(_PYTHON,))
	if not floors:
		return dependency_py_module.Repair(apply=lambda _: {"version_files_written": []})

	def apply(_):
		written = [] if request.heirloom else _write_version_files(request.root, floors=floors, source=request.source)
		return {"version_files_written": written}

	return dependency_py_module.Repair(
		shared=lambda: list(_stale_version_files(request.root, floors=floors, source=request.source)), apply=apply,
	)


# ---------------------------------------------------------------------------
# Installation and inspection
# ---------------------------------------------------------------------------

def _pins(source: py_lib_py_module.CommittedFiles, *, declarations: list[dependency_py_module.Requirement]) -> dict[str, str]:
	try:
		return _python_pins(committed(source, name=LOCKFILE_NAME), declarations=declarations)
	except InstallDependenciesError as exc:
		raise InstallDependenciesError(
			f"{exc}. Have the author run pycli install_dependencies_py_script --resolve python and commit the choices."
		) from exc


def _environment(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	root = request.root
	declarations = declared_packages(root)
	pins = _pins(request.source, declarations=declarations)
	rebuild = _python_problem(root, pins=pins, declarations=declarations)
	if rebuild and _running_in_venv(root):
		request.restart = True

	def apply(stack):
		if rebuild:
			stack.enter_context(replacing(root / ".venv", folder=request.folder))
			_install_python(root, pins=pins, declarations=declarations)
		_install_launcher(request.source)
		return {"lockfile": LOCKFILE_NAME, "venv": ".venv", "declared": requirement_tokens(declarations)}

	return dependency_py_module.Repair(apply=apply, changes_packages=bool(rebuild))


def verify_packages(root: Path) -> int:
	declarations = declared_packages(root)
	pins = _pins(py_lib_py_module.CommittedFiles(root=root), declarations=declarations)
	if problem := _python_problem(root, pins=pins, declarations=declarations):
		raise InstallDependenciesError(problem)
	return len(requirement_tokens(declarations))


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
	return base_python(root) or Path(sys.executable)


def _check_python_venv(root: Path) -> tuple[str, str]:
	python = _machine_python(root)
	if _missing_modules(python, names=(_VENV_MODULE,)):
		return "warn", f"{python} lacks venv; install it {_SYSTEM_CLEARS}"
	return "ok", f"{python} has venv"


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


def _check_launcher(root: Path) -> tuple[str, str]:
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
		(folder / _LAUNCHER_NAME for folder in folders if (folder / _LAUNCHER_NAME).is_file()),
		None,
	)
	if installed is None:
		return "warn", f"pycli at {on_path}, but no {_LAUNCHER_NAME} in a `site-packages` folder. Check the install before running {_pip_install()}"
	source = py_lib_py_module.CommittedFiles(root=root)
	own = source.read_text(root / _LAUNCHER_NAME)
	if installed.read_text(encoding="utf-8") != own.replace("\r\n", "\n"):
		return "warn", (
			f"installed {installed} differs from {_LAUNCHER_NAME} at {source.commit[:12]}. "
			f"Before refreshing a shared launcher, check `@Py CLI - Install`. To refresh it, run {_pip_install()}"
		)
	return "ok", f"pycli at {on_path}; launcher {installed}"


def _check_venv(root: Path) -> tuple[str, str]:
	def problem(detail: str, *, status: str = "fail") -> tuple[str, str]:
		return status, f"{detail}; run {before_install('install_dependencies_py_script')}"

	try:
		count = verify_packages(root)
	except (ValueError, InstallDependenciesError) as exc:
		return problem(str(exc))
	local = root / ".venv/bin/pycli_launcher.py"
	if not local.is_file() or local.is_symlink():
		return problem(f"{local} is missing or is a symbolic link", status="warn")
	source = py_lib_py_module.CommittedFiles(root=root)
	if local.read_bytes() != source.read_text(root / _LAUNCHER_NAME).encode("utf-8"):
		return problem(f"{local} differs from {_LAUNCHER_NAME} at {source.commit[:12]}", status="warn")
	return "ok", f".venv current with {count} declared requirement(s)"


def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	if isinstance(request, dependency_py_module.Installation):
		request.prepare(lambda: _versions(request))
		request.prepare(lambda: _environment(request))
		return
	request.check("python venv", run=lambda: _check_python_venv(request.root), on_error="warn")
	request.check("launcher", run=lambda: _check_launcher(request.root))
	request.check("venv", run=lambda: _check_venv(request.root))
