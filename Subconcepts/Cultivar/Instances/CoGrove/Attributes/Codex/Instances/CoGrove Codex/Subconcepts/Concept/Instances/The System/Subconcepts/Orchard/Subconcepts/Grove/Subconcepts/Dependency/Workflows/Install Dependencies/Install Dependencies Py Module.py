from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import py_bootstrap

import dependency_py_module
from dependency_py_module import DependencyError
import heading_hook_py_module
import orchard_py_module
import py_lib_py_module
import version_control_py_module


def _check_shared_files(
	repairs: list[dependency_py_module.Repair], *, source: py_lib_py_module.CommittedFiles, problems: Iterable[str] = ()
) -> None:
	found = list(problems)
	changes = []
	for repair in repairs:
		try:
			changes.extend(repair.shared())
		except Exception as exc:
			found.append(py_lib_py_module.said(exc))
	if changes and orchard_py_module.is_heirloom(root=source.root):
		found.append(
			f"An `@Heirloom` keeps its shared files as committed, and this install would change {', '.join(changes)}. "
			"Run pycli install_dependencies_py_script in the author's `@Grove` and commit the updated files."
		)
	if found:
		reasons = " | ".join(reason.rstrip(".") for reason in dict.fromkeys(found))
		raise DependencyError(f"{reasons}. The install has written nothing.")
	if changes:
		_protect_drafts(source, names=changes)


def _check_versions(source: py_lib_py_module.CommittedFiles, *, files: set[str]) -> None:
	head = version_control_py_module.current_commit(root=source.root)
	newer = files.intersection(version_control_py_module.changed_paths(old=source.commit, new=head, root=source.root))
	if newer:
		raise DependencyError(f"A commit changed {', '.join(sorted(newer))} during this install. Run it again.")


def _install(source: py_lib_py_module.CommittedFiles, *, folder: Path) -> list[str]:
	repairs = []
	problems = []
	versions: set[str] = set()
	with heading_hook_py_module.one_scan():
		for need in dependency_py_module.needs(source):
			if need.packages is not None:
				versions.update(need.packages.files)
			try:
				repairs.append(need.prepare(need.read(), folder))
			except Exception as exc:
				problems.append(py_lib_py_module.said(exc))
	_check_shared_files(repairs, source=source, problems=problems)
	for repair in repairs:
		repair.stage()
	# Refresh the generated files before changing either installation.
	repairs.sort(key=lambda repair: repair.changes_packages)
	with ExitStack() as undo:
		if any(repair.changes_packages for repair in repairs):
			undo.enter_context(dependency_py_module.changing_packages(source.root))
		# A commit or a draft can arrive while preparing a replacement or waiting for other users.
		_check_versions(source, files=versions)
		_check_shared_files(repairs, source=source)
		changed = [name for repair in repairs for name in repair.apply(undo)]
		# pip fetches while it is applied, which gives a commit time to arrive as well.
		_check_versions(source, files=versions)
		return changed


def install(root: Path | None = None) -> dict:
	root = _root(root)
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
	if orchard_py_module.is_heirloom(root=root):
		raise DependencyError("Resolve in the author’s `@Grove`. An `@Heirloom` takes the committed versions.")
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
