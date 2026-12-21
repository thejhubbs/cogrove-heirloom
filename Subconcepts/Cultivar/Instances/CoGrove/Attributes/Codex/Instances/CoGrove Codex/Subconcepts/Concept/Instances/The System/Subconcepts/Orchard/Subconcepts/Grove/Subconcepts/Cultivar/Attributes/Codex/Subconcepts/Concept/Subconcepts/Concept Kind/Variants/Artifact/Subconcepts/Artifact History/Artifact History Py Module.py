from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import py_bootstrap
import py_lib_py_module
import version_control_repository_py_module
import version_control_py_module


_HISTORY_FOLDER = "artifacts"


class NotHere(ValueError):
	pass


class NoSnapshot(RuntimeError):
	pass


# ---------------------------------------------------------------------------
# The repository
# ---------------------------------------------------------------------------

def history_folder(*, root: Path | None = None) -> Path:
	return version_control_repository_py_module.private_history_folder(_HISTORY_FOLDER, root=root)


# ---------------------------------------------------------------------------
# Reading one version
# ---------------------------------------------------------------------------

def _artifact_path(path: str) -> str:
	rel = path.rstrip("/")
	if (
		not py_lib_py_module.is_artifact_path(rel) or ".." in Path(rel).parts
		or Path(rel).as_posix() != rel or "\0" in rel
	):
		raise ValueError(f"Not an `@Artifact` path: {path}")
	return rel


@dataclass(frozen=True)
class ArtifactSnapshot:
	commit: str | None
	_files: dict[str, bytes] = field(repr=False)

	def paths(self) -> list[str]:
		return sorted(self._files)

	def read_bytes(self, path: str) -> bytes | None:
		return self._files.get(_artifact_path(path))

	def read_text(self, path: str) -> str | None:
		data = self.read_bytes(path)
		try:
			return data.decode("utf-8") if data is not None else None
		except UnicodeDecodeError as exc:
			raise ValueError(f"Cannot read committed {path} as UTF-8: {exc}") from exc


def snapshot_folder(*, root: Path | None = None) -> Path:
	return (root or py_bootstrap.GROVE_FOLDER_ROOT) / ".cache" / "artifact-snapshot"


def _work_snapshot(folder: Path, *, commit: str | None) -> ArtifactSnapshot:
	marker = folder / ".commit"
	if not folder.exists() and not folder.is_symlink():
		# A `@Work Grove` planted before it kept a snapshot. Reading it as
		# empty would make every setting look unfilled.
		raise NoSnapshot(
			"This `@Work Grove` has no private snapshot, so its committed settings cannot be read. "
			"Run `@Plant a Work Grove` again with its name to take one from the current commit. "
			"The editable copies stay as they are."
		)
	try:
		before = marker.read_text(encoding="utf-8")
		files = {}
		for path in folder.rglob("*"):
			if path.is_symlink():
				raise RuntimeError(f"Unexpected link in {folder}")
			if path != marker and path.is_file():
				files[_artifact_path(path.relative_to(folder).as_posix())] = path.read_bytes()
		if before != marker.read_text(encoding="utf-8"):
			raise RuntimeError(f"The snapshot in {folder} changed during the read. Retry.")
	except OSError as exc:
		raise RuntimeError(f"Cannot read the private snapshot in {folder}: {exc}") from exc
	held = before.strip() or None
	if commit is not None and held != commit:
		raise ValueError(f"The work folder does not hold private commit {commit}")
	return ArtifactSnapshot(held, files)


def _read_snapshot(folder: Path, *, commit: str | None) -> ArtifactSnapshot:
	if (folder / ".git").exists():
		if py_lib_py_module.is_work_grove(root=folder):
			return _work_snapshot(snapshot_folder(root=folder), commit=commit)
		location = history_folder(root=folder)
		if location.exists() or location.is_symlink():
			history = version_control_repository_py_module.private_history(_HISTORY_FOLDER, root=folder)
			selected, contents = history.snapshot(commit=commit)
			return ArtifactSnapshot(selected, {
				path: data for path, data in contents.items() if py_lib_py_module.is_artifact_path(path)
			})
	if commit is not None:
		raise ValueError(f"No private history holds commit {commit}")
	return ArtifactSnapshot(None, {})


_snapshots: ContextVar[dict[Path, ArtifactSnapshot] | None] = ContextVar("artifact_snapshots", default=None)


@contextmanager
def one_snapshot() -> Iterator[None]:
	current = _snapshots.get()
	token = _snapshots.set({} if current is None else current)
	try:
		yield
	finally:
		_snapshots.reset(token)


def snapshot(*, root: Path | None = None, commit: str | None = None) -> ArtifactSnapshot:
	folder = (root or py_bootstrap.GROVE_FOLDER_ROOT).resolve()
	current = _snapshots.get()
	if current is None:
		return _read_snapshot(folder, commit=commit)
	if folder not in current:
		current[folder] = _read_snapshot(folder, commit=commit)
	view = current[folder]
	if commit is not None and view.commit != commit:
		raise ValueError(f"This operation already selected private commit {view.commit}")
	return view


def records() -> list[dict]:
	import system_probe_py_module

	return system_probe_py_module.scan_system_probe_records(artifacts=snapshot()._files)


# ---------------------------------------------------------------------------
# A writer can take only its own changes
# ---------------------------------------------------------------------------

_expected: ContextVar[dict[str, bytes | None]] = ContextVar("expected_artifacts", default={})


@contextmanager
def expect_files(expected: dict[str, bytes | None]) -> Iterator[None]:
	outer = _expected.get()
	for path in expected.keys() & outer.keys():
		if expected[path] != outer[path]:
			raise RuntimeError(f"Two different changes were requested for {path}")
	token = _expected.set(outer | expected)
	try:
		yield
	finally:
		_expected.reset(token)


def _file(folder: Path, *, rel: str) -> Path:
	path = folder / _artifact_path(rel)
	if path.is_symlink() or path.resolve() != folder.resolve() / rel:
		raise ValueError(f"An `@Artifact` path must not follow a link: {rel}")
	return path


def _check_file(path: Path, *, expected: bytes | None) -> None:
	try:
		data = path.read_bytes()
	except FileNotFoundError:
		data = None
	if data != expected:
		raise RuntimeError(f"{path} has an uncommitted change. Leave it for its author.")


def staged_paths(*, root: Path | None = None) -> list[str]:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	if py_lib_py_module.is_work_grove(root=folder) or not history_folder(root=folder).exists():
		return []
	history = version_control_repository_py_module.private_history(_HISTORY_FOLDER, root=folder)
	return history.staged_paths()


def _check_clean(paths: list[str], *, folder: Path, expected: ArtifactSnapshot | None = None) -> ArtifactSnapshot:
	current = _read_snapshot(folder, commit=None)
	views = _snapshots.get()
	if expected is None and views is not None:
		expected = views.setdefault(folder.resolve(), current)
	names = set(current.paths())
	if expected is not None:
		names.update(expected.paths())
	staged = staged_paths(root=folder)
	for path_name in paths:
		rel = _artifact_path(path_name)
		path = _file(folder, rel=rel)
		for item in staged:
			if item == rel or item.startswith(rel + "/"):
				raise RuntimeError(f"{item} has a staged change. Leave it for its author.")
		check = {item for item in names if item.startswith(rel + "/")}
		if path.is_dir():
			if rel in names:
				raise RuntimeError(f"{rel} was replaced by a folder. Leave it for its author.")
			check.update(p.relative_to(folder).as_posix() for p in path.rglob("*") if p.is_file() or p.is_symlink())
		elif path.exists() or not check:
			check.add(rel)
		for item in check:
			before = current.read_bytes(item)
			if expected is not None and before != expected.read_bytes(item):
				raise RuntimeError(f"{item} changed since it was read. Retry from the current commit.")
			_check_file(_file(folder, rel=item), expected=before)
	return current


def check_clean(paths: list[str], *, root: Path | None = None) -> None:
	_check_clean(paths, folder=root or py_bootstrap.GROVE_FOLDER_ROOT)


def save_changes(
	changes: dict[str, bytes | None], *, message: str, root: Path | None = None, expected: ArtifactSnapshot | None = None,
) -> str | None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	paths = list(changes)
	if not message.strip():
		raise ValueError("Give the private change a message")
	if not (folder / ".git").exists():
		raise RuntimeError(f"No repository at {folder}")
	work = py_lib_py_module.is_work_grove(root=folder)
	if not work and version_control_py_module.merge_in_progress(root=folder):
		raise RuntimeError(f"A merge is open. Cannot save {', '.join(paths)}")
	before = _check_clean(paths, folder=folder, expected=expected)
	changed = {rel: data for rel, data in changes.items() if before.read_bytes(rel) != data}
	if not changed:
		return None if work else before.commit
	try:
		for rel, data in changed.items():
			path = _file(folder, rel=rel)
			if data is None:
				_check_file(path, expected=before.read_bytes(rel))
				path.unlink()
			else:
				path.parent.mkdir(parents=True, exist_ok=True)
				with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
					temp = Path(handle.name)
					try:
						handle.write(data)
						handle.close()
						_check_file(path, expected=before.read_bytes(rel))
						temp.replace(path)
					finally:
						temp.unlink(missing_ok=True)
		if work:
			return None
		with expect_files(changed):
			committed = commit_paths(list(changed), message=message, root=folder)
		if committed is None:
			raise RuntimeError("No private commit was returned")
		return committed
	except BaseException as exc:
		left, others = _put_back(changed, before=before, folder=folder)
		if not isinstance(exc, (OSError, ValueError, RuntimeError)):
			raise
		said = f"Could not save {', '.join(changed)}: {str(exc).rstrip('.')}."
		if others:
			said += f" {', '.join(others)} changed after this save began, and that change stays with whoever made it."
		if left:
			said += (
				f" {', '.join(left)} still holds this change. Commit it with `@Commit a Writeset`, "
				"or restore it, before running the operation again."
			)
		if not others and not left:
			said += " Each file is as it was before this save, so run the operation again once the cause is fixed."
		elif len(others) + len(left) < len(changed):
			said += " Every other file is as it was before this save."
		raise RuntimeError(said) from exc


def _put_back(
	changed: dict[str, bytes | None], *, before: ArtifactSnapshot, folder: Path
) -> tuple[list[str], list[str]]:
	# A failed save leaves each file as the writer found it, so the next
	# attempt is not refused as someone else's draft. A file that holds
	# neither version belongs to whoever changed it since. Return the files
	# still holding this change, then those holding someone else's.
	left: list[str] = []
	others: list[str] = []
	for rel, data in changed.items():
		earlier = before.read_bytes(rel)
		try:
			path = _file(folder, rel=rel)
			current = path.read_bytes() if path.is_file() else None
			if current == earlier:
				continue
			if current != data:
				others.append(rel)
				continue
			if earlier is None:
				path.unlink()
				continue
			with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
				temp = Path(handle.name)
				try:
					handle.write(earlier)
					handle.close()
					_check_file(path, expected=data)
					temp.replace(path)
				finally:
					temp.unlink(missing_ok=True)
		except (OSError, ValueError, RuntimeError):
			left.append(rel)
	return left, others


# ---------------------------------------------------------------------------
# Committing
# ---------------------------------------------------------------------------

def after_writeset(paths: list[str], *, message: str) -> dict | None:
	private = [path for path in dict.fromkeys(paths) if py_lib_py_module.is_artifact_path(path)]
	if not private:
		return None
	try:
		if py_lib_py_module.is_work_grove():
			return {
				"paths": private,
				"not_kept": "A `@Work Grove` keeps its own copies. `@Retire a Work Grove` settles the changes in the `@Grove - Primary`.",
			}
		head = commit_paths(private, message=message)
		if head is None and any((py_bootstrap.GROVE_FOLDER_ROOT / p).exists() for p in private):
			raise RuntimeError("No private commit was returned")
		return {"paths": private, "committed": head}
	except Exception as exc:
		reason = str(exc) or type(exc).__name__
		return {
			"paths": private,
			"error": f"`@Artifact History` did not commit {', '.join(private)}: {reason}. Retry these paths with `@Commit a Writeset`.",
		}


@contextmanager
def _unstaged_on_failure(history: version_control_repository_py_module.PrivateHistory, *, paths: list[str]) -> Iterator[None]:
	# The commit stages each path before it commits. When it fails, return the
	# entries it staged, so no path looks like someone's staged change. A
	# change staged before this call stays.
	earlier = set(history.staged_paths())
	try:
		yield
	except BaseException:
		with suppress(OSError, RuntimeError):
			history.unstage([path for path in paths if path not in earlier])
		raise


def commit_paths(paths: list[str], *, message: str, root: Path | None = None) -> str | None:
	if py_lib_py_module.is_work_grove(root=root):
		return None
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	asked = [_artifact_path(p) for p in dict.fromkeys(paths) if py_lib_py_module.is_artifact_path(p.rstrip("/"))]
	if not asked:
		return None
	present: list[str] = []
	# A single link would make the entire snapshot unreadable. Check every
	# path before even creating the history. Path.walk lists links to folders
	# with the files when it does not follow them.
	for rel in asked:
		on_disk = _file(folder, rel=rel)
		if on_disk.is_file():
			present.append(rel)
		elif on_disk.is_dir():
			for parent, _children, names in on_disk.walk():
				for name in names:
					child = (parent / name).relative_to(folder).as_posix()
					_file(folder, rel=child)
					present.append(child)
	history = version_control_repository_py_module.private_history(_HISTORY_FOLDER, root=folder)
	# A staged removal (also the old name in a rename) has already left
	# the index. Submit it too, so a path still in the last commit can go.
	gone = [
		tracked
		for tracked in dict.fromkeys(history.tracked_paths() + history.staged_paths())
		if any(tracked == rel or tracked.startswith(f"{rel}/") for rel in asked)
		and not (folder / tracked).exists()
	]
	chosen = present + gone
	expected = _expected.get()
	if not expected:
		with _unstaged_on_failure(history, paths=chosen):
			return history.commit_paths(chosen, message=message)
	# A missing file might have vanished between the write and this call.
	protected = set(asked + chosen) & expected.keys()
	for rel in protected:
		_check_file(_file(folder, rel=rel), expected=expected[rel])
	# Commit a copy of precisely the submitted bytes. A later save in the
	# working folder must never become part of this writer's private commit.
	with TemporaryDirectory() as temp:
		for rel in present:
			path = Path(temp) / rel
			path.parent.mkdir(parents=True, exist_ok=True)
			data = expected[rel] if rel in expected else _file(folder, rel=rel).read_bytes()
			if data is None:
				raise RuntimeError(f"Expected {rel} to be gone")
			path.write_bytes(data)
		# A concurrent edit can exist only in the index by now.
		for rel in history.staged_paths():
			if rel in protected:
				raise RuntimeError(f"{rel} has a staged change. Leave it for its author.")
		with _unstaged_on_failure(history, paths=chosen):
			result = version_control_repository_py_module.PrivateHistory(
				folder=Path(temp), location=history.location
			).commit_paths(chosen, message=message)
	for rel in set(chosen) & expected.keys():
		_check_file(_file(folder, rel=rel), expected=expected[rel])
	return result


# ---------------------------------------------------------------------------
# Reading and restoring
# ---------------------------------------------------------------------------

def _opened_for_a_reader(*, root: Path | None) -> version_control_repository_py_module.PrivateHistory:
	if py_lib_py_module.is_work_grove(root=root):
		raise NotHere(
			"`@Artifact History` is kept in the `@Grove - Primary` alone; "
			"run this from there"
		)
	return version_control_repository_py_module.private_history(_HISTORY_FOLDER, root=root)


def log(path: str, *, root: Path | None = None) -> list[dict]:
	rel = _artifact_path(path)
	history = _opened_for_a_reader(root=root)
	return [
		{"commit": commit, "date": date, "message": subject}
		for commit, date, subject in history.log([rel, rel.removeprefix("Subconcepts/")])
	]


def restore(path: str, *, commit: str, root: Path | None = None) -> str:
	rel = _artifact_path(path)
	history = _opened_for_a_reader(root=root)
	source = history.restore(rel, commit=commit, added_parent="Subconcepts")
	head = commit_paths([rel], message=f"Restore {rel} from {source[:12]}", root=root)
	if head is None:
		raise RuntimeError(f"the restore of {rel} was not committed to `@Artifact History`")
	return head
