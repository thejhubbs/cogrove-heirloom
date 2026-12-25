import fnmatch
import shlex
from pathlib import Path

import py_bootstrap
import artifact_history_py_module
import asset_py_module
import concept_py_module
import mdai_file_py_module
import cultivar_py_module
import py_lib_py_module
import version_control_py_module


# Derived from the Collector vocabulary — `@Cultivar Py Module` owns the
# canonical set; restating the Kinds here would say them twice.
CONCEPT_KIND_CHOICES: tuple[str, ...] = tuple(
	sorted(set(cultivar_py_module.COLLECTOR_KIND_BY_NAME.values()))
)

# `@Concept Py Module` owns what counts as a `@Facet`; Probe composes.
_folder_ancestry = concept_py_module.folder_ancestry
_facet_chains = concept_py_module.facet_chains


def facet_choices() -> tuple[str, ...]:
	return tuple(
		sorted({name for chain in _facet_chains().values() for name in chain} | {"spec", "asset"})
	)


# Longest-first so the suffix of a compound `@Facet` wins over a bare one.
def _facet_chain_suffixes_by_length(paths: frozenset[str]) -> tuple[str, ...]:
	return tuple(sorted(_facet_chains(paths=paths), key=len, reverse=True))




# ---------------------------------------------------------------------------
# Public probe entry
# ---------------------------------------------------------------------------

def probe_system(
	*,
	cultivar: list[str] | None = None,
	facet: list[str] | None = None,
	concept_kind: list[str] | None = None,
	parent_concept: str | None = None,
	name_glob: str | None = None,
	filetype: list[str] | None = None,
	system_probe_records: list[dict] | None = None,
	on_disk: bool = False,
	read: str | None = None,
) -> dict:
	if read is not None and read not in ("definition", "text"):
		raise ValueError(f"Expected 'definition' or 'text' for --read, got {read!r}")
	if system_probe_records is None:
		system_probe_records = scan_system_probe_records(on_disk=on_disk, include_text=read == "text")
	if facet:
		# Use the vocabulary of the scan, including a declared but unused
		# `@Facet`. A caller may also give us just a subset of the records.
		names = {
			name for record in system_probe_records
			if (chain := record.get("concept_chain")) and chain[0] == "facet"
			for name in chain
		}
		choices = names | {"spec", "asset"} if names else set(facet_choices())
		unknown = sorted(set(facet) - choices)
		if unknown:
			raise ValueError(
				f"unknown facet value(s): {', '.join(unknown)}."
			)
	if concept_kind:
		unknown = sorted(set(concept_kind) - set(CONCEPT_KIND_CHOICES))
		if unknown:
			raise ValueError(
				f"unknown concept-kind value(s): {', '.join(unknown)}."
			)
	if cultivar:
		known = {record["cultivar"] for record in system_probe_records}
		for name in cultivar:
			if name not in known:
				raise RuntimeError(f"unknown `@Cultivar` {name!r}")

	facet_set = set(facet) if facet else None
	concept_kind_set = set(concept_kind) if concept_kind else None
	cultivar_set = set(cultivar) if cultivar else None
	filetype_set = set(filetype) if filetype else None

	filtered = [
		r for r in system_probe_records
		if _passes_filters(
			r,
			facet_set=facet_set,
			concept_kind_set=concept_kind_set,
			parent_concept=parent_concept,
			name_glob=name_glob,
			cultivar_set=cultivar_set,
			filetype_set=filetype_set,
		)
	]

	if read is not None:
		return _reading(filtered, field=read)

	return {
		"scanned_count": len(system_probe_records),
		"filtered_count": len(filtered),
		"filters": {
			"facet": sorted(facet_set) if facet_set else None,
			"concept_kind": sorted(concept_kind_set) if concept_kind_set else None,
			"parent_concept": parent_concept,
			"name_glob": name_glob,
			"cultivar": sorted(cultivar_set) if cultivar_set else None,
			"filetype": sorted(filetype_set) if filetype_set else None,
		},
		"system_probe_records": filtered,
	}


def _reading(records: list[dict], *, field: str) -> dict[str, str]:
	if not records:
		raise RuntimeError(f"No files matched the filters for --read {field}")
	by_stem = {}
	for record in records:
		path = record["path"]
		stem = Path(path).stem
		if stem in by_stem:
			raise RuntimeError(f"Both {by_stem[stem]['path']} and {path} have the stem {stem!r}")
		by_stem[stem] = record

	result = {}
	for stem, record in by_stem.items():
		if field == "text" and "text" not in record:
			raise RuntimeError("Reading text from a supplied scan requires include_text=True")
		if record.get(field) is None:
			raise RuntimeError(f"No {field} available for {record['path']}")
		result[stem] = record[field]
	return result


def scan_system_probe_records(
	*,
	on_disk: bool = False,
	files: dict[str, bytes] | None = None,
	artifacts: dict[str, bytes] | None = None,
	include_text: bool = False,
) -> list[dict]:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	if on_disk and files is not None:
		raise ValueError("Choose either the files on disk or a supplied tree")
	if not on_disk and files is None and artifacts is None:
		with py_lib_py_module.one_commit() as current:
			files = current.read_all()
	if files is None:
		listed = py_lib_py_module.listed_paths() if artifacts is None else version_control_py_module.listed_paths()
		paths = {path for path in listed if (root / path).is_file()}
	else:
		paths = set(files)
		if artifacts is None:
			private = artifact_history_py_module.snapshot()
			artifacts = {path: private.read_bytes(path) for path in private.paths()}
	if artifacts is not None:
		paths = {path for path in paths if not py_lib_py_module.is_artifact_path(path)} | artifacts.keys()

	system_probe_records: list[dict] = []
	contents_by_path: dict[str, str] = {}
	prefix = py_bootstrap.CULTIVAR_INSTANCES + "/"
	ecosystem = frozenset(path for path in paths if path.startswith(prefix))
	for grove_path in sorted(paths):
		abs_path = root / grove_path
		source = artifacts if artifacts is not None and grove_path in artifacts else files
		is_root = grove_path not in ecosystem
		if not is_root and not cultivar_py_module.is_in_walk_scope(abs_path):
			continue
		cultivar = grove_path.removeprefix(prefix).split("/", 1)[0]
		try:
			contents = None
			if not is_root or include_text or abs_path.suffix == ".mdai":
				contents = source[grove_path].decode("utf-8") if source is not None else abs_path.read_text(encoding="utf-8")
		except (UnicodeDecodeError, OSError) as exc:
			if is_root:
				system_probe_records.append(_root_file_system_probe_record(grove_path=grove_path, contents=None))
				continue
			if source is None or abs_path.suffix != ".mdai":
				continue
			# Readers still need the committed name. An unreadable source
			# must not look like an absent one or hide other sources.
			broken = _build_system_probe_record(
				abs_path=abs_path, grove_path=grove_path, cultivar=cultivar, contents=None, paths=ecosystem,
			)
			broken["structural_error"] = f"Cannot read committed {grove_path}: {exc}"
			system_probe_records.append(broken)
			continue
		if contents is not None:
			contents_by_path[grove_path] = contents
		if is_root:
			system_probe_records.append(_root_file_system_probe_record(grove_path=grove_path, contents=contents))
			continue
		system_probe_record = _build_system_probe_record(
			abs_path=abs_path,
			grove_path=grove_path,
			cultivar=cultivar,
			contents=contents,
			paths=ecosystem,
		)
		system_probe_records.append(system_probe_record)

	_finalize_system_probe_records(
		system_probe_records, contents_by_path=contents_by_path, paths=paths, ecosystem=ecosystem
	)
	if include_text:
		for record in system_probe_records:
			record["text"] = contents_by_path.get(record["path"])
	system_probe_records.sort(key=lambda r: (r["cultivar"] or "", r["path"]))
	return system_probe_records


# ---------------------------------------------------------------------------
# Path classification
# ---------------------------------------------------------------------------

def _is_cultivar_instance_folder(folder: Path) -> bool:
	return folder.parent == py_bootstrap.GROVE_FOLDER_ROOT / py_bootstrap.CULTIVAR_INSTANCES


def _concept_chain_from_folder(concept_folder: Path, *, paths: frozenset[str]) -> list[str]:
	# The `concept_chain` of a `@System Probe - Record`: the trailing Variants/ ancestry of the
	# `@Concept - Folder`, ending at the `@Concept` itself. The
	# `@Cultivar - Name` stands in for the `@Concept` the `@Cultivar` is, so a
	# root-level Variants/ run still names its parent.
	parts_rev: list[str] = []
	cur = concept_folder
	while not _is_cultivar_instance_folder(cur):
		parts_rev.append(cur.name)
		parent = cur.parent
		if parent == cur:
			raise RuntimeError(
				f"`@Concept - Folder` {concept_folder} is not under {py_bootstrap.CULTIVAR_INSTANCES}/"
			)
		cur = parent
	parts = (cur.name, *reversed(parts_rev))
	return [
		py_lib_py_module.identifier_from_concept(name)
		for name in _folder_ancestry(parts, paths=paths)
	]


def _classify_path(abs_path: Path, *, paths: frozenset[str]) -> dict[str, str | None]:
	parent = abs_path.parent
	stem = abs_path.stem

	# Case 1: the `@Spec` (stem == parent.name). The `@Concept - Folder`
	# carries the same name as the stem of its `@Spec`. Must run BEFORE suffix matching so a `@Concept - Name` ending in the
	# name of a `@Facet` (e.g. ``File Template``) classifies as a `@Spec`.
	if stem == parent.name:
		return _with_kind(
			concept_name=stem,
			facet="spec",
			facet_chain=["spec"],
			concept_folder=parent,
			paths=paths,
		)

	# Case 2: a `@Facet` that is no `@Spec` (filename suffix match). The name of one `@Facet` nests in another as
	# a suffix (" File Template" vs " Template"), so one stem can match
	# several. Reverse-resolve by trying every matching suffix and keeping
	# only classifications that pass the parent-folder rules; error loudly on 0
	# or many viable results.
	matching_suffixes = [
		suf for suf in _facet_chain_suffixes_by_length(paths) if stem.endswith(suf)
	]
	if matching_suffixes:
		viable: list[tuple[str, dict[str, str | None]]] = []
		errors: list[str] = []
		for suf in matching_suffixes:
			result = _classify_by_suffix(stem, matched_suffix=suf, parent=parent, paths=paths)
			err = result.get("structural_error")
			if err is None:
				viable.append((suf, result))
			else:
				errors.append(err)
		if len(viable) == 1:
			return viable[0][1]
		if len(viable) > 1:
			options = ", ".join(
				f"{suf.strip()!r} -> `@{res['concept']}`"
				for suf, res in viable
			)
			return _structural_error(
				f"ambiguous `@Facet` reverse-resolution for stem {stem!r}: "
				f"multiple suffixes match under parent {parent.name!r}: "
				f"{options}"
			)
		# 0 viable — surface the longest-suffix attempt's error (list is
		# longest-first), which is the most specific failed candidate.
		return _structural_error(errors[0])

	# Case 3: structural error — no `@Spec` match, no suffix match.
	return _classify_structural_fallthrough(stem, parent=parent)


def _classify_by_suffix(
	stem: str,
	*,
	matched_suffix: str,
	parent: Path,
	paths: frozenset[str],
) -> dict[str, str | None]:
	prefix = stem[: -len(matched_suffix)]
	chain = _facet_chains(paths=paths)[matched_suffix]
	facet = chain[-1]

	# Scratch skips the prefix == parent rule: its prefix names the note,
	# not its `@Concept`. It's valid wherever its parent folder holds a `@Spec`
	# (`<parent>/<parent>.mdai`) — the note prefix becomes the `concept`,
	# the folder that holds the `@Spec` the parent_concept. Scratch is free-form working
	# notes, not a `@Concept` of its own, so it routes around _with_kind
	# (which derives kind/parent from a Collector the prefix has no folder
	# under) and carries concept_kind None — and concept_chain None: the
	# note name is not a graph node, so it has no is-a ancestry.
	if facet == "scratch":
		spec_path = parent / f"{parent.name}.mdai"
		if py_lib_py_module.grove_path(spec_path) in paths:
			return {
				"facet": "scratch",
				"facet_chain": chain,
				"concept": prefix,
				"concept_chain": None,
				"concept_kind": None,
				"parent_concept": parent.name,
				"structural_error": None,
			}
		return _structural_error(
			f"scratch file with prefix {prefix!r} but parent folder "
			f"{parent.name!r} holds no `@Spec` "
			f"(`{parent.name}/{parent.name}.mdai`); scratch sits beside a "
			f"`@Spec`",
		)

	if _is_cultivar_instance_folder(parent):
		# ``<X>/<X> <Suffix>.mdai`` — a `@Facet` in the `@Folder` of the
		# `@Cultivar`, for the `@Concept` the `@Cultivar` is.
		if prefix == parent.name:
			return _with_kind(
				concept_name=prefix,
				facet=facet,
				facet_chain=chain,
				concept_folder=parent,
				paths=paths,
			)
		return _structural_error(
			f"`@Facet` at `@Cultivar` root has prefix {prefix!r} but the "
			f"`@Cultivar` is named {parent.name!r}; only "
			f"``<X>/<X> <Facet>.mdai`` files are accepted at the root",
		)

	if parent.name == prefix:
		return _with_kind(
			concept_name=prefix,
			facet=facet,
			facet_chain=chain,
			concept_folder=parent,
			paths=paths,
		)

	return _structural_error(
		f"`@Facet` suffix {matched_suffix.strip()!r} but stem prefix "
		f"{prefix!r} doesn't match parent folder {parent.name!r}",
	)


def _classify_structural_fallthrough(
	stem: str,
	*,
	parent: Path,
) -> dict[str, str | None]:
	if _is_cultivar_instance_folder(parent):
		return _structural_error(
			f"file with no `@Facet` suffix at `@Cultivar` root has stem {stem!r} but the "
			f"`@Cultivar` is named {parent.name!r}; only "
			f"``<X>/<X>.mdai`` and ``<X>/<X> <Facet>.mdai`` sit at the root",
		)
	if parent.name in cultivar_py_module.COLLECTOR_NAMES:
		return _structural_error(
			f"bare file {stem!r} in collector {parent.name!r} violates "
			f"`@Concept Kind Standard - Collector` -- a `@Concept` has a `@Concept - Folder`, "
			f"as `<X>/<X>.mdai`",
		)
	return _structural_error(
		"stem doesn't match parent folder, no `@Facet` suffix, not in a collector",
	)


def _with_kind(
	*,
	concept_name: str,
	facet: str,
	facet_chain: list[str],
	concept_folder: Path,
	paths: frozenset[str],
) -> dict[str, str | None]:
	base: dict[str, str | None] = {
		"facet": facet,
		"facet_chain": facet_chain,
		"concept": concept_name,
		"concept_chain": _concept_chain_from_folder(concept_folder, paths=paths),
		"structural_error": None,
	}

	folder_parent = concept_folder.parent

	if _is_cultivar_instance_folder(concept_folder):
		return {**base, "concept_kind": "instance", "parent_concept": "Cultivar"}

	if folder_parent.name in cultivar_py_module.COLLECTOR_NAMES:
		return {
			**base,
			"concept_kind": cultivar_py_module.COLLECTOR_KIND_BY_NAME[folder_parent.name],
			"parent_concept": folder_parent.parent.name,
		}

	# No known collector and not the `@Folder` of a `@Cultivar` — structurally
	# invalid per `@Collector`.
	return _structural_error(
		f"`@Concept - Folder` {concept_folder.name!r} under "
		f"{folder_parent.name!r} but parent isn't a Collector "
		f"(Variants/, Instances/, Subconcepts/, Attributes/, Workflows/, or Artifacts/) "
		f"and isn't the `@Cultivar` root; every `@Concept` files under a "
		f"`@Collector`"
	)


def _structural_error(message: str) -> dict[str, str | None]:
	return {
		"facet": None,
		"facet_chain": None,
		"concept": None,
		"concept_chain": None,
		"concept_kind": None,
		"parent_concept": None,
		"structural_error": message,
	}


# ---------------------------------------------------------------------------
# Filter inclusion
# ---------------------------------------------------------------------------

def _passes_filters(
	system_probe_record: dict,
	*,
	facet_set: set[str] | None,
	concept_kind_set: set[str] | None,
	parent_concept: str | None,
	name_glob: str | None,
	cultivar_set: set[str] | None,
	filetype_set: set[str] | None,
) -> bool:
	if cultivar_set is not None and system_probe_record["cultivar"] not in cultivar_set:
		return False
	if facet_set is not None:
		chain = system_probe_record.get("facet_chain")
		if not chain or facet_set.isdisjoint(chain):
			return False
	if concept_kind_set is not None and system_probe_record["concept_kind"] not in concept_kind_set:
		return False
	if parent_concept is not None and system_probe_record["parent_concept"] != parent_concept:
		return False
	if name_glob is not None:
		stem = Path(system_probe_record["path"]).stem
		if not fnmatch.fnmatchcase(stem, name_glob):
			return False
	if filetype_set is not None:
		suffix = Path(system_probe_record["path"]).suffix
		if suffix not in filetype_set:
			return False
	return True


# ---------------------------------------------------------------------------
# Declared-asset classification
# ---------------------------------------------------------------------------

def _build_declared_assets_map(
	system_probe_records: list[dict],
	*,
	contents_by_path: dict[str, str],
) -> dict[str, tuple[dict, str]]:
	# Each file an `@Asset - Assets Table Section` claims, by its `@Grove - Path`,
	# keyed to the `@Spec` that claims it and the path its row gives. A file
	# has one owner, so a second claim on it is an error on the second `@Spec`.
	declared: dict[str, tuple[dict, str]] = {}
	for system_probe_record in system_probe_records:
		if system_probe_record["facet"] != "spec":
			continue
		spec_path = system_probe_record["path"]
		try:
			paths = asset_py_module.parse_assets_table(contents_by_path.get(spec_path, ""))
		except (mdai_file_py_module.MdaiAmbiguousAddressError, ValueError) as error:
			system_probe_record["structural_error"] = str(error)
			continue
		for path in paths:
			grove_path = asset_py_module.grove_path_of(path, spec_path=spec_path)
			claimed = declared.get(grove_path)
			if claimed is not None:
				system_probe_record["structural_error"] = (
					f"the `@Spec` of `@{system_probe_record['concept']}` claims {path!r} in "
					f"`## Assets Table`, which `@{claimed[0]['concept']}` already claims"
				)
				continue
			declared[grove_path] = (system_probe_record, path)
	return declared


def _apply_declared_asset_classification(
	system_probe_records: list[dict],
	*,
	declared_map: dict[str, tuple[dict, str]],
) -> None:
	for system_probe_record in system_probe_records:
		if system_probe_record["facet"] == "spec":
			continue
		claim = declared_map.get(system_probe_record["path"])
		if claim is None:
			continue
		_take_concept(system_probe_record, owner=claim[0], facet_chain=["asset"])


# The `@Concept` of a file is that of the `@Spec` that owns it, and so is its
# `@Cultivar`, which a `@System Probe - Root File` has no other way to take.
def _take_concept(system_probe_record: dict, *, owner: dict, facet_chain: list[str]) -> None:
	system_probe_record["cultivar"] = owner["cultivar"]
	system_probe_record["facet"] = facet_chain[-1]
	system_probe_record["facet_chain"] = facet_chain
	for field in ("concept", "concept_chain", "concept_kind", "parent_concept"):
		system_probe_record[field] = owner[field]
	system_probe_record["structural_error"] = None


def _flag_missing_declared_assets(
	*,
	declared_map: dict[str, tuple[dict, str]],
	paths: set[str],
) -> None:
	missing_by_spec: dict[str, tuple[dict, list[str]]] = {}
	for grove_path, (spec_system_probe_record, path) in sorted(declared_map.items()):
		if grove_path in paths:
			continue
		entry = missing_by_spec.setdefault(spec_system_probe_record["path"], (spec_system_probe_record, []))
		entry[1].append(path)
	for spec_system_probe_record, missing in missing_by_spec.values():
		names = ", ".join(repr(p) for p in missing)
		spec_system_probe_record["structural_error"] = (
			f"the `@Spec` of `@{spec_system_probe_record['concept']}` declares asset(s) {names} in "
			f"`## Assets Table` but no file is at that path"
		)


# ---------------------------------------------------------------------------
# Root files
# ---------------------------------------------------------------------------

_UNCLAIMED_ROOT_FILE = (
	"no `@Concept` claims this file: give it a row of the `## Assets Table` of "
	"the `@Concept` that needs it, with a path that begins with `/`"
)


def _root_file_system_probe_record(*, grove_path: str, contents: str | None) -> dict:
	mdai_file_title, definition = (None, None)
	if grove_path.endswith(".mdai") and contents is not None:
		document = mdai_file_py_module.MdaiFile.from_text(contents)
		mdai_file_title, definition = document.mdai_file_title, document.definition
	return {
		"cultivar": None,
		"path": grove_path,
		"facet": None,
		"facet_chain": None,
		"concept": None,
		"concept_chain": None,
		"concept_kind": None,
		"parent_concept": None,
		"mdai_file_title": mdai_file_title,
		"definition": definition,
		"structural_error": _UNCLAIMED_ROOT_FILE,
	}


# `@Probe Cache Output - Placement`: an output a tool reads from the `@Grove`
# `@Folder - Root` sits there, under the `root_output_name` of its
# declaration. `@Sync Probe Caches` writes it from the same field, and reads
# this module, so the field is read here again and not imported.
_CACHE_DECLARATION = "Cache Declaration"
_ROOT_OUTPUT_NAME = "root_output_name"
_PROBE_CACHE_OUTPUT_SUFFIX = " Probe Cache Output"


def _root_probe_cache_outputs(
	system_probe_records: list[dict],
	*,
	contents_by_path: dict[str, str],
) -> dict[str, dict]:
	outputs: dict[str, dict] = {}
	for system_probe_record in system_probe_records:
		if system_probe_record["facet"] != "probe_cache":
			continue
		document = mdai_file_py_module.MdaiFile.from_text(
			contents_by_path.get(system_probe_record["path"], "")
		)
		try:
			section = document.get_mdai_heading(_CACHE_DECLARATION, required=False)
			name = section.get_mdai_heading(_ROOT_OUTPUT_NAME, required=False) if section else None
		except mdai_file_py_module.MdaiAmbiguousAddressError:
			continue
		if name is not None:
			outputs[name.mdai_heading_body_text.strip()] = system_probe_record
	return outputs


def _apply_root_probe_cache_output_classification(
	system_probe_records: list[dict],
	*,
	contents_by_path: dict[str, str],
	ecosystem: frozenset[str],
) -> None:
	outputs = _root_probe_cache_outputs(system_probe_records, contents_by_path=contents_by_path)
	facet_chain = _facet_chains(paths=ecosystem)[_PROBE_CACHE_OUTPUT_SUFFIX]
	for system_probe_record in system_probe_records:
		if system_probe_record["cultivar"] is not None:
			continue
		declaration = outputs.get(system_probe_record["path"])
		if declaration is not None:
			_take_concept(system_probe_record, owner=declaration, facet_chain=list(facet_chain))


def _finalize_system_probe_records(
	system_probe_records: list[dict],
	*,
	contents_by_path: dict[str, str],
	paths: set[str],
	ecosystem: frozenset[str],
) -> None:
	declared_map = _build_declared_assets_map(
		system_probe_records, contents_by_path=contents_by_path
	)
	_apply_declared_asset_classification(system_probe_records, declared_map=declared_map)
	_apply_root_probe_cache_output_classification(
		system_probe_records, contents_by_path=contents_by_path, ecosystem=ecosystem
	)
	_flag_missing_declared_assets(declared_map=declared_map, paths=paths)
	_flag_unpaired_executable_module_facets(system_probe_records)


# ---------------------------------------------------------------------------
# Assembly of a `@System Probe - Record`
# ---------------------------------------------------------------------------

def _build_system_probe_record(
	*,
	abs_path: Path,
	grove_path: str,
	cultivar: str,
	contents: str | None,
	paths: frozenset[str],
) -> dict:
	classification = _classify_path(abs_path, paths=paths)
	if abs_path.suffix == ".mdai" and contents is not None:
		document = mdai_file_py_module.MdaiFile.from_text(contents)
		mdai_file_title, definition = document.mdai_file_title, document.definition
	else:
		mdai_file_title, definition = (None, None)

	return {
		"cultivar": cultivar,
		"path": grove_path,
		"facet": classification["facet"],
		"facet_chain": classification["facet_chain"],
		"concept": classification["concept"],
		"concept_chain": classification["concept_chain"],
		"concept_kind": classification["concept_kind"],
		"parent_concept": classification["parent_concept"],
		"mdai_file_title": mdai_file_title,
		"definition": definition,
		"structural_error": classification["structural_error"],
	}


_MODULE_SUFFIX = "_module"
_WRAPPER_SUFFIX = "_wrapper"


def _flag_unpaired_executable_module_facets(system_probe_records: list[dict]) -> None:
	# Every leaf `@Facet` names its own language (``py_module``, ``ts_module``),
	# so pairing is a plain per-leaf suffix match. A leaf ending in
	# ``_module`` (but not itself a ``_module_wrapper``) is an `@Executable Module`;
	# it must have a sibling with the same leaf plus ``_wrapper`` in the same
	# `@Cultivar` and `@Concept`.
	present_by_concept: dict[tuple[str, str], set[str]] = {}
	for system_probe_record in system_probe_records:
		facet = system_probe_record.get("facet")
		if facet is None:
			continue
		present_by_concept.setdefault((system_probe_record["cultivar"], system_probe_record["concept"]), set()).add(facet)

	for system_probe_record in system_probe_records:
		facet = system_probe_record.get("facet")
		if facet is None:
			continue
		present = present_by_concept[(system_probe_record["cultivar"], system_probe_record["concept"])]
		concept = system_probe_record["concept"]

		if facet.endswith(_MODULE_SUFFIX):
			executable_module_wrapper_facet = facet + _WRAPPER_SUFFIX
			if executable_module_wrapper_facet not in present:
				message = (
					f"`@{concept}` carries a `{facet}` ({system_probe_record['path']!r}) "
					f"but no matching `{executable_module_wrapper_facet}` -- the presence of an "
					"`@Executable Module Wrapper` is the export marker per `@Executable Module Wrapper - Export Marker`"
				)
				system_probe_record.update(_structural_error(message))
		elif facet.endswith(_MODULE_SUFFIX + _WRAPPER_SUFFIX):
			executable_module_facet = facet[: -len(_WRAPPER_SUFFIX)]
			if executable_module_facet not in present:
				message = (
					f"`@{concept}` carries a `{facet}` ({system_probe_record['path']!r}) "
					f"but no matching `{executable_module_facet}` -- the `@Executable Module Wrapper` "
					"documents an import target that doesn't exist"
				)
				system_probe_record.update(_structural_error(message))



# ---------------------------------------------------------------------------
# Filter-string translator
# ---------------------------------------------------------------------------

_FILTER_FLAG_MAP: dict[str, str] = {
	"--facet": "facet",
	"--cultivar": "cultivar",
	"--concept-kind": "concept_kind",
	"--parent-concept": "parent_concept",
	"--name-glob": "name_glob",
	"--filetype": "filetype",
	"--read": "read",
}


def translate_filter(filter_string: str) -> dict:
	tokens = shlex.split(filter_string)
	kwargs: dict = {}
	i = 0
	while i < len(tokens):
		tok = tokens[i]
		if tok not in _FILTER_FLAG_MAP:
			raise RuntimeError(
				f"unrecognized filter flag {tok!r} in filter string {filter_string!r}"
			)
		kwarg_key = _FILTER_FLAG_MAP[tok]
		if kwarg_key == "read" and "read" in kwargs:
			raise RuntimeError("Choose one --read value")
		if i + 1 >= len(tokens) or tokens[i + 1].startswith("--"):
			raise RuntimeError(
				f"filter flag {tok!r} requires a value in filter string {filter_string!r}"
			)
		value = tokens[i + 1]
		if kwarg_key in ("facet", "cultivar", "concept_kind", "filetype"):
			kwargs.setdefault(kwarg_key, []).append(value)
		else:
			kwargs[kwarg_key] = value
		i += 2
	return kwargs
