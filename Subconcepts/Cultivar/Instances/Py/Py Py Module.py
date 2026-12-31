import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import py_entry

import dependency_py_module
from dependency_py_module import DependencyError, committed
import machineai_py_module
import operating_system_py_module
import py_cli_py_module
import py_lib_py_module
import version_control_py_module


_HOOK = "`@Py - Provides a Heading Hook - Introduces Py Dependencies`"
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
_LOCKFILE_NAME = "requirements.lock"
_PYPROJECT = "pyproject.toml"
_VERSION_FILE = ".python-version"
_REQUIRES_PYTHON = re.compile(r'^(requires-python = ">=)\d+(?:\.\d+)*(?=")', re.MULTILINE)

_DECLARED_PREFIX = "# declared:"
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
# An `@Operating System` that splits `venv` out of its Python leaves out `ensurepip`,
# which every new `.venv` needs.
_VENV_MODULE = "ensurepip"


def _declared_packages(root: Path) -> list[dependency_py_module.Requirement]:
	def read(answer, group):
		items = []
		for entry in dependency_py_module.entries(answer, group=group):
			if not _NAME.fullmatch(entry.name):
				raise ValueError(f"needs an H4 with a valid name under Python Packages, got {entry.name!r}")
			specifier = _clean_specifier(entry.value, package=entry.name)
			items.append(replace(entry, value=specifier))
		return items

	return dependency_py_module.read_group(
		root, hook=_HOOK, kinds=("Python Packages",), kind="Python Packages", read=read,
	)


def distribution_name(name: str) -> str:
	return re.sub(r"[-_.]+", "-", name).lower()


def _clean_specifier(mdai_heading_body_text: str, *, package: str) -> str:
	specifier = "".join(mdai_heading_body_text.split())
	if not specifier:
		return ""
	if specifier.startswith("=="):
		raise DependencyError(
			f"declares {package} as {specifier}, an exact version. "
			"Exact versions belong in requirements.lock; write a range."
		)
	if any(
		not _PIP_BOUND.fullmatch(bound) or (bound.startswith("~=") and "." not in bound)
		for bound in specifier.split(",")
	):
		raise DependencyError(
			f"declares {package} with {specifier!r}, "
			"which is not a pip version range."
		)
	return specifier


def _requirement_tokens(declarations: list[dependency_py_module.Requirement]) -> list[str]:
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
	bucket = specifiers.setdefault(distribution_name(name), [])
	if specifier and specifier not in bucket:
		bucket.append(specifier)


def _describe_declarations(declarations: list[dependency_py_module.Requirement]) -> str:
	parts: list[str] = []
	for package in declarations:
		label = package.name + package.value if package.value else package.name
		parts.append(f"{label} ({package.path})")
	return ", ".join(parts)


def _declared_tokens(text: str) -> list[str] | None:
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
	if _declared_tokens(text) != _requirement_tokens(declarations):
		raise DependencyError(f"{_LOCKFILE_NAME} is out of step with the declarations")
	pins = _pinned_versions(text)
	missing = {distribution_name(item.name) for item in declarations} - pins.keys()
	if missing:
		raise DependencyError(
			f"{_LOCKFILE_NAME} holds no version of {', '.join(sorted(missing))}. Required here: {_describe_declarations(declarations)}"
		)
	return pins


def locked_versions(commit: str) -> dict[str, str]:
	text = version_control_py_module.file_bytes_at(_LOCKFILE_NAME, commit=commit).decode("utf-8")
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
			raise DependencyError(f"{_LOCKFILE_NAME} needs one exact version per line, found {line!r}")
		key = distribution_name(name)
		if key in pins:
			raise DependencyError(f"{_LOCKFILE_NAME} names {name} twice")
		pins[key] = version
	return pins


def _lock_text(tokens: list[str], *, freeze: str) -> str:
	return f"{_DECLARED_PREFIX} {' '.join(tokens)}\n{freeze}"


# ---------------------------------------------------------------------------
# Virtualenv
# ---------------------------------------------------------------------------

def _cfg_value(root: Path, *, key: str) -> str | None:
	cfg = root / ".venv/pyvenv.cfg"
	if not cfg.is_file():
		return None
	prefix = key + " = "
	for line in cfg.read_text(encoding="utf-8").splitlines():
		if line.startswith(prefix):
			return line[len(prefix):].strip()
	return None


def _base_python(root: Path) -> Path | None:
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


def _venv_problem(root: Path) -> str | None:
	python = py_entry.venv_python(root)
	if python is None:
		return "no .venv"
	# Its Python still starts after a move. The programs beside it keep the old path.
	made = _cfg_value(root, key="command")
	if made is not None and not made.endswith(f" {root / '.venv'}"):
		return ".venv was made for another folder"
	refused = ".venv Python will not start"
	home = _cfg_value(root, key="home")
	if home is not None and not Path(home).exists():
		return refused
	try:
		result = subprocess.run(
			[str(python), "-I", "-c", "import sys; print(*sys.version_info[:3])"],
			capture_output=True, text=True, timeout=20,
		)
	except (OSError, subprocess.TimeoutExpired):
		return refused
	if result.returncode:
		return refused
	version = tuple(int(part) for part in result.stdout.split())
	if py_entry.below_the_floor(version):
		return f".venv has Python {'.'.join(result.stdout.split())}, which is older than this `@Grove` needs"
	return None


def _create_venv(root: Path) -> Path:
	if _running_in_venv(root):
		raise DependencyError(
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
		raise DependencyError(detail)
	python = py_entry.venv_python(root)
	if python is None:
		raise DependencyError("venv created but its Python is missing")
	return python


def _pip_env(root: Path) -> dict[str, str]:
	# PIP_USER=1 makes pip refuse a venv install. Drop it for this call.
	env = dict(os.environ)
	env.pop("PIP_USER", None)
	env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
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
	# What pip says ends with the cause, so nothing stands after it.
	return f"pip install failed. Required here: {_describe_declarations(declarations)}\n{detail}"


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
		raise DependencyError((result.stderr or f"{python} exited {result.returncode}").strip())
	return {
		distribution_name(name): version
		for name, version in json.loads(result.stdout).items()
	}


@dataclass(frozen=True, kw_only=True)
class _Locked:
	# What the pages ask for, and the versions the author chose for it.
	declarations: list[dependency_py_module.Requirement]
	pins: dict[str, str]


def _python_problem(root: Path, *, locked: _Locked) -> str | None:
	pins = locked.pins
	if reason := _venv_problem(root):
		required = ", ".join(
			f"{item.name}=={pins[distribution_name(item.name)]} ({item.path})" for item in locked.declarations
		)
		return f"{reason}. Required here: {required}" if required else reason
	python = py_entry.venv_python(root)
	present = _distribution_versions(python)
	# A new virtual environment supplies pip. Any other extra could hide an
	# indirect requirement that the author left out of requirements.lock.
	problems = []
	for name in sorted(pins.keys() | (present.keys() - {"pip"})):
		if name not in present:
			problem = f"missing from .venv, locked at {pins[name]}"
		elif name not in pins:
			problem = f"installed at {present[name]}, missing from {_LOCKFILE_NAME}"
		elif present[name] != pins[name]:
			problem = f"installed at {present[name]}, locked at {pins[name]}"
		else:
			continue
		files = [item.path for item in locked.declarations if distribution_name(item.name) == name]
		problems.append(f"{name} {problem}" + (f" ({', '.join(dict.fromkeys(files))})" if files else ""))
	if problems:
		return ", ".join(problems)
	# The names and versions agree. Ask pip about the ranges and the
	# requirements of the packages themselves without fetching anything.
	return _pip_problem(root, python=python, locked=locked)


def _pip_problem(root: Path, *, python: Path, locked: _Locked) -> str | None:
	tokens = _requirement_tokens(locked.declarations)
	if tokens:
		check = _run_pip(
			python, root=root, quiet=True,
			args=["install", "--dry-run", "--no-index", "--no-deps", "--quiet", *tokens, *_exact(locked.pins)],
		)
		if check.returncode:
			return _pip_failed(check, declarations=locked.declarations)
	check = _run_pip(python, root=root, quiet=True, args=["check"])
	if check.returncode:
		return f"pip check failed for {_LOCKFILE_NAME}: {(check.stdout + check.stderr).strip()}"
	return None


def _exact(pins: dict[str, str]) -> list[str]:
	return [f"{name}=={version}" for name, version in pins.items()]


def _install_python(root: Path, *, locked: _Locked) -> None:
	python = _create_venv(root)
	if locked.pins:
		result = _run_pip(
			python, args=["install", "--require-virtualenv", "--no-deps", *_exact(locked.pins)], root=root,
		)
		if result.returncode:
			raise DependencyError(_pip_failed(result, declarations=locked.declarations))
	if problem := _python_problem(root, locked=locked):
		raise DependencyError(problem)


def _resolve_packages(folder: Path, *, declarations: list[dependency_py_module.Requirement]) -> dict[str, str]:
	tokens = _requirement_tokens(declarations)
	python = _create_venv(folder)
	if tokens:
		result = _run_pip(python, args=["install", "--require-virtualenv", *tokens], root=folder)
		if result.returncode:
			raise DependencyError(_pip_failed(result, declarations=declarations))
	freeze = _run_pip(python, args=["freeze"], root=folder)
	if freeze.returncode:
		raise DependencyError(_pip_failed(freeze, declarations=declarations))
	lock = _lock_text(tokens, freeze=freeze.stdout)
	locked = _Locked(declarations=declarations, pins=_python_pins(lock, declarations=declarations))
	if problem := _python_problem(folder, locked=locked):
		raise DependencyError(problem)
	return {_LOCKFILE_NAME: lock}


# ---------------------------------------------------------------------------
# What `@Py` looks after
# ---------------------------------------------------------------------------

def _with_minimum(held: str, *, minimum: str) -> str:
	text, found = _REQUIRES_PYTHON.subn(rf"\g<1>{minimum}", held)
	if found != 1:
		raise dependency_py_module.DeclarationError([(
			_PYPROJECT, None, f'{_PYPROJECT} needs one line that begins with requires-python = ">={minimum}"',
		)])
	return text


def _locked(source: py_lib_py_module.CommittedFiles) -> _Locked:
	declarations = _declared_packages(source.root)
	lock = ""
	try:
		lock = committed(source, name=_LOCKFILE_NAME)
		pins = _python_pins(lock, declarations=declarations)
	except DependencyError as exc:
		asked = {distribution_name(item.name) for item in declarations}
		held = [re.split("[<>=!~]", token)[0] for token in _declared_tokens(lock) or ()]
		raise dependency_py_module.unresolved(
			_LOCKFILE_NAME, problem=str(exc), choice=_PYTHON, taken_out=[name for name in held if name not in asked],
		) from exc
	return _Locked(declarations=declarations, pins=pins)


PACKAGES = dependency_py_module.PackageSet(
	folder=".venv", lockfile=_LOCKFILE_NAME,
	problem=lambda root: _python_problem(root, locked=_locked(py_lib_py_module.CommittedFiles(root=root))),
)


def _environment(root: Path, *, locked: _Locked) -> dependency_py_module.Repair | None:
	if not _python_problem(root, locked=locked):
		return None

	def build() -> list[str]:
		_install_python(root, locked=locked)
		return [PACKAGES.folder]

	return build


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
	# Check the Python used to create this environment when it is known.
	return _base_python(root) or Path(sys.executable)


def _check_python_venv(root: Path) -> tuple[str, str]:
	python = _machine_python(root)
	try:
		missing = _missing_modules(python, names=(_VENV_MODULE,))
	except (OSError, RuntimeError) as exc:
		return "warn", f"Could not ask {python} about venv: {exc}"
	if missing:
		return "warn", f"{python} lacks venv; install it {operating_system_py_module.HOW_TO_INSTALL}"
	return "ok", f"{python} has venv"


def _check_venv(root: Path, *, locked: _Locked) -> tuple[str, str]:
	if problem := _python_problem(root, locked=locked):
		return "fail", f"{problem}. Run {py_cli_py_module.before_install('install_dependencies_py_script')}"
	return "ok", f".venv current with {len(_requirement_tokens(locked.declarations))} declared requirement(s)"


def needs(source: py_lib_py_module.CommittedFiles) -> list[dependency_py_module.Need]:
	root = source.root

	def minimum(file: str) -> str:
		return machineai_py_module.minimum(root, name=_PYTHON, file=file)

	version = dependency_py_module.shared_file(source, file=_VERSION_FILE, text=lambda _: minimum(_VERSION_FILE) + "\n")

	def within_reach(folder: Path) -> dict[str, str]:
		# Once a commit holds the number, an older Python starts no command here, not even one that takes the number back.
		texts = version.resolve(folder)
		if said := py_entry.below_the_floor(sys.version_info, held=texts[_VERSION_FILE]):
			raise DependencyError(said)
		return texts

	return [
		dependency_py_module.Need(name="python venv", check=lambda _: _check_python_venv(root)),
		dependency_py_module.Need(name="launcher", check=lambda _: py_cli_py_module.check_launcher(source)),
		replace(version, resolve=within_reach),
		dependency_py_module.shared_file(
			source, file=_PYPROJECT, text=lambda held: _with_minimum(held, minimum=minimum(_PYPROJECT)),
		),
		dependency_py_module.Need(
			name="venv", read=lambda: _locked(source),
			choice=_PYTHON, resolve=lambda folder: _resolve_packages(folder, declarations=_declared_packages(root)),
			check=lambda locked: _check_venv(root, locked=locked),
			prepare=lambda locked, _: _environment(root, locked=locked), packages=PACKAGES,
		),
		# A timer or a service starts from this file. A new `.venv` comes without it.
		dependency_py_module.kept_file(
			source, file=py_cli_py_module.LOCAL_LAUNCHER, text=lambda: committed(source, name=py_cli_py_module.LAUNCHER),
		),
	]
