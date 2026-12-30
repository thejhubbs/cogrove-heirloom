import fcntl
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TextIO

import py_bootstrap

import dependency_py_module
from dependency_py_module import DependencyError
import heading_hook_py_module
import orchard_py_module
import py_lib_py_module
import version_control_py_module


def _refuse_unmoved_files(root: Path) -> None:
	# A sync can run this installer before the reader sees the update notes.
	# Look for surviving files by location alone, including untracked ones.
	cultivars = root / py_bootstrap.CULTIVAR_INSTANCES
	old = list(cultivars.glob("*/Attributes/Dependency/Instances/*/*.mdai"))
	old.extend(cultivars.glob("*/Attributes/Codex/Instances/*/Subconcepts/Concept/Instances/The System/"
		"Subconcepts/Orchard/Subconcepts/Grove/Subconcepts/*/**/Grove Dependency Instance.mdai"))
	if old:
		raise DependencyError(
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
		raise DependencyError(
			"Update the ignore declarations in " + ", ".join(unmoved)
			+ " to Version Control under Introduces MachineAI Dependencies. "
			"The install has written nothing."
		)


# ---------------------------------------------------------------------------
# One installation in the working folder
# ---------------------------------------------------------------------------

_CHANGE_SECONDS = 30
_CHANGING = "The packages in this folder are changing. Try again after installation."


def _package_lock(root: Path, *, name: str) -> TextIO:
	cache = root / ".cache"
	cache.mkdir(parents=True, exist_ok=True)
	return (cache / name).open("a")


def _verify(root: Path, *, packages: dependency_py_module.PackageSet) -> None:
	try:
		packages.verify(root)
	except (ValueError, DependencyError) as exc:
		raise DependencyError(f"{exc}. Run pycli install_dependencies_py_script.") from exc


@contextmanager
def using_packages(
	root: Path | None = None, *, packages: dependency_py_module.PackageSet
) -> Iterator[Callable[[], bool]]:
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
			raise DependencyError(_CHANGING) from None
		if changing():
			raise DependencyError(_CHANGING)
		_verify(root, packages=packages)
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
						raise DependencyError(
							"Packages are still in use. Let the running calls finish and try again."
						) from None
					time.sleep(0.05)
		yield


def _said(exc: Exception) -> str:
	return str(exc) or type(exc).__name__


def _check_shared_files(
	repairs: list[dependency_py_module.Repair], *, source: py_lib_py_module.CommittedFiles, problems: Iterable[str] = ()
) -> None:
	found = list(problems)
	changes = []
	for repair in repairs:
		try:
			changes.extend(repair.shared())
		except Exception as exc:
			found.append(_said(exc))
	if changes and _in_heirloom(source.root):
		found.extend(f"{name}, which the declarations change" for name in changes)
	if found:
		raise DependencyError(" | ".join(dict.fromkeys(found)) + " The install has written nothing.")
	if changes:
		_refuse_unmoved_exclusions(source)
		_protect_drafts(source, names=changes)


def _install(source: py_lib_py_module.CommittedFiles, *, folder: Path) -> list[str]:
	repairs = []
	problems = []
	with heading_hook_py_module.one_scan():
		for need in dependency_py_module.needs(source):
			try:
				repairs.append(need.prepare(need.read(), folder))
			except Exception as exc:
				problems.append(_said(exc))
	_check_shared_files(repairs, source=source, problems=problems)
	for repair in repairs:
		repair.stage()
	# Refresh the generated files before changing either installation.
	repairs.sort(key=lambda repair: repair.changes_packages)
	with ExitStack() as undo:
		if any(repair.changes_packages for repair in repairs):
			undo.enter_context(changing_packages(source.root))
		# A draft can arrive while preparing a replacement or waiting for other users.
		_check_shared_files(repairs, source=source)
		return [name for repair in repairs for name in repair.apply(undo)]


def install(root: Path | None = None) -> dict:
	root = _root(root)
	_refuse_unmoved_files(root)
	with _temporary_folder(root) as folder:
		try:
			return {"changed": _install(py_lib_py_module.CommittedFiles(root=root), folder=folder)}
		except (OSError, ValueError) as exc:
			raise DependencyError(str(exc)) from exc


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
			raise DependencyError(f"Cannot resolve from a symbolic link: {path}")
		if file.is_file():
			files[path] = file.read_bytes()
	return files


def _protect_drafts(source: py_lib_py_module.CommittedFiles, *, names: list[str]) -> None:
	# The saved file can match the commit while the index holds another version.
	uncommitted = set(version_control_py_module.uncommitted_paths(root=source.root, tracked_only=True))

	def holds_a_draft(name: str) -> bool:
		path = source.root / name
		if name in uncommitted or path.is_symlink() or path.is_dir():
			return True
		if name not in source.paths:
			return path.is_file()
		held = version_control_py_module.file_bytes_at(name, commit=source.commit, root=source.root)
		return not path.is_file() or path.read_bytes() != held

	drafts = [name for name in names if holds_a_draft(name)]
	if drafts:
		raise DependencyError(f"Writing {', '.join(drafts)} would replace uncommitted changes. Commit or discard them first.")


def resolve(root: Path | None = None, *, packages: str) -> dict:
	root = _root(root)
	if _in_heirloom(root):
		raise DependencyError("Resolve in the author’s `@Grove`. An `@Heirloom` takes the committed versions.")
	_refuse_unmoved_files(root)
	source = py_lib_py_module.CommittedFiles(root=root)
	with heading_hook_py_module.one_scan(shared_files=_saved_shared_files(root)), _temporary_folder(root) as folder:
		requests, providers, *found = dependency_py_module.needs(source)
		requests.read()
		offered = {need.packages.name: need.packages for need in found if need.packages is not None}
		if packages not in offered:
			# A provider that does not load must never look like a choice nobody offers.
			providers.read()
		chosen = [held for name, held in offered.items() if packages in (name, "both")]
		if not chosen:
			raise DependencyError(f"Choose --resolve {', '.join(offered)} or both")
		names = [name for held in chosen for name in held.files]
		_protect_drafts(source, names=names)
		try:
			for held in chosen:
				held.choose(folder, source=source)
		except ValueError as exc:
			raise DependencyError(str(exc)) from exc
		# Resolution can take a while. Check for edits again before replacing
		# any file, and only write once both choices have succeeded.
		_protect_drafts(source, names=names)
		written = []
		for name in names:
			path = root / name
			if not path.is_file() or path.read_bytes() != (folder / name).read_bytes():
				(folder / name).replace(path)
				written.append(name)
	return {"changed": written}


def _root(root: Path | None) -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT if root is None else root


@contextmanager
def _temporary_folder(root: Path) -> Iterator[Path]:
	# A finished file or folder moves into place in one step within one disk.
	with TemporaryDirectory(dir=root / ".cache" if (root / ".cache").is_dir() else root) as folder:
		yield Path(folder)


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
