from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import dependency_py_module
from dependency_py_module import DependencyError
import heading_hook_py_module
import orchard_py_module
import py_lib_py_module
import version_control_py_module


def _refuse_newer_versions(source: py_lib_py_module.CommittedFiles, *, files: Iterable[str]) -> None:
	head = version_control_py_module.current_commit(root=source.root)
	newer = set(files).intersection(version_control_py_module.changed_paths(old=source.commit, new=head, root=source.root))
	if newer:
		raise DependencyError(f"A commit changed {', '.join(sorted(newer))} meanwhile. Run it again.")


@contextmanager
def _replacing(path: Path, *, folder: Path) -> Iterator[None]:
	# venv launchers keep absolute paths. Build at the final name and put
	# the previous installation back if either package manager refuses.
	previous = folder / ("previous-" + path.name)
	if path.exists(follow_symlinks=False):
		path.rename(previous)
	try:
		yield
	except BaseException:
		if path.exists(follow_symlinks=False):
			path.rename(folder / ("failed-" + path.name))
		if previous.exists(follow_symlinks=False):
			previous.rename(path)
		raise


def install(root: Path | None = None) -> dict:
	source = py_lib_py_module.CommittedFiles(root=root)
	changed = []
	with _temporary_folder(source.root) as folder:
		with heading_hook_py_module.one_scan():
			declared = dependency_py_module.read_commit(source)
		repairs = [(need, repair) for need, value in declared if (repair := need.prepare(value, folder))]
		locks = {need.packages.lockfile for need, _ in repairs if need.packages is not None}
		with ExitStack() as undo:
			if locks:
				undo.enter_context(dependency_py_module.changing_packages(source.root))
			for need, repair in repairs:
				if need.packages is not None:
					undo.enter_context(_replacing(source.root / need.packages.folder, folder=folder))
				changed.extend(repair())
			# A commit can arrive while npm or pip fetches and while other users finish.
			_refuse_newer_versions(source, files=locks)
	return {"changed": changed}


# ---------------------------------------------------------------------------
# Writing what the author commits
# ---------------------------------------------------------------------------

def _saved_shared_files(root: Path) -> dict[str, bytes]:
	files = {}
	for path in version_control_py_module.listed_paths(name="*.mdai", root=root):
		# Without `.gitignore`, which this call may be about to write, Git also lists the copy of the code it runs from.
		if path.startswith(".cache/"):
			continue
		file = root / path
		if file.is_symlink():
			raise DependencyError(f"Cannot resolve from a symbolic link: {path}")
		if file.is_file():
			files[path] = file.read_bytes()
	return files


def _uncommitted(root: Path, *, files: Iterable[str]) -> list[str]:
	listed = version_control_py_module.uncommitted_paths(root=root)
	return [file for file in files if file in listed]


def _protect_drafts(root: Path, *, files: Iterable[str]) -> None:
	if drafts := _uncommitted(root, files=files):
		raise DependencyError(f"Writing {', '.join(drafts)} would replace uncommitted changes. Commit or discard them first.")


def resolve(root: Path | None = None, *, choice: str) -> dict:
	if orchard_py_module.is_heirloom(root=root):
		raise DependencyError("Resolve in the author’s `@Grove`. An `@Heirloom` takes the committed versions.")
	source = py_lib_py_module.CommittedFiles(root=root)
	root = source.root
	with heading_hook_py_module.one_scan(shared_files=_saved_shared_files(root)), _temporary_folder(root) as folder:
		found = dependency_py_module.connected_needs(source)
		chosen = [need for need in found if need.choice == choice]
		if not chosen:
			offered = dict.fromkeys(need.choice for need in found if need.choice is not None)
			raise DependencyError(f"Choose --resolve {', '.join(offered)}")
		# Somebody may have picked a version in a lockfile. Any other file only follows from the declarations.
		locks = [need.packages.lockfile for need in chosen if need.packages is not None]
		_protect_drafts(root, files=locks)
		texts = {file: text for need in chosen for file, text in need.resolve(folder).items()}
	# Resolution can take a while. Look again before replacing any file.
	_protect_drafts(root, files=locks)
	_refuse_newer_versions(source, files=texts)
	written = [file for file, text in texts.items() if py_lib_py_module.write_whole(root / file, text=text)]
	# An earlier call can have written a file that still waits for its commit.
	return {"changed": list(dict.fromkeys([*written, *_uncommitted(root, files=texts)]))}


@contextmanager
def _temporary_folder(root: Path) -> Iterator[Path]:
	# A finished file or folder moves into place in one step within one disk.
	with TemporaryDirectory(dir=root / ".cache" if (root / ".cache").is_dir() else root) as folder:
		yield Path(folder)
