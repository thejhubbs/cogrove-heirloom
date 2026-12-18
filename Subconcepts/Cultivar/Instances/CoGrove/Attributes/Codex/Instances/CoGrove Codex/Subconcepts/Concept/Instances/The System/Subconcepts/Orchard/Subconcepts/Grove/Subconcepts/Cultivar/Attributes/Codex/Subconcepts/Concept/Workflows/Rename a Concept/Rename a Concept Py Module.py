import sys
from pathlib import Path

import py_bootstrap

import concept_py_module
import concept_reference_py_module
import move_files_py_module
import py_lib_py_module
import sync_probe_caches_py_module


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_new_name(new_name: str) -> str | None:
	if not new_name:
		return "new_name is empty"
	if "/" in new_name or "\\" in new_name:
		return f"new_name must be a bare stem (no slashes): {new_name!r}"
	if new_name.endswith(".mdai") or new_name.endswith(".py"):
		return f"new_name must be a bare stem (no extension): {new_name!r}"
	# `@Concept Standard - Naming Convention` bans `-`. The linter sees the new stem only after
	# each move has committed, so the refuse has to happen here.
	if "-" in new_name:
		return f"new_name must not contain a hyphen: {new_name!r}"
	# The rest of the name rule: this catches a leading `@`, and any
	# extension the checks above do not name.
	if not concept_reference_py_module.is_concept_name_shape(new_name):
		return (
			"new_name must be letters, digits, spaces, apostrophes, and commas, "
			f"starting with a letter or a digit: {new_name!r}"
		)
	return None


def validate_new_name(new_name: str) -> None:
	err = _validate_new_name(new_name)
	if err is not None:
		raise ValueError(err)


# ---------------------------------------------------------------------------
# Operation enumeration
# ---------------------------------------------------------------------------

def _rel_pair(*, old_abs: Path, new_abs: Path) -> tuple[str, str]:
	return (
		py_lib_py_module.grove_path(old_abs),
		py_lib_py_module.grove_path(new_abs),
	)


def _enumerate_folder_operations(
	old_abs: Path,
	*,
	new_name: str,
) -> list[tuple[str, str]]:
	old_name = old_abs.name
	ops: list[tuple[str, str]] = []

	for child in sorted(old_abs.iterdir()):
		if not child.is_file():
			continue
		stem = child.stem
		if stem == old_name:
			new_child = child.with_name(f"{new_name}{child.suffix}")
			ops.append(_rel_pair(old_abs=child, new_abs=new_child))
		elif stem.startswith(old_name + " "):
			tail = stem[len(old_name):]
			new_child = child.with_name(f"{new_name}{tail}{child.suffix}")
			ops.append(_rel_pair(old_abs=child, new_abs=new_child))

	new_folder = old_abs.with_name(new_name)
	ops.append(_rel_pair(old_abs=old_abs, new_abs=new_folder))
	return ops


# ---------------------------------------------------------------------------
# Recursive descent (opt-in --recursive)
# ---------------------------------------------------------------------------

def _derive_prefix_transform(old_stem: str, *, new_name: str) -> tuple[str, str]:
	# Strip a shared tail only when it is whole words. "Local Database" /
	# "Remote Database" share "Database", so the prefix is Local → Remote.
	# A glued tail such as "Db" is not a word: keep the full stems, or
	# "LocalDb" would match the unrelated "Local Database".
	old_words = old_stem.split(" ")
	new_words = new_name.split(" ")
	shared = 0
	while (
		shared < len(old_words)
		and shared < len(new_words)
		and old_words[-1 - shared] == new_words[-1 - shared]
	):
		shared += 1
	if shared == 0 or shared == len(old_words) or shared == len(new_words):
		return old_stem, new_name
	return " ".join(old_words[:-shared]), " ".join(new_words[:-shared])


def _matches_prefix(stem: str, *, old_prefix: str) -> bool:
	if not old_prefix:
		return False
	return stem == old_prefix or stem.startswith(old_prefix + " ")


def enumerate_recursive_operations(
	old_abs: Path,
	*,
	new_name: str,
) -> list[tuple[str, str]]:
	old_prefix, new_prefix = _derive_prefix_transform(old_abs.name, new_name=new_name)

	renames: list[tuple[Path, str]] = [(old_abs, new_name)]
	for concept in concept_py_module.iter_subtree_concepts(old_abs):
		if _matches_prefix(concept.name, old_prefix=old_prefix):
			swapped = new_prefix + concept.name[len(old_prefix):]
			renames.append((concept, swapped))

	# Deepest first: longest resolved path renames before any ancestor.
	renames.sort(key=lambda pair: len(pair[0].resolve().parts), reverse=True)

	ops: list[tuple[str, str]] = []
	for concept_abs, concept_new in renames:
		ops.extend(
			_enumerate_folder_operations(concept_abs, new_name=concept_new)
		)
	return ops


# ---------------------------------------------------------------------------
# Move Files invocation
# ---------------------------------------------------------------------------

def _invoke_move_files(
	*,
	old_rel: str,
	new_rel: str,
) -> dict:
	return move_files_py_module.perform_move(
		old_path=old_rel, new_path=new_rel
	)


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def _summarize_operation(payload: dict, *, old_rel: str, new_rel: str) -> dict:
	return {
		"old": old_rel,
		"new": new_rel,
		"concept_references_rewritten": payload.get(
			"total_concept_references_rewritten", 0
		),
		"programmatic_names_rewritten": payload.get(
			"total_programmatic_names_rewritten", 0
		),
		"h1_rewritten": payload.get("h1_rewritten", False),
	}


def _accumulate(accumulator: dict, *, payload: dict) -> None:
	accumulator["total_concept_references_rewritten"] += payload.get(
		"total_concept_references_rewritten", 0
	)
	accumulator["total_programmatic_names_rewritten"] += payload.get(
		"total_programmatic_names_rewritten", 0
	)
	for path, counts in payload.get("concept_rewrites", {}).items():
		bucket = accumulator["concept_rewrites"].setdefault(
			path, {"concept_reference": 0}
		)
		bucket["concept_reference"] += counts.get("concept_reference", 0)


def _moved_path(path: str, *, old_rel: str, new_rel: str) -> str:
	if path == old_rel:
		return new_rel
	if path.startswith(old_rel + "/"):
		return new_rel + path[len(old_rel):]
	return path


def _follow_move(accumulator: dict, *, old_rel: str, new_rel: str) -> None:
	# A file the result names may itself be moved by a later operation, so
	# each path is kept as the one its file has now.
	accumulator["concept_rewrites"] = {
		_moved_path(path, old_rel=old_rel, new_rel=new_rel): entry
		for path, entry in accumulator["concept_rewrites"].items()
	}


# ---------------------------------------------------------------------------
# Planning (pure)
# ---------------------------------------------------------------------------

def plan_rename(
	*,
	old_path: str,
	new_name: str,
	recursive: bool = False,
) -> dict:
	validate_new_name(new_name)

	grove_folder_root = py_bootstrap.GROVE_FOLDER_ROOT
	old_abs = (grove_folder_root / old_path).resolve()
	if not old_abs.is_relative_to(grove_folder_root):
		raise ValueError(f"old_path is outside the `@Grove`: {old_path}")

	err = concept_py_module.validate_concept_target(old_abs)
	if err is not None:
		raise ValueError(err)

	if old_abs.name == new_name:
		raise ValueError(
			f"new_name matches the current folder name (no-op): {new_name}"
		)
	if recursive:
		operations = enumerate_recursive_operations(old_abs, new_name=new_name)
	else:
		operations = _enumerate_folder_operations(old_abs, new_name=new_name)

	return {
		"old_path": old_path,
		"new_name": new_name,
		"recursive": recursive,
		"operations": operations,
	}


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _taken_path(operations: list[tuple[str, str]]) -> str | None:
	# A rename that changes only case lands on its own path where the
	# filesystem ignores case, and `@Move Files` makes that move.
	for old_rel, new_rel in operations:
		if old_rel.lower() != new_rel.lower() and (py_bootstrap.GROVE_FOLDER_ROOT / new_rel).exists():
			return new_rel
	return None


def execute_rename(plan: dict) -> dict:
	operations = plan["operations"]
	# A move onto a path something already sits at would be refused only
	# once each move before it had been made and committed.
	taken = _taken_path(operations)
	if taken is not None:
		raise ValueError(f"new path already exists, so nothing was moved: {taken}")
	# Each move refuses to commit another actor's unfinished work, and the
	# run is checked as a whole so that a refusal leaves nothing half renamed.
	uncommitted = move_files_py_module.uncommitted_in_the_way(operations)
	if uncommitted:
		raise ValueError(
			"uncommitted changes sit in files this rename would commit, so "
			"nothing was moved; their owner commits them first: "
			+ ", ".join(uncommitted)
		)
	summary: list[dict] = []
	accumulator: dict = {
		"total_concept_references_rewritten": 0,
		"total_programmatic_names_rewritten": 0,
		"concept_rewrites": {},
	}
	total = len(operations)

	for index, (old_rel, new_rel) in enumerate(operations, start=1):
		try:
			payload = _invoke_move_files(old_rel=old_rel, new_rel=new_rel)
		except ValueError as exc:
			print(
				f"failed ({index}/{total}): {old_rel} → {new_rel}: {exc}",
				file=sys.stderr,
			)
			raise ValueError(
				f"rename stopped at {old_rel} → {new_rel}: {exc}"
			) from exc

		print(
			f"moved ({index}/{total}): {old_rel} → {new_rel}",
			file=sys.stderr,
		)
		summary.append(_summarize_operation(payload, old_rel=old_rel, new_rel=new_rel))
		# The payload's paths are the ones files have once this move is made,
		# so what was gathered before it follows the move first.
		_follow_move(accumulator, old_rel=old_rel, new_rel=new_rel)
		_accumulate(accumulator, payload=payload)

	return {
		"old_path": plan["old_path"],
		"new_name": plan["new_name"],
		"recursive": plan["recursive"],
		"operations_planned": total,
		"operations_executed": len(summary),
		"operations": summary,
		"total_concept_references_rewritten": accumulator[
			"total_concept_references_rewritten"
		],
		"total_programmatic_names_rewritten": accumulator[
			"total_programmatic_names_rewritten"
		],
		"concept_rewrites": accumulator["concept_rewrites"],
	}


def rename(
	*,
	old_path: str,
	new_name: str,
	recursive: bool = False,
) -> dict:
	plan = plan_rename(
		old_path=old_path, new_name=new_name, recursive=recursive
	)
	payload = execute_rename(plan)
	# A `@Probe Cache` output holds each path as it was read before the
	# rename, and a name reaches its file through one.
	sync_probe_caches_py_module.generate_all()
	return payload
