import json
import re
import shutil
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import command_py_module
import dependency_py_module
from dependency_py_module import DependencyError, committed, replacing
import machineai_py_module
import py_lib_py_module
import py_py_module
import ts_module_py_module


_HOOK = "`@Ts - Provides a Heading Hook - Introduces Ts Dependencies`"
_NAME = re.compile(r"(?:@[\w~-][\w.~-]*/)?[A-Za-z0-9~][\w.~-]*")
_NODE_PACKAGE_FILE_NAME = "package.json"
_NODE_LOCKFILE_NAME = "package-lock.json"
_NODE_VERSION_FILE = ".nvmrc"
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


def declared_packages(root: Path) -> list[dependency_py_module.Requirement]:
	def read(answer, group):
		items = []
		for entry in dependency_py_module.entries(answer, group=group):
			if not _NAME.fullmatch(entry.name):
				raise ValueError(f"{entry.path} needs an H4 with a valid name under Npm Packages, got {entry.name!r}")
			# A range such as >=1.2 <2 needs its space.
			specifier = " ".join(entry.value.split())
			if specifier and any(not _NPM_RANGE.fullmatch(part.strip()) for part in specifier.split("||")):
				raise ValueError(f"{entry.path} declares {entry.name} with an invalid npm range {specifier!r}")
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


def _dotted(floor: tuple[int, ...]) -> str:
	return ".".join(str(part) for part in floor)


def npm_ranges(declarations: list[dependency_py_module.Requirement]) -> dict[str, str]:
	given: dict[str, list[dependency_py_module.Requirement]] = {}
	for package in declarations:
		given.setdefault(package.name, []).append(package)
	ranges: dict[str, str] = {}
	conflicts: list[str] = []
	for name in sorted(given):
		held = {package.value or _ANY_VERSION for package in given[name]}
		if len(held) == 1:
			(ranges[name],) = held
			continue
		conflicts.append(
			f"{name} is given "
			+ " and ".join(f"{package.value or _ANY_VERSION} by {package.path}" for package in given[name])
		)
	if conflicts:
		raise DependencyError(
			"Each npm package takes one range, and "
			+ "; ".join(conflicts)
			+ ". Give each one range in every file that declares it."
		)
	return ranges


def _floors(root: Path, *, names: tuple[str, ...]) -> dict[str, tuple[int, ...]]:
	return command_py_module.minimums(machineai_py_module.declared_commands(root), names=names)


@dataclass(frozen=True, kw_only=True)
class _Declared:
	# `package.json` gives the packages beside the minimums of node and npm.
	packages: list[dependency_py_module.Requirement]
	ranges: dict[str, str]
	engines: dict[str, str]


def _declared(root: Path) -> _Declared:
	packages = declared_packages(root)
	return _Declared(
		packages=packages, ranges=npm_ranges(packages),
		engines={name: ">=" + _dotted(floor) for name, floor in _floors(root, names=(_NODE, _NPM)).items()},
	)


def _package_json_text(declared: _Declared) -> str:
	# The way npm writes it: npm writes the lockfile with the indent and line
	# ending it finds here.
	package = dict(_PACKAGE_JSON_HEAD)
	if declared.engines:
		package["engines"] = declared.engines
	package["devDependencies"] = declared.ranges
	return json.dumps(package, indent=2, ensure_ascii=False) + "\n"


def _npm() -> str:
	npm = shutil.which("npm")
	if npm is None:
		raise DependencyError("npm is not on PATH; install Node.js")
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
		raise DependencyError(f"npm ls exits {result.returncode}: {result.stderr.strip()[-500:] or 'no tree'}")
	issues = tree.get("problems") or []
	if issues:
		more = f", and {len(issues) - 1} more" if len(issues) > 1 else ""
		raise DependencyError(f"npm ls finds {issues[0].replace(str(folder) + '/', '')}{more}")
	if result.returncode:
		raise DependencyError(f"npm ls exits {result.returncode}: {result.stderr.strip()[-500:] or 'no details'}")
	return tree


def _node_pins(folder: Path, *, source: py_lib_py_module.CommittedFiles, declared: _Declared) -> dict:
	manifest = committed(source, name=_NODE_PACKAGE_FILE_NAME)
	if manifest != _package_json_text(declared):
		raise DependencyError(f"{_NODE_PACKAGE_FILE_NAME}, which the declarations change")
	lock = committed(source, name=_NODE_LOCKFILE_NAME)
	(folder / _NODE_PACKAGE_FILE_NAME).write_text(manifest, encoding="utf-8")
	(folder / _NODE_LOCKFILE_NAME).write_text(lock, encoding="utf-8")
	return _read_node_lock(folder)


def _read_node_lock(folder: Path) -> dict:
	manifest = json.loads((folder / _NODE_PACKAGE_FILE_NAME).read_bytes())
	try:
		packages = json.loads((folder / _NODE_LOCKFILE_NAME).read_bytes())["packages"]
		entry = packages[""]
		if any(entry.get(key, {}) != manifest.get(key, {}) for key in ("name", "devDependencies", "engines")):
			raise DependencyError(f"{_NODE_LOCKFILE_NAME} was resolved from a different {_NODE_PACKAGE_FILE_NAME}")
		del packages[""]
		if any(not isinstance(item, dict) or not item.get("version") for item in packages.values()):
			raise DependencyError(f"{_NODE_LOCKFILE_NAME} needs a version for every package")
	except (KeyError, TypeError, AttributeError, ValueError) as exc:
		raise DependencyError(f"Could not read {_NODE_LOCKFILE_NAME}: {exc}") from exc
	try:
		_npm_tree(folder, locked=True)
	except DependencyError as exc:
		raise DependencyError(
			f"{_NODE_LOCKFILE_NAME}, which does not lock what {_NODE_PACKAGE_FILE_NAME} asks for ({exc})"
		) from exc
	return packages


def _node_problem(folder: Path, *, pins: dict) -> str | None:
	# npm knows which optional packages apply here. The same name may have
	# several versions in different folders, so match by installation path.
	try:
		tree = _npm_tree(folder, locked=False)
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
		return [item for item in names if item not in (_NODE_PACKAGE_FILE_NAME, "node_modules")]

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
		raise DependencyError(f"{command_line} failed: {output.strip()[-2000:]}")


def _resolve_packages(folder: Path, *, source: py_lib_py_module.CommittedFiles) -> None:
	(folder / _NODE_PACKAGE_FILE_NAME).write_text(_package_json_text(_declared(source.root)), encoding="utf-8")
	if _NODE_LOCKFILE_NAME in source.paths:
		(folder / _NODE_LOCKFILE_NAME).write_text(committed(source, name=_NODE_LOCKFILE_NAME), encoding="utf-8")
	_run_npm(folder, args=["install", "--package-lock-only", "--ignore-scripts", *_NPM_OPTIONS])
	_read_node_lock(folder)


# ---------------------------------------------------------------------------
# What `@Ts` looks after
# ---------------------------------------------------------------------------

def _version_file(root: Path) -> dict[str, str]:
	floors = _floors(root, names=(_NODE,))
	return {_NODE_VERSION_FILE: _dotted(floors[_NODE]) + "\n"} if _NODE in floors else {}


def _pins(folder: Path, *, source: py_lib_py_module.CommittedFiles, declared: _Declared) -> dict:
	try:
		return _node_pins(folder, source=source, declared=declared)
	except DependencyError as exc:
		detail = _node_detail(str(exc), declarations=declared.packages)
		raise DependencyError(
			f"{detail}. Have the author run pycli install_dependencies_py_script --resolve npm and commit the choices."
		) from exc


def _environment(
	source: py_lib_py_module.CommittedFiles, *, declared: _Declared, folder: Path
) -> dependency_py_module.Repair:
	root = source.root
	pins = _pins(folder, source=source, declared=declared)
	update = _installed_node_problem(root, folder=folder, pins=pins)

	def stage() -> None:
		if update:
			_run_npm(folder, args=["ci", *_NPM_OPTIONS])
			if problem := _node_problem(folder, pins=pins):
				raise DependencyError(_node_detail(problem, declarations=declared.packages, pins=pins))
		elif declared.engines:
			# ls checks the packages, but only the installer enforces engines.
			_run_npm(folder, args=["ci", "--dry-run", "--offline", "--ignore-scripts", *_NPM_OPTIONS])

	def apply(undo: ExitStack) -> list[str]:
		if not update:
			return []
		undo.enter_context(replacing(root / "node_modules", folder=folder))
		(folder / "node_modules").mkdir(exist_ok=True)
		(folder / "node_modules").rename(root / "node_modules")
		return ["node_modules"]

	return dependency_py_module.Repair(stage=stage, apply=apply, changes_packages=bool(update))


def _verify(source: py_lib_py_module.CommittedFiles, *, declared: _Declared) -> None:
	with TemporaryDirectory() as directory:
		folder = Path(directory)
		pins = _pins(folder, source=source, declared=declared)
		if problem := _installed_node_problem(source.root, folder=folder, pins=pins):
			raise DependencyError(_node_detail(problem, declarations=declared.packages, pins=pins))


def _verify_packages(root: Path) -> None:
	_verify(py_lib_py_module.CommittedFiles(root=root), declared=_declared(root))


PACKAGES = dependency_py_module.PackageSet(
	name="npm", files=(_NODE_PACKAGE_FILE_NAME, _NODE_LOCKFILE_NAME), choose=_resolve_packages, verify=_verify_packages,
)


def _check_node_modules(source: py_lib_py_module.CommittedFiles, *, declared: _Declared) -> tuple[str, str]:
	if shutil.which("npm") is None:
		return "warn", "npm is not on PATH. Rerun the check where npm can inspect node_modules/"
	try:
		_verify(source, declared=declared)
	except DependencyError as exc:
		return "fail", f"{exc}. Run {py_py_module.before_install('install_dependencies_py_script')}"
	return "ok", "node_modules/ matches the committed package-lock.json"


def needs(source: py_lib_py_module.CommittedFiles) -> list[dependency_py_module.Need]:
	root = source.root
	return [
		dependency_py_module.kept_files(root, name="node version file", expected=lambda: _version_file(root)),
		dependency_py_module.kept_files(
			root, name="typescript path map", expected=lambda: ts_module_py_module.tsconfig_paths(source.paths), shared=False,
		),
		dependency_py_module.Need(
			name="node modules", read=lambda: _declared(root), packages=PACKAGES,
			check=lambda declared: _check_node_modules(source, declared=declared),
			prepare=lambda declared, folder: _environment(source, declared=declared, folder=folder),
		),
	]
