import json
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import assemble_files_py_module
import coding_agent_harness_detection_py_module as harness_detection
from concept_py_module import Concept
import concept_reference_py_module
import grove_version_control_py_module
from mdai_file_py_module import MdaiError, MdaiFile
import operating_system_py_module
import orchard_py_module
import py_lib_py_module
import readme_py_module
import user_profile_py_module
import version_control_branch_py_module
import version_control_worktree_py_module
import work_grove_py_module


_WORK_GROVE = "work_grove"
_TRIAL_WORK_GROVE = "trial_work_grove"
# `files` is long enough that a reader may take it in more than one read, so what an `@Agent` acts on comes before it.
_WARNINGS = "warnings"
_FILES = "files"


def write_bundle(payload: dict, *, prefix: str) -> Path:
	folder = py_bootstrap.GROVE_FOLDER_ROOT / ".cache"
	folder.mkdir(parents=True, exist_ok=True)
	# Other callers can start before the first has read its file.
	with tempfile.NamedTemporaryFile(
		mode="w", encoding="utf-8", dir=folder, prefix=prefix, suffix=".json", delete=False,
	) as bundle:
		json.dump(payload, bundle, indent=2, ensure_ascii=False)
		bundle.write("\n")
	return Path(bundle.name)


def _bundle_named_file(path: Path, *, files: dict[str, str], warnings: list[str]) -> None:
	try:
		text = path.read_text(encoding="utf-8")
	except FileNotFoundError:
		return
	except (OSError, UnicodeError) as exc:
		warnings.append(f"Reading {path} failed: {_said(exc)}")
		return
	if text.strip():
		if path.stem in files:
			warnings.append(f"Could not include {path} because the bundle already holds {path.stem!r}.")
			return
		files[path.stem] = text


def _bundle_folder(payload: dict, *, warnings: list[str]) -> None:
	try:
		version_control_branch = version_control_branch_py_module.current_version_control_branch()
		in_work_grove = py_lib_py_module.is_work_grove()
		grove = py_lib_py_module.primary_grove_folder()
		place, orchard = orchard_py_module.orchard_place()
	except Exception as exc:
		warnings.append(f"Reading which folder this is failed: {_said(exc)}")
		return
	root = py_bootstrap.GROVE_FOLDER_ROOT
	payload["orchard"] = {"place": place, "path": None if orchard is None else str(orchard)}
	if orchard is not None:
		spec = orchard_py_module.spec_path(orchard)
		payload["orchard"]["name"] = spec.stem
		for path in (spec, orchard_py_module.charter_path(orchard)):
			_bundle_named_file(path, files=payload[_FILES], warnings=warnings)
	if in_work_grove:
		payload["folder"] = {
			"kind": _kind_of(version_control_branch),
			"name": root.name,
			"work_grove_branch": version_control_branch,
			"path": str(root),
			"primary_grove_folder": str(grove),
		}
		return
	if version_control_branch != grove_version_control_py_module.DEV_BRANCH:
		payload["folder"] = {"kind": "primary_grove", "version_control_branch": version_control_branch, "path": str(root)}
		return
	payload["folder"] = {"kind": "primary_grove", "dev_branch": version_control_branch, "path": str(root)}
	work_groves = _open_work_groves(grove=grove, warnings=warnings)
	if work_groves is not None:
		payload["work_groves"] = work_groves


def _kind_of(version_control_branch: str | None) -> str:
	return _TRIAL_WORK_GROVE if work_grove_py_module.is_trial_work_grove_branch(version_control_branch) else _WORK_GROVE


def _said(exc: Exception) -> str:
	return str(exc) or type(exc).__name__


def _open_work_groves(*, grove: Path, warnings: list[str]) -> list[dict] | None:
	try:
		registered = version_control_worktree_py_module.registered_worktrees()
	except RuntimeError as exc:
		warnings.append(f"Listing each open `@Work Grove` failed: {_said(exc)}")
		return None
	return [
		{"name": path.name, "kind": _kind_of(worktree.version_control_branch), "work_grove_branch": worktree.version_control_branch, "path": str(path)}
		for path, worktree in registered.items()
		if not worktree.bare and not worktree.gone and path != grove.resolve()
	]


def _acted_on_first(payload: dict) -> dict:
	first = {_WARNINGS: payload[_WARNINGS]} if _WARNINGS in payload else {}
	between = {key: value for key, value in payload.items() if key not in (_WARNINGS, _FILES)}
	return {**first, **between, _FILES: payload[_FILES]}


def _autoload_concept_references(py_script_wrapper_path: Path) -> list[str]:
	doc = MdaiFile.from_path(py_script_wrapper_path)
	autoload = doc.get_mdai_heading("Autoload", required=False)
	if autoload is None:
		raise RuntimeError(
			f"no `## Autoload` found in {py_script_wrapper_path}"
		)
	concept_references: list[str] = []
	for line in autoload.mdai_heading_body_text_lines:
		stripped = line.strip()
		if not stripped:
			continue
		concept_references.append(stripped)
	if not concept_references:
		raise RuntimeError(
			f"no autoload entries found in {py_script_wrapper_path}"
		)
	return concept_references


def _autoload() -> list[tuple[str, Path, list[str]]]:
	py_script_wrapper = Concept.parse(value="Prepare an Agent", facet="Py Script Wrapper")
	autoload: list[tuple[str, Path, list[str]]] = []
	for concept_reference in _autoload_concept_references(py_script_wrapper.to_file_path()):
		name = concept_reference.strip("`").removeprefix("@")
		_, mdai_heading_path = concept_reference_py_module.split_mdai_heading_path(name)
		autoload.append((name, Concept.parse(value=concept_reference).to_file_path(), mdai_heading_path))
	return autoload


def resolve_autoload_inputs() -> list[str]:
	return list(dict.fromkeys(str(path) for _, path, _ in _autoload()))


def _part(path: Path, *, mdai_heading_path: list[str]) -> str:
	found = MdaiFile.from_path(path).get_mdai_heading(*mdai_heading_path)
	return f"{'#' * found.level} {found.mdai_heading}\n\n{found.mdai_heading_body}\n"


def _bundled_files() -> dict[str, str]:
	autoload = _autoload()
	whole = assemble_files_py_module.assemble(
		inputs=[str(path) for _, path, mdai_heading_path in autoload if not mdai_heading_path],
		allowed_files=py_lib_py_module.listed_set(),
		strategy="stem",
		ext_filter=".mdai",
		default_deep=False,
	)[_FILES]
	files: dict[str, str] = {}
	for name, path, mdai_heading_path in autoload:
		if mdai_heading_path:
			files[name] = _part(path, mdai_heading_path=mdai_heading_path)
		# The bundle uses the same file listing as `@Assemble Files`.
		elif path.stem in whole:
			files[path.stem] = whole[path.stem]
	return files


def _bundle_application(payload: dict, *, warnings: list[str]) -> None:
	try:
		spec = readme_py_module.application_path()
	except (MdaiError, ValueError, OSError, RuntimeError) as exc:
		warnings.append(f"Finding the application `@Spec` failed: {_said(exc)}")
		return
	payload["application"] = spec.stem
	if not spec.is_file():
		warnings.append(f"Missing application `@Spec` at {spec}.")
	for path in (spec, spec.with_name(f"{spec.stem} Charter.mdai")):
		_bundle_named_file(path, files=payload[_FILES], warnings=warnings)


def _bundle_profile(
	payload: dict,
	*,
	environ: Mapping[str, str],
) -> dict:
	warnings: list[str] = []
	files: dict[str, str] = payload[_FILES]
	try:
		harness = harness_detection.detected_instance(environ)
		if harness is None:
			warnings.append(harness_detection.not_detected_warning())
		else:
			files[f"{harness.stem} - At Startup"] = _part(harness, mdai_heading_path=["At Startup"])
	except (MdaiError, OSError, RuntimeError) as exc:
		warnings.append(f"Reading the instructions for the current `@Coding Agent Harness` failed: {_said(exc)}")
	path = user_profile_py_module.profile_path()
	try:
		profile = user_profile_py_module.profile_text()
	except (OSError, RuntimeError, ValueError) as exc:
		warnings.append(f"Reading the committed `@{path.stem}` failed: {_said(exc)}")
	else:
		if profile is None:
			warnings.append(f"`@{path.stem}` is unfilled; `@Set Up a Grove` fills it")
		elif path.stem in files:
			raise RuntimeError(f"profile bundle key collision: {path.stem!r}")
		else:
			files[path.stem] = profile
	if warnings:
		payload[_WARNINGS] = warnings
	return payload


def _name_systems(
	payload: dict,
	*,
	environ: Mapping[str, str],
	platform: str,
	release: Mapping[str, str],
	kernel: str,
	warnings: list[str],
) -> None:
	carried, problems = operating_system_py_module.resolve_systems(
		operating_system_py_module.system_records(),
		environ=environ,
		platform=platform,
		release=release,
		kernel=kernel,
	)
	payload["operating_systems"] = [record.name for record in carried]
	warnings.extend(problems)


@artifact_history_py_module.one_snapshot()
def prepare_an_agent(
	*,
	environ: Mapping[str, str] | None = None,
	platform: str | None = None,
	release: Mapping[str, str] | None = None,
	kernel: str | None = None,
) -> dict:
	env: Mapping[str, str] = os.environ if environ is None else environ
	bundle: dict = {_FILES: _bundled_files()}
	_bundle_profile(
		bundle,
		environ=env,
	)
	warnings: list[str] = bundle.get(_WARNINGS, [])
	_bundle_application(bundle, warnings=warnings)
	_name_systems(
		bundle,
		environ=env,
		platform=sys.platform if platform is None else platform,
		release=operating_system_py_module.release_fields() if release is None else release,
		kernel=operating_system_py_module.kernel_release() if kernel is None else kernel,
		warnings=warnings,
	)
	_bundle_folder(bundle, warnings=warnings)
	if warnings:
		bundle[_WARNINGS] = warnings
	return _acted_on_first(bundle)
