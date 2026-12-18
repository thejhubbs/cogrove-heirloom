from collections.abc import Iterable
from pathlib import Path

import py_bootstrap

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


def _read_source(path: Path) -> tuple[str, str]:
	# Observe the terminator here and re-apply at write so regex rewrite
	# never carries a \r through the match. .mdai is LF-only; every other
	# suffix keeps the endings it arrived with.
	with path.open("r", encoding="utf-8", newline="") as handle:
		raw = handle.read()
	newline = "\n" if path.suffix in _MDAI_SHAPE_SUFFIXES else _detected_newline(raw)
	normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
	return normalized, newline


def _write_source(path: Path, *, text: str, newline: str) -> None:
	payload = text if newline == "\n" else text.replace("\n", newline)
	with path.open("w", encoding="utf-8", newline="") as handle:
		handle.write(payload)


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

	for path in py_lib_py_module.git_listed_files():
		ext = path.suffix
		if ext not in _PROGRAMMATIC_TOKEN_SUFFIXES or not path.is_file():
			continue
		try:
			text, newline = _read_source(path)
		except (UnicodeDecodeError, OSError):
			continue

		new_text = text
		rel = py_lib_py_module.grove_path(path)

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
				"text": new_text,
				"newline": newline,
				"concept_reference": concept_reference_count,
				"programmatic": programmatic_count,
				"asset_rows": asset_row_count,
			}

	return rewrites, h1_rewritten


# ---------------------------------------------------------------------------
# Uncommitted work
# ---------------------------------------------------------------------------

def _uncommitted_in(paths: Iterable[str]) -> tuple[list[str], list[str]]:
	# `@Commit a Writeset - The Writeset`: a move commits only what it wrote.
	# Of the paths it touches, each that git tracks is committed, and each
	# that git does not track moves or is rewritten on disk and stays
	# uncommitted, as an `@Artifact` does. A tracked one whose changes are
	# not yet committed holds another actor's unfinished work, which the
	# commit of the move would carry into history.
	tracked = set(version_control_py_module.run_git_list("ls-files", "--cached", "-z"))
	changed = set(version_control_py_module.run_git_list(
		"diff", "HEAD", "--name-only", "--no-renames", "-z",
	))
	committed = sorted({rel for rel in paths if rel in tracked})
	return committed, [rel for rel in committed if rel in changed]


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
	moved: set[str] = set()
	programmatic_renames: dict[str, str] = {}
	concept_renames: dict[str, str] = {}
	for old_path, new_path in moves:
		old_abs, new_abs = _absolute(old_path=old_path, new_path=new_path)
		mapping = _build_mapping(old_abs=old_abs, new_abs=new_abs)
		moved |= mapping.keys()
		programmatic_renames.update(concept_py_module.compute_programmatic_renames(mapping))
		concept_renames.update(concept_py_module.compute_body_renames(mapping))
	rewrites, _ = _plan_rewrites(
		mapping={},
		programmatic_renames=programmatic_renames,
		concept_renames=concept_renames,
	)
	_, uncommitted = _uncommitted_in(moved | rewrites.keys())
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
	mapping = _build_mapping(old_abs=old_abs, new_abs=new_abs)
	h1_eligible = (
		old_abs.suffix in _MDAI_SHAPE_SUFFIXES
		and old_abs.is_file()
		and old_abs.stem != new_abs.stem
	)
	rewrites, h1_rewritten = _plan_rewrites(
		mapping=mapping,
		programmatic_renames=concept_py_module.compute_programmatic_renames(mapping),
		concept_renames=concept_py_module.compute_body_renames(mapping),
		h1_source_rel=py_lib_py_module.grove_path(old_abs) if h1_eligible else None,
		h1_old_stem=old_abs.stem if h1_eligible else None,
		h1_new_stem=new_abs.stem if h1_eligible else None,
	)
	committed, uncommitted = _uncommitted_in(mapping.keys() | rewrites.keys())
	if uncommitted:
		raise ValueError(_refusal(uncommitted))

	return {
		"old_path": old_path,
		"new_path": new_path,
		"old_abs": old_abs,
		"new_abs": new_abs,
		"mapping": mapping,
		"rewrites": rewrites,
		"h1_rewritten": h1_rewritten,
		"committed": committed,
		"by_case_alone": _differs_by_case_alone(old_abs=old_abs, new_abs=new_abs),
	}


# The name a rename by case alone rests at between its two commits.
_HALFWAY_SUFFIX = "__caserename_tmp__"


def _move_halfway(plan: dict) -> tuple[Path, dict[str, str]]:
	# A rename by case alone is made in two moves, each with a commit of its
	# own, by way of a name that differs by more than case. On a disk that
	# folds case, as the disk of a Mac does, the old name still finds the
	# file once it holds the new one, so git takes one file for two and
	# refuses the commit. Each `@Machine` makes both moves, whatever its disk
	# does, so that a rename leaves the same history wherever it is made.
	old_abs = plan["old_abs"]
	halfway_abs = plan["new_abs"].with_name(plan["new_abs"].name + _HALFWAY_SUFFIX)
	# Each of these is read off the source, so before it moves.
	halfway = _build_mapping(old_abs=old_abs, new_abs=halfway_abs)
	message = grove_version_control_py_module.format_commit_message(
		operation="@Move Files, first half", target_abs=old_abs
	)
	grove_version_control_py_module.move(old_abs=old_abs, new_abs=halfway_abs)
	grove_folder_root = py_bootstrap.GROVE_FOLDER_ROOT
	grove_version_control_py_module.commit_writeset(
		[
			grove_folder_root / side
			for rel in plan["committed"]
			if rel in halfway
			for side in (rel, halfway[rel])
		],
		message=message,
	)
	return halfway_abs, halfway


def _execute_move(plan: dict) -> dict:
	old_path = plan["old_path"]
	new_path = plan["new_path"]
	old_abs = plan["old_abs"]
	new_abs = plan["new_abs"]
	mapping = plan["mapping"]
	grove_folder_root = py_bootstrap.GROVE_FOLDER_ROOT

	# `@Artifact Standard - Private` keeps the destination's name out of the
	# message, so a move into an ``Artifacts/`` collector names the source.
	# The message is built here because the source is gone after the move.
	source_message: str | None = None
	if py_lib_py_module.is_artifact_path(py_lib_py_module.grove_path(new_abs)):
		source_message = grove_version_control_py_module.format_commit_message(
			operation="@Move Files", target_abs=old_abs
		)

	# Where the source sits, and where git holds each file of it, when the
	# move below is made.
	source_abs = old_abs
	held_at: dict[str, str] = {}
	if plan["by_case_alone"]:
		source_abs, held_at = _move_halfway(plan)
	grove_version_control_py_module.move(old_abs=source_abs, new_abs=new_abs)

	concept_rewrites: dict[str, dict[str, int]] = {}
	programmatic_rewrites: dict[str, int] = {}
	asset_rewrites: dict[str, int] = {}
	for rel, rewrite in plan["rewrites"].items():
		moved_rel = mapping.get(rel, rel)
		_write_source(
			grove_folder_root / moved_rel,
			text=rewrite["text"],
			newline=rewrite["newline"],
		)
		if rewrite["concept_reference"]:
			concept_rewrites[moved_rel] = {"concept_reference": rewrite["concept_reference"]}
		if rewrite["programmatic"]:
			programmatic_rewrites[moved_rel] = rewrite["programmatic"]
		if rewrite["asset_rows"]:
			asset_rewrites[moved_rel] = rewrite["asset_rows"]
	concept_total = sum(sum(c.values()) for c in concept_rewrites.values())

	# Each side of each tracked file that moved, and each tracked file
	# rewritten, where it now sits. The commit is pathspec-scoped, so the
	# old side's deletion must be named or the rename commits half-done.
	writeset: list[Path] = []
	for rel in plan["committed"]:
		writeset.append(grove_folder_root / held_at.get(rel, rel))
		if rel in mapping:
			writeset.append(grove_folder_root / mapping[rel])
	committed = grove_version_control_py_module.commit_writeset(
		writeset,
		message=source_message
		or grove_version_control_py_module.format_commit_message(
			operation="@Move Files", target_abs=new_abs
		),
	)
	# Whatever runs next in this process reads the tree as it now is.
	concept_py_module.forget_ecosystem()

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
		"committed": committed,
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
	return _execute_move(plan)


def perform_move_and_regenerate(
	*,
	old_path: str,
	new_path: str,
) -> dict:
	payload = perform_move(old_path=old_path, new_path=new_path)
	# A `@Probe Cache` output holds each path as it was read before the
	# move, and a name reaches its file through one.
	sync_probe_caches_py_module.generate_all()
	return payload
