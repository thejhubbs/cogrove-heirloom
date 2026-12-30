import json
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import command_py_module
import dependency_py_module
from install_dependencies_py_module import InstallDependenciesError, committed, replacing
import py_lib_py_module
import ts_module_py_module


_HOOK = "`@Ts - Provides a Heading Hook - Introduces Ts Dependencies`"
_NAME = re.compile(r"(?:@[\w~-][\w.~-]*/)?[A-Za-z0-9~][\w.~-]*")
NODE_PACKAGE_FILE_NAME = "package.json"
NODE_LOCKFILE_NAME = "package-lock.json"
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


def _node_pins(
	folder: Path, *, source: py_lib_py_module.CommittedFiles, declarations: list[dependency_py_module.Requirement], floors: dict[str, tuple[int, ...]],
) -> dict:
	manifest = committed(source, name=NODE_PACKAGE_FILE_NAME)
	if manifest != _package_json_text(npm_ranges(declarations), floors=floors):
		raise InstallDependenciesError(f"{NODE_PACKAGE_FILE_NAME}, which the declarations change")
	lock = committed(source, name=NODE_LOCKFILE_NAME)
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


def _floors(root: Path) -> dict[str, tuple[int, ...]]:
	return command_py_module.minimums(root, names=(_NODE, _NPM))


def resolve_packages(folder: Path, *, source: py_lib_py_module.CommittedFiles) -> None:
	declarations = declared_packages(source.root)
	floors = _floors(source.root)
	_write_package_json(folder, text=_package_json_text(npm_ranges(declarations), floors=floors))
	if NODE_LOCKFILE_NAME in source.paths:
		(folder / NODE_LOCKFILE_NAME).write_text(committed(source, name=NODE_LOCKFILE_NAME), encoding="utf-8")
	_run_npm(folder, args=["install", "--package-lock-only", "--ignore-scripts", *_NPM_OPTIONS])
	_read_node_lock(folder)


def _node_version(root: Path, *, floor: tuple[int, ...] | None, check_only: bool) -> list[str]:
	if not floor:
		return []
	path = root / _NODE_VERSION_FILE
	if path.is_symlink() or (path.exists() and not path.is_file()):
		raise InstallDependenciesError(f"{_NODE_VERSION_FILE} must be a regular file")
	expected = _dotted(floor) + "\n"
	if path.is_file() and path.read_text(encoding="utf-8") == expected:
		return []
	if not check_only:
		path.write_text(expected, encoding="utf-8", newline="\n")
	return [_NODE_VERSION_FILE]


def _configuration(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	root = request.root
	floor = command_py_module.minimums(root, names=(_NODE,)).get(_NODE)

	def apply(_):
		written = [] if request.heirloom else _node_version(root, floor=floor, check_only=False)
		ts_module_py_module.write_tsconfig_paths(root, paths=request.source.paths)
		return {"version_files_written": written}

	return dependency_py_module.Repair(apply=apply, shared=lambda: _node_version(root, floor=floor, check_only=True))


def _pins(
	folder: Path, *, source: py_lib_py_module.CommittedFiles, declarations: list[dependency_py_module.Requirement],
	floors: dict[str, tuple[int, ...]],
) -> dict:
	try:
		return _node_pins(folder, source=source, declarations=declarations, floors=floors)
	except InstallDependenciesError as exc:
		detail = _node_detail(str(exc), declarations=declarations)
		raise InstallDependenciesError(
			f"{detail}. Have the author run pycli install_dependencies_py_script --resolve npm and commit the choices."
		) from exc


def _environment(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	root, folder = request.root, request.folder
	declarations = declared_packages(root)
	ranges = npm_ranges(declarations)
	floors = _floors(root)
	pins = _pins(folder, source=request.source, declarations=declarations, floors=floors)
	update = _installed_node_problem(root, folder=folder, pins=pins)

	def stage():
		if update:
			_run_npm(folder, args=["ci", *_NPM_OPTIONS])
			if problem := _node_problem(folder, pins=pins):
				raise InstallDependenciesError(_node_detail(problem, declarations=declarations, pins=pins))
		elif _engines(floors):
			# ls checks the packages, but only the installer enforces engines.
			_run_npm(folder, args=["ci", "--dry-run", "--offline", "--ignore-scripts", *_NPM_OPTIONS])

	def apply(stack):
		if update:
			stack.enter_context(replacing(root / "node_modules", folder=folder))
			(folder / "node_modules").mkdir(exist_ok=True)
			(folder / "node_modules").rename(root / "node_modules")
		return {"npm_declared": ranges, "package_json_written": False}

	return dependency_py_module.Repair(apply=apply, stage=stage, changes_packages=bool(update))


def _verify(root: Path, *, declarations: list[dependency_py_module.Requirement], floors: dict[str, tuple[int, ...]]) -> None:
	with TemporaryDirectory() as directory:
		folder = Path(directory)
		pins = _pins(folder, source=py_lib_py_module.CommittedFiles(root=root), declarations=declarations, floors=floors)
		if problem := _installed_node_problem(root, folder=folder, pins=pins):
			raise InstallDependenciesError(_node_detail(problem, declarations=declarations, pins=pins))


def verify_packages(root: Path) -> None:
	_verify(root, declarations=declared_packages(root), floors=_floors(root))


def _check_node_modules(root: Path) -> tuple[str, str]:
	import py_py_module

	declarations = declared_packages(root)
	floors = _floors(root)
	if shutil.which("npm") is None:
		return "warn", "npm is not on PATH. Rerun the check where npm can inspect node_modules/"
	try:
		_verify(root, declarations=declarations, floors=floors)
	except InstallDependenciesError as exc:
		return "fail", f"{exc}. Run {py_py_module.before_install('install_dependencies_py_script')}"
	return "ok", "node_modules/ matches the committed package-lock.json"


def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	if isinstance(request, dependency_py_module.Installation):
		request.prepare(lambda: _configuration(request))
		request.prepare(lambda: _environment(request))
		return
	request.check("node modules", run=lambda: _check_node_modules(request.root))
