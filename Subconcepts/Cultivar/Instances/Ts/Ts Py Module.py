import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import dependency_py_module
from dependency_py_module import DependencyError, committed
import machineai_py_module
import py_cli_py_module
import py_lib_py_module
import ts_module_py_module
import version_control_py_module


_HOOK = "`@Ts - Provides a Heading Hook - Introduces Ts Dependencies`"
_NAME = re.compile(r"(?:@[\w~-][\w.~-]*/)?[A-Za-z0-9~][\w.~-]*")
_NODE_PACKAGE_FILE_NAME = "package.json"
_NODE_LOCKFILE_NAME = "package-lock.json"
# Each `@Command` whose floor `package.json` gives under `engines`.
_NODE = "node"
_NPM = "npm"
_NPM_VERSION = r"v?(?:\d+|[xX*])(?:\.(?:\d+|[xX*])){0,2}(?:-[\w.-]+)?(?:\+[\w.-]+)?"
_NPM_BOUND = rf"(?:(?:[<>]=?|~>?|=|\^) ?)?{_NPM_VERSION}"
_NPM_RANGE = re.compile(rf"(?:{_NPM_VERSION} - {_NPM_VERSION}|{_NPM_BOUND}(?: {_NPM_BOUND})*)")
_NPM_OPTIONS = ["--include=dev", "--engine-strict", "--no-audit", "--no-fund"]
# The name is fixed, so the lockfile npm writes is the same in a `@Folder` of
# any name.
_PACKAGE_JSON_HEAD = {"name": "grove", "private": True, "type": "module"}
_ANY_VERSION = "*"


def _declared_packages(root: Path) -> list[dependency_py_module.Requirement]:
	def read(answer, group):
		items = []
		for entry in dependency_py_module.entries(answer, group=group):
			if not _NAME.fullmatch(entry.name):
				raise ValueError(f"needs an H4 with a valid name under Npm Packages, got {entry.name!r}")
			# A range such as >=1.2 <2 needs its space.
			specifier = " ".join(entry.value.split())
			if specifier and any(not _NPM_RANGE.fullmatch(part.strip()) for part in specifier.split("||")):
				raise ValueError(f"declares {entry.name} with an invalid npm range {specifier!r}")
			items.append(replace(entry, value=specifier))
		return items

	return dependency_py_module.read_group(
		root, hook=_HOOK, kinds=("Npm Packages",), kind="Npm Packages", read=read,
	)


def _node_detail(detail: str, *, declarations: list[dependency_py_module.Requirement], pins: dict | None = None) -> str:
	files = [item for item in declarations if item.name in detail]
	if not files:
		files = declarations
	versions = {path.removeprefix("node_modules/"): item["version"] for path, item in (pins or {}).items()}
	who = ", ".join(f"{item.name}@{versions.get(item.name, item.value or '*')} ({item.path})" for item in files)
	return f"{detail}. Required here: {who}" if who else detail


def _npm_ranges(declarations: list[dependency_py_module.Requirement]) -> dict[str, str]:
	given: dict[str, list[dependency_py_module.Requirement]] = {}
	for package in declarations:
		given.setdefault(package.name, []).append(package)
	ranges: dict[str, str] = {}
	conflicts: list[dependency_py_module.Problem] = []
	for name, packages in sorted(given.items()):
		held = {package.value or _ANY_VERSION for package in packages}
		if len(held) == 1:
			(ranges[name],) = held
			continue
		asked = " and ".join(f"{package.value or _ANY_VERSION} by {package.path}" for package in packages)
		conflicts.append((packages[0].path, packages[0].line, f"{name} is given {asked}. Give it one range in every file"))
	if conflicts:
		raise dependency_py_module.DeclarationError(conflicts)
	return ranges


def _package_json(root: Path) -> str:
	# The way npm writes it: npm writes the lockfile with the indent and line
	# ending it finds here.
	package = {
		**_PACKAGE_JSON_HEAD,
		"engines": {name: f">={machineai_py_module.minimum(root, name=name, file=_NODE_PACKAGE_FILE_NAME)}" for name in (_NODE, _NPM)},
		"devDependencies": _npm_ranges(_declared_packages(root)),
	}
	return json.dumps(package, indent=2, ensure_ascii=False) + "\n"


def _npm() -> str:
	npm = shutil.which("npm")
	if npm is None:
		raise DependencyError("npm is not on PATH; install Node.js")
	return npm


def _npm_tree(folder: Path, *, lock_only: bool) -> dict:
	args = ["ls", "--all", "--include=dev", "--json", "--package-lock-only" if lock_only else "--long"]
	result = subprocess.run(
		[_npm(), *args], cwd=str(folder), capture_output=True, text=True,
		encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
	)
	try:
		tree = json.loads(result.stdout)
	except json.JSONDecodeError:
		tree = None
	if not isinstance(tree, dict):
		raise DependencyError(f"npm ls exits {result.returncode}: {result.stderr.strip()[-500:] or 'no tree'}")
	issues = tree.get("problems") or []
	if issues:
		more = f", and {len(issues) - 1} more" if len(issues) > 1 else ""
		raise DependencyError(f"npm ls finds {issues[0].replace(str(folder) + '/', '')}{more}")
	if result.returncode:
		raise DependencyError(f"npm ls exits {result.returncode}: {result.stderr.strip()[-500:] or 'no details'}")
	return tree


def _node_pins(lock: str, *, manifest: str) -> dict:
	try:
		packages = json.loads(lock)["packages"]
		entry, asked = packages.pop(""), json.loads(manifest)
		if any(entry.get(key, {}) != asked[key] for key in ("name", "devDependencies", "engines")):
			raise DependencyError(f"{_NODE_LOCKFILE_NAME} is out of step with the declarations")
		if any(not isinstance(item, dict) or not item.get("version") for item in packages.values()):
			raise DependencyError(f"{_NODE_LOCKFILE_NAME} needs a version for every package")
	except (KeyError, TypeError, AttributeError, ValueError) as exc:
		raise DependencyError(f"Could not read {_NODE_LOCKFILE_NAME}: {exc}") from exc
	return packages


def _node_problem(folder: Path, *, pins: dict) -> str | None:
	# npm knows which optional packages apply here. The same name may have
	# several versions in different folders, so match by installation path.
	try:
		tree = _npm_tree(folder, lock_only=False)
	except DependencyError as exc:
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
			problems.append(f"{path} installed at {present[path]}, missing from {_NODE_LOCKFILE_NAME}")
		elif path not in present:
			if not pins[path].get("optional"):
				problems.append(f"{path} missing, locked at {pins[path]['version']}")
		elif present[path] != pins[path]["version"]:
			problems.append(f"{path} installed at {present[path]}, locked at {pins[path]['version']}")
	return ", ".join(problems) or None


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
		raise DependencyError(f"{command_line} failed: {output.strip()[-2000:]}")


@dataclass(frozen=True, kw_only=True)
class _Locked:
	# What the pages ask for, the versions the author chose for it, and the two files that tell npm.
	declarations: list[dependency_py_module.Requirement]
	pins: dict[str, dict]
	files: dict[str, str]


def _write_for_npm(folder: Path, *, locked: _Locked) -> None:
	for name, text in locked.files.items():
		(folder / name).write_text(text, encoding="utf-8")


def _resolve_packages(folder: Path, *, source: py_lib_py_module.CommittedFiles) -> dict[str, str]:
	manifest = _package_json(source.root)
	(folder / _NODE_PACKAGE_FILE_NAME).write_text(manifest, encoding="utf-8")
	if _NODE_LOCKFILE_NAME in source.paths:
		held = version_control_py_module.file_bytes_at(_NODE_LOCKFILE_NAME, commit=source.commit, root=source.root)
		(folder / _NODE_LOCKFILE_NAME).write_bytes(held)
	_run_npm(folder, args=["install", "--package-lock-only", "--ignore-scripts", *_NPM_OPTIONS])
	lock = (folder / _NODE_LOCKFILE_NAME).read_text(encoding="utf-8")
	_node_pins(lock, manifest=manifest)
	_npm_tree(folder, lock_only=True)
	return {_NODE_LOCKFILE_NAME: lock}


# ---------------------------------------------------------------------------
# What `@Ts` looks after
# ---------------------------------------------------------------------------

def _unresolved(problem: str, *, declarations: list[dependency_py_module.Requirement]) -> dependency_py_module.DeclarationError:
	return dependency_py_module.unresolved(
		_NODE_LOCKFILE_NAME, problem=_node_detail(problem, declarations=declarations), choice=_NPM,
	)


def _locked(source: py_lib_py_module.CommittedFiles) -> _Locked:
	declarations = _declared_packages(source.root)
	manifest = _package_json(source.root)
	try:
		lock = committed(source, name=_NODE_LOCKFILE_NAME)
		pins = _node_pins(lock, manifest=manifest)
	except DependencyError as exc:
		raise _unresolved(str(exc), declarations=declarations) from exc
	files = {_NODE_PACKAGE_FILE_NAME: manifest, _NODE_LOCKFILE_NAME: lock}
	return _Locked(declarations=declarations, pins=pins, files=files)


def _installed_problem(root: Path, *, locked: _Locked) -> str | None:
	# A linked node_modules can look entirely extraneous to npm when a
	# tool writes its cache. Its hidden lock can also mask a changed version.
	# Give npm just the installed manifests in their actual arrangement.
	def skip(path: str, names: list[str]) -> list[str]:
		name = Path(path).name
		if name == PACKAGES.folder or name.startswith("@"):
			return [item for item in names if item.startswith(".")]
		return [item for item in names if item not in (_NODE_PACKAGE_FILE_NAME, PACKAGES.folder)]

	# The author cannot help a `@Machine` that lacks npm.
	_npm()
	with TemporaryDirectory() as directory:
		folder = Path(directory)
		_write_for_npm(folder, locked=locked)
		try:
			_npm_tree(folder, lock_only=True)
		except DependencyError as exc:
			problem = f"{_NODE_LOCKFILE_NAME} does not lock what {_NODE_PACKAGE_FILE_NAME} asks for ({exc})"
			raise _unresolved(problem, declarations=locked.declarations) from exc
		installed = root / PACKAGES.folder
		if installed.is_dir():
			shutil.copytree(installed, folder / PACKAGES.folder, symlinks=True, ignore=skip)
			problem = _node_problem(folder, pins=locked.pins)
		else:
			problem = "no node_modules/" if locked.pins else None
	return problem and _node_detail(problem, declarations=locked.declarations, pins=locked.pins)


PACKAGES = dependency_py_module.PackageSet(
	folder="node_modules", lockfile=_NODE_LOCKFILE_NAME,
	problem=lambda root: _installed_problem(root, locked=_locked(py_lib_py_module.CommittedFiles(root=root))),
)


def _environment(root: Path, *, locked: _Locked, folder: Path) -> dependency_py_module.Repair | None:
	problem = _installed_problem(root, locked=locked)
	_write_for_npm(folder, locked=locked)
	if not problem:
		# ls checks the packages, but only the installer enforces engines.
		_run_npm(folder, args=["ci", "--dry-run", "--offline", "--ignore-scripts", *_NPM_OPTIONS])
		return None
	_run_npm(folder, args=["ci", *_NPM_OPTIONS])
	if problem := _node_problem(folder, pins=locked.pins):
		raise DependencyError(_node_detail(problem, declarations=locked.declarations, pins=locked.pins))
	fetched = folder / PACKAGES.folder
	fetched.mkdir(exist_ok=True)

	def move() -> list[str]:
		fetched.rename(root / PACKAGES.folder)
		return [PACKAGES.folder]

	return move


def _check_node_modules(root: Path, *, locked: _Locked) -> tuple[str, str]:
	if shutil.which("npm") is None:
		return "warn", "npm is not on PATH. Rerun the check where npm can inspect node_modules/"
	if problem := _installed_problem(root, locked=locked):
		return "fail", f"{problem}. Run {py_cli_py_module.before_install('install_dependencies_py_script')}"
	return "ok", "node_modules/ matches the committed package-lock.json"


def needs(source: py_lib_py_module.CommittedFiles) -> list[dependency_py_module.Need]:
	root = source.root
	return [
		dependency_py_module.shared_file(
			source, file=".nvmrc", text=lambda _: machineai_py_module.minimum(root, name=_NODE, file=".nvmrc") + "\n",
		),
		dependency_py_module.shared_file(
			source, file=_NODE_PACKAGE_FILE_NAME, text=lambda _: _package_json(root), choice=_NPM,
			# By a pattern, since somebody can have broken the JSON by hand.
			names=lambda text: re.findall(r'"([^"]+)": "', text),
		),
		dependency_py_module.kept_file(
			source, file=ts_module_py_module.PATH_MAP, text=lambda: ts_module_py_module.tsconfig_paths(source.paths),
		),
		dependency_py_module.Need(
			name="node modules", read=lambda: _locked(source),
			choice=_NPM, resolve=lambda folder: _resolve_packages(folder, source=source),
			check=lambda locked: _check_node_modules(root, locked=locked),
			prepare=lambda locked, folder: _environment(root, locked=locked, folder=folder), packages=PACKAGES,
		),
	]
