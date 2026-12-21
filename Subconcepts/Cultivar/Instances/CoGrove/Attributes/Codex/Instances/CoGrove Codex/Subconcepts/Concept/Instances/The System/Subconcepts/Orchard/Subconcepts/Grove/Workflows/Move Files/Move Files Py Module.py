from collections.abc import Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile

import py_bootstrap

import artifact_history_py_module
import asset_py_module
import concept_py_module
import concept_reference_py_module
import mdai_file_py_module
import py_lib_py_module
import sync_probe_caches_py_module
import grove_version_control_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Rewritable file-suffix set
# ---------------------------------------------------------------------------

# ``.mdai`` carries the rewrite of each `@Concept Reference` and of each H1.
# The rewrite of a `@Concept Reference` also covers each `@Comment` and string
# (``concept_reference_py_module.CODE_CONCEPT_REFERENCE_SUFFIXES``). ``.py`` and
# ``.ts`` import by programmatic name, and ``.md`` names a `@Py Script` by one.
# The walk opens ``_PROGRAMMATIC_TOKEN_SUFFIXES``, the union of those sets,
# and the programmatic-name rewrite runs on every opened file.
_MDAI_SHAPE_SUFFIXES = (mdai_file_py_module.MDAI_SUFFIX,)
_CONCEPT_REFERENCE_SUFFIXES = (
	*_MDAI_SHAPE_SUFFIXES,
	*concept_reference_py_module.CODE_CONCEPT_REFERENCE_SUFFIXES,
)
_PROGRAMMATIC_TOKEN_SUFFIXES = tuple(dict.fromkeys((
	*_CONCEPT_REFERENCE_SUFFIXES,
	".py",
	".md",
)))


# ---------------------------------------------------------------------------
# Byte writes
# ---------------------------------------------------------------------------

def _detected_newline(raw: str) -> str:
	if "\r\n" in raw:
		return "\r\n"
	if "\r" in raw:
		return "\r"
	return "\n"


def _private_view() -> artifact_history_py_module.ArtifactSnapshot | None:
	# Each private copy in a `@Work Grove` is the work done there, and
	# `@Retire a Work Grove` settles it in the `@Grove - Primary`. Only the
	# `@Grove - Primary` holds a draft against a private commit.
	if py_lib_py_module.is_work_grove():
		return None
	return artifact_history_py_module.snapshot()


def _sources(private: artifact_history_py_module.ArtifactSnapshot | None) -> Iterator[tuple[str, bytes]]:
	# A draft may add the reference, remove it, or delete its file.
	# Look at both versions so the move can name every draft in its way.
	# A `@Work Grove` has only the copies on disk.
	generated = sync_probe_caches_py_module.generated_paths()
	held_paths = private.paths() if private is not None else []
	for rel in dict.fromkeys([*py_lib_py_module.listed_paths(), *held_paths]):
		if rel in generated:
			continue
		path = py_bootstrap.GROVE_FOLDER_ROOT / rel
		if path.suffix not in _PROGRAMMATIC_TOKEN_SUFFIXES:
			continue
		held = private.read_bytes(rel) if private is not None and py_lib_py_module.is_artifact_path(rel) else None
		try:
			current = path.read_bytes() if path.is_file() else None
		except OSError:
			current = None
		if current is not None and current != held:
			yield rel, current
		if held is not None:
			yield rel, held


def _changed(expected: dict[str, bytes | None]) -> list[str]:
	changed = []
	for rel, data in expected.items():
		path = py_bootstrap.GROVE_FOLDER_ROOT / rel
		try:
			if path.resolve() != path or (path.read_bytes() if path.exists() else None) != data:
				changed.append(rel)
		except OSError:
			changed.append(rel)
	return sorted(changed)


class _ChangedDuringMove(ValueError):
	def __init__(self, changed: list[str]) -> None:
		super().__init__("Files changed during the move: " + ", ".join(changed))
		self.changed = changed


def _check(expected: dict[str, bytes | None]) -> None:
	changed = _changed(expected)
	if changed:
		raise _ChangedDuringMove(changed)


def _write_source(rel: str, *, rewrite: dict) -> None:
	path = py_bootstrap.GROVE_FOLDER_ROOT / rel
	if not py_lib_py_module.is_artifact_path(rel):
		path.write_bytes(rewrite["content"])
		return
	with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
		temp = Path(handle.name)
		try:
			handle.write(rewrite["content"])
			handle.close()
			_check({rel: rewrite["original"]})
			temp.replace(path)
		finally:
			temp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _is_inside(child: Path, *, parent: Path) -> bool:
	try:
		return child.is_relative_to(parent)
	except AttributeError:
		try:
			child.relative_to(parent)
			return True
		except ValueError:
			return False


def _differs_by_case_alone(*, old_abs: Path, new_abs: Path) -> bool:
	# Pure string test -- no filesystem call, so it holds before existence
	# is established, and gives the same answer on every disk.
	return (
		old_abs.as_posix().lower() == new_abs.as_posix().lower()
		and old_abs.as_posix() != new_abs.as_posix()
	)


def _validate(
	*,
	old_abs: Path,
	new_abs: Path,
) -> str | None:
	grove_folder_root = py_bootstrap.GROVE_FOLDER_ROOT
	if not _is_inside(old_abs, parent=grove_folder_root):
		return f"old_path is outside the `@Grove`: {old_abs.as_posix()}"
	if not _is_inside(new_abs, parent=grove_folder_root):
		return f"new_path is outside the `@Grove`: {new_abs.as_posix()}"

	# Case-only rename (``Mdai`` vs ``MDAI``) on a case-insensitive FS:
	# old and new differ by case alone. The checks below fold case
	# (``WindowsPath`` equality, ``is_relative_to``, ``exists``) and would
	# misread such a rename as a no-op, a move-into-self, or a clobber;
	# this flag carves each of them out.
	case_only = _differs_by_case_alone(old_abs=old_abs, new_abs=new_abs)

	# Case-sensitive string comparison: ``WindowsPath.__eq__`` folds case,
	# so ``==`` would call a case-only rename a no-op. A genuine no-op has
	# byte-identical POSIX forms.
	if old_abs.as_posix() == new_abs.as_posix():
		return (
			"old_path and new_path are the same: "
			f"{py_lib_py_module.grove_path(old_abs)}"
		)

	if (
		not case_only
		and old_abs.is_dir()
		and _is_inside(new_abs, parent=old_abs)
	):
		return (
			f"new_path is inside old_path "
			f"(cannot move {py_lib_py_module.grove_path(old_abs)} "
			f"into itself)"
		)

	if not old_abs.exists():
		return (
			"old_path not found: "
			f"{py_lib_py_module.grove_path(old_abs)}"
		)

	if new_abs.exists():
		# Allow case-only rename of the same file on case-insensitive
		# filesystems (where ``new_abs.exists()`` returns True for a
		# different-case variant).
		same = False
		try:
			same = old_abs.samefile(new_abs)
		except OSError:
			same = False
		if not (same and case_only):
			return (
				"new_path already exists: "
				f"{py_lib_py_module.grove_path(new_abs)}"
			)

	if not new_abs.parent.exists():
		return (
			f"parent of new_path does not exist: "
			f"{py_lib_py_module.grove_path(new_abs.parent)}"
		)

	return None


# ---------------------------------------------------------------------------
# Mapping
# ---------------------------------------------------------------------------

def _build_mapping(
	*,
	old_abs: Path,
	new_abs: Path,
) -> dict[str, str]:
	mapping: dict[str, str] = {}

	if old_abs.is_dir():
		for f in old_abs.rglob("*"):
			if f.is_file():
				rel_old = py_lib_py_module.grove_path(f)
				rel_new = py_lib_py_module.grove_path(
					new_abs / f.relative_to(old_abs)
				)
				mapping[rel_old] = rel_new
		rel_old_dir = py_lib_py_module.grove_path(old_abs)
		rel_new_dir = py_lib_py_module.grove_path(new_abs)
		mapping[rel_old_dir] = rel_new_dir
	else:
		rel_old = py_lib_py_module.grove_path(old_abs)
		rel_new = py_lib_py_module.grove_path(new_abs)
		mapping[rel_old] = rel_new

	return mapping


# ---------------------------------------------------------------------------
# What a move would write
# ---------------------------------------------------------------------------

def _plan_rewrites(
	*,
	private: artifact_history_py_module.ArtifactSnapshot,
	mapping: dict[str, str],
	programmatic_renames: dict[str, str],
	concept_renames: dict[str, str],
	h1_source_rel: str | None = None,
	h1_old_stem: str | None = None,
	h1_new_stem: str | None = None,
) -> tuple[dict[str, dict], bool]:
	# Read before anything moves, so each file a move would commit is known
	# before the first is touched. Each rewrite is keyed by the path its
	# file has now, and is written where the file sits once the move is made.
	rewrites: dict[str, dict] = {}
	h1_rewritten = False

	for rel, source in _sources(private):
		ext = Path(rel).suffix
		try:
			raw = source.decode("utf-8")
		except UnicodeDecodeError:
			continue

		# Keep the file's line endings unless its format requires LF.
		newline = "\n" if ext in _MDAI_SHAPE_SUFFIXES else _detected_newline(raw)
		text = raw.replace("\r\n", "\n").replace("\r", "\n")
		new_text = text

		concept_reference_count = 0
		is_h1_source = (h1_source_rel is not None and rel == h1_source_rel)
		if (ext in _CONCEPT_REFERENCE_SUFFIXES and concept_renames) or is_h1_source:
			new_text, concept_reference_count, h1_did = concept_py_module.body_rename(
				new_text, renames=concept_renames,
				h1_old_stem=h1_old_stem if is_h1_source else None,
				h1_new_stem=h1_new_stem if is_h1_source else None,
			)
			if h1_did:
				h1_rewritten = True

		new_text, programmatic_count = concept_py_module.programmatic_rename(
			new_text, renames=programmatic_renames,
		)

		asset_row_count = 0
		if ext in _MDAI_SHAPE_SUFFIXES:
			new_text, asset_row_count = asset_py_module.follow_moves(
				new_text,
				spec_path=rel,
				new_spec_path=mapping.get(rel, rel),
				moves=mapping,
			)

		if new_text != text:
			rewrites[rel] = {
				"original": source,
				"content": new_text.replace("\n", newline).encode("utf-8"),
				"concept_reference": concept_reference_count,
				"programmatic": programmatic_count,
				"asset_rows": asset_row_count,
			}

	return rewrites, h1_rewritten


# ---------------------------------------------------------------------------
# Uncommitted work
# ---------------------------------------------------------------------------

def _uncommitted_in(
	mapping: dict[str, str], *,
	moves: list[tuple[str, str]],
	rewrites: dict[str, dict],
	private: artifact_history_py_module.ArtifactSnapshot | None,
) -> tuple[list[str], list[str]]:
	exposed = [
		rel for rel, target in mapping.items()
		if py_lib_py_module.is_artifact_path(rel) and not py_lib_py_module.is_artifact_path(target)
	]
	if exposed:
		raise ValueError(
			"A move cannot publish private files. Prepare the files to share separately: " + ", ".join(exposed)
		)
	changed = set(version_control_py_module.uncommitted_paths(tracked_only=True))
	touched = mapping.keys() | rewrites.keys()
	if private is None:
		# A `@Work Grove` carries each private copy along, so only shared work
		# can be in the way. The copies join the writeset to be reported as kept here.
		copies = {
			rel for rel in touched
			if py_lib_py_module.is_artifact_path(rel) and (py_bootstrap.GROVE_FOLDER_ROOT / rel).is_file()
		}
		tracked = set(version_control_py_module.tracked_paths()) | copies
		return sorted(touched & tracked), sorted(touched & changed)
	tracked = set(version_control_py_module.tracked_paths()) | set(private.paths())
	committed = sorted(touched & tracked)
	# A deleted file is absent from the walk on disk, including at a
	# seemingly available destination.
	ends = [path.rstrip("/") for move in moves for path in move]

	def in_move(rel: str) -> bool:
		return any(rel == end or rel.startswith(end + "/") for end in ends)

	affected = touched | {rel for rel in private.paths() if in_move(rel)}
	expected = {
		rel: private.read_bytes(rel)
		for rel in affected
		if py_lib_py_module.is_artifact_path(rel)
		and (rel in tracked or not (py_bootstrap.GROVE_FOLDER_ROOT / rel).is_dir())
	}
	conflicts = set(_changed(expected)) | (touched & changed)
	conflicts.update(rel for rel in artifact_history_py_module.staged_paths() if rel in touched or in_move(rel))
	conflicts.update(rel for rel in expected.keys() & rewrites.keys() if rewrites[rel]["original"] != expected[rel])
	return committed, sorted(conflicts)


def _refusal(uncommitted: list[str]) -> str:
	return (
		"uncommitted changes sit in files this move would commit, so nothing "
		"was moved; their owner commits them first: " + ", ".join(uncommitted)
	)


def _absolute(*, old_path: str, new_path: str) -> tuple[Path, Path]:
	grove_folder_root = py_bootstrap.GROVE_FOLDER_ROOT
	old_abs = (grove_folder_root / old_path).resolve()
	# Resolve the parent only — resolving the whole path on a case-
	# insensitive FS canonicalizes a case-only rename back to the on-disk
	# casing, collapsing it to a no-op.
	new_input = grove_folder_root / new_path
	new_abs = new_input.parent.resolve() / new_input.name
	return old_abs, new_abs


def uncommitted_in_the_way(moves: list[tuple[str, str]]) -> list[str]:
	# A run of moves is checked as a whole before its first move, so a
	# refusal leaves nothing half done. Each move is read against the tree
	# as it is now, and the renames of all of them are walked at once.
	private = _private_view()
	moved: dict[str, str] = {}
	programmatic_renames: dict[str, str] = {}
	concept_renames: dict[str, str] = {}
	for old_path, new_path in moves:
		old_abs, new_abs = _absolute(old_path=old_path, new_path=new_path)
		mapping = _build_mapping(old_abs=old_abs, new_abs=new_abs)
		moved.update(mapping)
		programmatic_renames.update(concept_py_module.compute_programmatic_renames(mapping))
		concept_renames.update(concept_py_module.compute_body_renames(mapping))
	rewrites, _ = _plan_rewrites(
		private=private,
		mapping=moved,
		programmatic_renames=programmatic_renames,
		concept_renames=concept_renames,
	)
	_, uncommitted = _uncommitted_in(moved, moves=moves, rewrites=rewrites, private=private)
	return uncommitted


# ---------------------------------------------------------------------------
# Plan + Execute + Perform
# ---------------------------------------------------------------------------

def _plan_move(
	*,
	old_path: str,
	new_path: str,
) -> dict:
	old_abs, new_abs = _absolute(old_path=old_path, new_path=new_path)

	err = _validate(old_abs=old_abs, new_abs=new_abs)
	if err is not None:
		raise ValueError(err)

	# Each of these is read off the source, so before it moves.
	private = _private_view()
	mapping = _build_mapping(old_abs=old_abs, new_abs=new_abs)
	h1_eligible = (
		old_abs.suffix in _MDAI_SHAPE_SUFFIXES
		and old_abs.is_file()
		and old_abs.stem != new_abs.stem
	)
	rewrites, h1_rewritten = _plan_rewrites(
		private=private,
		mapping=mapping,
		programmatic_renames=concept_py_module.compute_programmatic_renames(mapping),
		concept_renames=concept_py_module.compute_body_renames(mapping),
		h1_source_rel=py_lib_py_module.grove_path(old_abs) if h1_eligible else None,
		h1_old_stem=old_abs.stem if h1_eligible else None,
		h1_new_stem=new_abs.stem if h1_eligible else None,
	)
	committed, uncommitted = _uncommitted_in(
		mapping, moves=[(py_lib_py_module.grove_path(old_abs), py_lib_py_module.grove_path(new_abs))],
		rewrites=rewrites, private=private,
	)
	if uncommitted:
		raise ValueError(_refusal(uncommitted))
	originals = {
		rel: private.read_bytes(rel) if private is not None and py_lib_py_module.is_artifact_path(rel)
		else (py_bootstrap.GROVE_FOLDER_ROOT / rel).read_bytes()
		for rel in committed if py_lib_py_module.is_artifact_path(mapping.get(rel, rel))
	}

	return {
		"old_path": old_path,
		"new_path": new_path,
		"old_abs": old_abs,
		"new_abs": new_abs,
		"mapping": mapping,
		"rewrites": rewrites,
		"h1_rewritten": h1_rewritten,
		"committed": committed,
		"originals": originals,
		"by_case_alone": _differs_by_case_alone(old_abs=old_abs, new_abs=new_abs),
	}


# The name a rename by case alone rests at between its two commits.
_HALFWAY_SUFFIX = "__caserename_tmp__"


def _move(
	plan: dict, *, old_abs: Path, new_abs: Path, mapping: dict[str, str], held_at: dict[str, str], progress: dict,
) -> None:
	before = {held_at.get(rel, rel): data for rel, data in plan["originals"].items()}
	# A new note may have appeared in a folder since the first check.
	if old_abs.is_dir():
		for path in old_abs.rglob("*"):
			rel = py_lib_py_module.grove_path(path)
			if py_lib_py_module.is_artifact_path(rel) and path.is_file():
				before.setdefault(rel, None)
	_check(before)
	paths = [rel for rel in before.keys() | set(mapping.values()) if py_lib_py_module.is_artifact_path(rel)]
	if paths and not py_lib_py_module.is_work_grove():
		try:
			artifact_history_py_module.check_clean(paths)
		except RuntimeError as exc:
			raise ValueError(str(exc)) from exc
	grove_version_control_py_module.move(old_abs=old_abs, new_abs=new_abs)
	progress.update(
		moved=(py_lib_py_module.grove_path(old_abs), py_lib_py_module.grove_path(new_abs)),
		mapping=mapping, held_at=held_at,
	)
	_check({mapping.get(rel, rel): data for rel, data in plan["originals"].items()})


def _commit_move(
	plan: dict, *, mapping: dict[str, str], held_at: dict[str, str], message: str, halfway: bool = False
) -> dict:
	# Both sides belong in the writeset even when they go to different
	# histories. Protect the bytes we meant to submit through the private save.
	writeset = []
	expected = {}
	for rel in plan["committed"]:
		if halfway and rel not in mapping:
			continue
		source = held_at.get(rel, rel)
		target = mapping.get(rel, rel)
		writeset.append(py_bootstrap.GROVE_FOLDER_ROOT / source)
		if source != target:
			writeset.append(py_bootstrap.GROVE_FOLDER_ROOT / target)
			if py_lib_py_module.is_artifact_path(source):
				expected[source] = None
		if py_lib_py_module.is_artifact_path(target):
			rewrite = None if halfway else plan["rewrites"].get(rel)
			expected[target] = rewrite["content"] if rewrite else plan["originals"][rel]
	_check(expected)
	with artifact_history_py_module.expect_files(expected):
		result = grove_version_control_py_module.commit_writeset_result(writeset, message=message)
	report = result.get("artifact_history", {})
	if expected and not (report.get("committed") or report.get("not_kept")):
		error = report.get("error") or "No private commit for " + ", ".join(expected)
		raise ValueError(f"The shared commit stands at {result['committed']}. {error}")
	return result


def _stopped(plan: dict, *, changed: list[str], progress: dict) -> str:
	if progress["moved"] is None:
		return (
			"nothing was moved, because these files changed after the move was planned: "
			f"{', '.join(changed)}. Each is left as its author wrote it. Move again once each change is settled."
		)
	old, new = progress["moved"]
	mapping, held_at = progress["mapping"], progress["held_at"]
	where = f"The move stopped after {old} moved to {new} on disk"
	if progress["first_half"]:
		where += f" and its first half was committed at {progress['first_half']}"
	left = sorted({
		path for rel in plan["committed"] for path in (held_at.get(rel, rel), mapping.get(rel, rel))
	})
	unwritten = sorted({mapping.get(rel, rel) for rel in plan["rewrites"]} - set(progress["rewritten"]))
	report = (
		f"{where}, before the rest was committed. These files changed during the move "
		f"and are left as their author wrote them: {', '.join(changed)}. Left for the author: "
	)
	if unwritten:
		report += f"update the references to the old path in {', '.join(unwritten)}, then "
	return report + f"once each change is settled, commit these files with `@Commit a Writeset`: {', '.join(left)}"


def _move_halfway(plan: dict, *, progress: dict) -> tuple[Path, dict[str, str]]:
	# A rename by case alone is made in two moves, each with a commit of its
	# own, by way of a name that differs by more than case. On a disk that
	# folds case, as the disk of a Mac does, the old name still finds the
	# file once it holds the new one, so a commit could take one file for two and
	# fail. Each `@Machine` makes both moves, whatever its disk
	# does, so that a rename leaves the same history wherever it is made.
	old_abs = plan["old_abs"]
	halfway_abs = plan["new_abs"].with_name(plan["new_abs"].name + _HALFWAY_SUFFIX)
	# Each of these is read off the source, so before it moves.
	halfway = _build_mapping(old_abs=old_abs, new_abs=halfway_abs)
	message = "@Move Files, first half: move private files"
	if not py_lib_py_module.is_artifact_path(py_lib_py_module.grove_path(old_abs)):
		message = grove_version_control_py_module.format_commit_message(
			operation="@Move Files, first half", target_abs=old_abs
		)
	_move(plan, old_abs=old_abs, new_abs=halfway_abs, mapping=halfway, held_at={}, progress=progress)
	first = _commit_move(plan, mapping=halfway, held_at={}, message=message, halfway=True)
	progress["first_half"] = first["committed"]
	return halfway_abs, halfway


def _execute_move(plan: dict) -> dict:
	old_path = plan["old_path"]
	new_path = plan["new_path"]
	old_abs = plan["old_abs"]
	new_abs = plan["new_abs"]
	mapping = plan["mapping"]

	# `@Artifact Standard - Private` keeps the destination's name out of the
	# message, so a move into an ``Artifacts/`` collector names the source.
	# The message is built here because the source is gone after the move.
	source_message: str | None = None
	if py_lib_py_module.is_artifact_path(py_lib_py_module.grove_path(old_abs)):
		source_message = "@Move Files: move private files"
	elif py_lib_py_module.is_artifact_path(py_lib_py_module.grove_path(new_abs)):
		source_message = grove_version_control_py_module.format_commit_message(
			operation="@Move Files", target_abs=old_abs
		)

	concept_rewrites: dict[str, dict[str, int]] = {}
	programmatic_rewrites: dict[str, int] = {}
	asset_rewrites: dict[str, int] = {}
	# How far the move got, for a report if a late change stops it.
	progress: dict = {"moved": None, "mapping": {}, "held_at": {}, "first_half": None, "rewritten": []}
	try:
		# Where the source sits, and where the history holds each file of it, when the
		# move below is made.
		source_abs = old_abs
		held_at: dict[str, str] = {}
		if plan["by_case_alone"]:
			source_abs, held_at = _move_halfway(plan, progress=progress)
		_move(plan, old_abs=source_abs, new_abs=new_abs, mapping=mapping, held_at=held_at, progress=progress)

		for rel, rewrite in plan["rewrites"].items():
			moved_rel = mapping.get(rel, rel)
			_write_source(moved_rel, rewrite=rewrite)
			progress["rewritten"].append(moved_rel)
			if rewrite["concept_reference"]:
				concept_rewrites[moved_rel] = {"concept_reference": rewrite["concept_reference"]}
			if rewrite["programmatic"]:
				programmatic_rewrites[moved_rel] = rewrite["programmatic"]
			if rewrite["asset_rows"]:
				asset_rewrites[moved_rel] = rewrite["asset_rows"]

		result = _commit_move(
			plan, mapping=mapping, held_at=held_at,
			message=source_message
			or grove_version_control_py_module.format_commit_message(
				operation="@Move Files", target_abs=new_abs
			),
		)
	except _ChangedDuringMove as exc:
		raise ValueError(_stopped(plan, changed=exc.changed, progress=progress)) from None
	concept_total = sum(sum(c.values()) for c in concept_rewrites.values())
	return {
		"old_path": old_path,
		"new_path": new_path,
		"files_in_mapping": len(mapping),
		"concept_rewrites": concept_rewrites,
		"total_concept_references_rewritten": concept_total,
		"programmatic_rewrites": programmatic_rewrites,
		"total_programmatic_names_rewritten": sum(programmatic_rewrites.values()),
		"asset_rewrites": asset_rewrites,
		"total_asset_rows_rewritten": sum(asset_rewrites.values()),
		"h1_rewritten": plan["h1_rewritten"],
		**result,
	}


def perform_move(
	*,
	old_path: str,
	new_path: str,
) -> dict:
	# The move's commit comes last, and `commit_writeset` refuses it while
	# a merge is open. Refused here instead, before anything has moved.
	if version_control_py_module.merge_in_progress():
		raise ValueError(
			"a merge is open in this folder, so nothing was moved; "
			"conclude or abort the merge first"
		)
	plan = _plan_move(old_path=old_path, new_path=new_path)
	try:
		return _execute_move(plan)
	finally:
		# A late edit may have stopped the operation after a move on disk.
		concept_py_module.forget_ecosystem()
