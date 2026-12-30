import fcntl
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TextIO

import py_bootstrap

import dependency_py_module
import heading_hook_py_module
import orchard_py_module
import py_lib_py_module
import version_control_py_module


class InstallDependenciesError(RuntimeError):
	pass


class NeedsBasePython(Exception):
	# `@Install Dependencies Py Script` catches this and starts again under the
	# base interpreter.
	pass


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
			+ ". Put packages under Introduces Py Dependencies or Introduces Ts Dependencies and ignore lines under Version Control in "
			"Introduces MachineAI Dependencies on shared files. Declare peers in Introduces CoGrove Dependencies. "
			"Remove the emptied files and run pycli install_what_arrived_py_script again. Nothing has been written."
		)


def _refuse_unmoved_exclusions(source: py_lib_py_module.CommittedFiles) -> None:
	# A local consumer can survive a sync that moved the provider. Rebuilding
	# the files without that answer could put a private path back into history.
	from mdai_file_py_module import MdaiFile

	previous = " - Provides a Heading Hook - Keeps Files Out of Version Control"
	unmoved = []
	for path in version_control_py_module.paths_containing(previous, commit=source.commit, pattern="*.mdai", root=source.root):
		document = MdaiFile.from_text(source.read_text(source.root / path))
		sections = list(document.mdai_body_sections)
		while sections:
			section = sections.pop()
			lines = section.mdai_heading_body_text_lines
			if lines and lines[0].strip().endswith(f"{previous}`"):
				unmoved.append(path)
				break
			sections.extend(section.mdai_headings)
	if unmoved:
		raise InstallDependenciesError(
			"Update the ignore declarations in " + ", ".join(unmoved)
			+ " to Version Control under Introduces MachineAI Dependencies. "
			"The install has written nothing."
		)


def committed(source: py_lib_py_module.CommittedFiles, *, name: str) -> str:
	try:
		return source.read_text(source.root / name)
	except FileNotFoundError as exc:
		raise InstallDependenciesError(f"{name}, which is missing at {source.commit[:12]}") from exc


def verify_packages(root: Path, *, packages: str) -> None:
	try:
		if packages == "python":
			import py_py_module

			py_py_module.verify_packages(root)
		elif packages == "npm":
			import ts_py_module

			ts_py_module.verify_packages(root)
		else:
			raise ValueError(f"Expected python or npm, got {packages!r}")
	except ValueError as exc:
		raise InstallDependenciesError(str(exc)) from exc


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
			verify_packages(root, packages=packages)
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
def replacing(path: Path, *, folder: Path) -> Iterator[None]:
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


def _shared_changes(request: dependency_py_module.Installation) -> list[str]:
	changes = []
	for repair in request.repairs:
		if repair.shared is not None:
			try:
				changes.extend(repair.shared())
			except Exception as exc:
				request.problems.append(str(exc) or type(exc).__name__)
	if request.heirloom:
		request.problems.extend(f"{name}, which the declarations change" for name in changes)
	if request.problems:
		raise InstallDependenciesError(" | ".join(dict.fromkeys(request.problems)) + " The install has written nothing.")
	if changes:
		_refuse_unmoved_exclusions(request.source)
		_protect_drafts(request.source, names=changes)
	return changes


def _apply(request: dependency_py_module.Installation) -> dict:
	_shared_changes(request)
	if request.restart:
		raise NeedsBasePython()
	for repair in request.repairs:
		if repair.stage is not None:
			repair.stage()
	result = {"mode": "lock"}
	with ExitStack() as replacing:
		if any(repair.changes_packages for repair in request.repairs):
			replacing.enter_context(changing_packages(request.root))
		# A draft can arrive while preparing a replacement or waiting for other users.
		_shared_changes(request)
		# Seed the local files before changing either installation.
		for repair in sorted(request.repairs, key=lambda item: item.changes_packages):
			for key, value in repair.apply(replacing).items():
				if key not in result:
					result[key] = value
				elif isinstance(result[key], list) and isinstance(value, list):
					result[key].extend(value)
				else:
					raise InstallDependenciesError(f"More than one provider supplied {key!r}")
	return result


def install(root: Path | None = None) -> dict:
	root = _root(root)
	_refuse_unmoved_files(root)
	with TemporaryDirectory(dir=root / ".cache" if (root / ".cache").is_dir() else root) as directory:
		request = dependency_py_module.Installation(root=root, folder=Path(directory), heirloom=_in_heirloom(root))
		with heading_hook_py_module.one_scan():
			dependency_py_module.manage(request)
		try:
			return _apply(request)
		except (OSError, ValueError) as exc:
			raise InstallDependenciesError(str(exc)) from exc


# ---------------------------------------------------------------------------
# Choosing package versions
# ---------------------------------------------------------------------------

def _saved_shared_files(root: Path) -> dict[str, bytes]:
	files = {}
	for path in version_control_py_module.listed_paths(name="*.mdai", root=root):
		if py_lib_py_module.is_artifact_path(path):
			continue
		file = root / path
		if file.is_symlink():
			raise InstallDependenciesError(f"Cannot resolve from a symbolic link: {path}")
		if file.is_file():
			files[path] = file.read_bytes()
	return files


def _protect_drafts(source: py_lib_py_module.CommittedFiles, *, names: list[str]) -> None:
	# The saved file can match the commit while the index holds another version.
	drafts = set(version_control_py_module.uncommitted_paths(root=source.root, tracked_only=True))
	for name in names:
		path = source.root / name
		held = source.read_text(path).encode("utf-8") if name in source.paths else None
		if name in drafts or path.is_symlink() or path.is_dir() or (path.read_bytes() if path.is_file() else None) != held:
			raise InstallDependenciesError(f"{name} has uncommitted changes. Writing it would replace them.")


def resolve(root: Path | None = None, *, packages: str) -> dict:
	import py_py_module
	import ts_py_module

	root = _root(root)
	if packages not in ("python", "npm", "both"):
		raise InstallDependenciesError("Choose --resolve python, npm or both")
	if _in_heirloom(root):
		raise InstallDependenciesError("Resolve in the author’s `@Grove`. An `@Heirloom` takes the committed versions.")
	_refuse_unmoved_files(root)
	source = py_lib_py_module.CommittedFiles(root=root)
	names = []
	if packages != "npm":
		names.append(py_py_module.LOCKFILE_NAME)
	if packages != "python":
		names.extend([ts_py_module.NODE_PACKAGE_FILE_NAME, ts_py_module.NODE_LOCKFILE_NAME])
	_protect_drafts(source, names=names)
	with TemporaryDirectory(dir=root / ".cache" if (root / ".cache").is_dir() else root) as directory:
		folder = Path(directory)
		with heading_hook_py_module.one_scan(shared_files=_saved_shared_files(root)):
			try:
				problems = dependency_py_module.declaration_problems()
				if problems:
					raise InstallDependenciesError(" | ".join(f"{path}:{line}: {why}" for path, line, why in problems))
				if packages != "npm":
					py_py_module.resolve_packages(folder, source=source)
				if packages != "python":
					ts_py_module.resolve_packages(folder, source=source)
			except ValueError as exc:
				raise InstallDependenciesError(str(exc)) from exc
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
# An `@Heirloom`
# ---------------------------------------------------------------------------

def _in_heirloom(root: Path) -> bool:
	try:
		place, _orchard = orchard_py_module.orchard_place(root=root)
	except RuntimeError:
		# An `@Heirloom` is a clone, so a folder with no repository is none.
		return False
	return place == orchard_py_module.HEIRLOOM_GROVE
