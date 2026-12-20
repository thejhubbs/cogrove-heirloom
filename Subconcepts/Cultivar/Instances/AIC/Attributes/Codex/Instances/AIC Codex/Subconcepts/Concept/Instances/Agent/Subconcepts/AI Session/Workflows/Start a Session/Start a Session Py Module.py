import importlib
import json
import os
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
from concept_py_module import Concept
from mdai_file_py_module import MdaiError, MdaiFile
import assemble_files_py_module
import bring_staging_in_py_module
import coding_agent_harness_detection_py_module as harness_detection
import concept_reference_py_module
import heading_hook_py_module
import operating_system_py_module
import orchard_py_module
import py_lib_py_module
import readme_py_module
import user_profile_py_module
import grove_version_control_py_module
import version_control_py_module
import work_grove_py_module


_BUNDLE_RELATIVE = ".cache/start-a-session.json"
_TENDED_CODEBASES_RELATIVE = "Tended Codebases"
_WORK_GROVE = "work_grove"
_TRIAL_WORK_GROVE = "trial_work_grove"
# Each `@Concept` that raises problems uses this `@Heading Hook`.
_RAISES_PROBLEMS = "`@Start a Session - Provides a Heading Hook - Raises Problems`"
# `files` is long enough that a reader may take it in more than one read, so what an `@Agent` acts on comes before it.
_WARNINGS = "warnings"
_FILES = "files"
# Each `@AI Session` an `@Agent - Orchestrator` opens beside this one runs `@Bring Staging In` too,
# and holds the folder's turn for as long as a fetch takes, and through the install where it
# brings something in. A session that waits past this is told `busy`, and runs again.
_TURN_WAIT_SECONDS = 20.0
_TURN_POLL_SECONDS = 0.25
_SWEEP_MESSAGE = "`@Start a Session`: each `@Artifact` as the `@AI Session` found it"


def bundle_path() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT / _BUNDLE_RELATIVE


def _tended_codebases_root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT / _TENDED_CODEBASES_RELATIVE


def _tended_codebases(root: Path, *, warnings: list[str]) -> list[dict]:
	if not root.is_dir():
		return []
	codebases: list[dict] = []
	for folder in sorted(p for p in root.iterdir() if p.is_dir()):
		label = f"{_TENDED_CODEBASES_RELATIVE}/{folder.name}"
		# Without its own .git, git would walk up and report the `@Version Control Repository` of the `@Grove`.
		if not (folder / ".git").exists():
			warnings.append(f"{label} is not a git repository")
			continue
		version_control_branch = version_control_py_module.run_git_raw("branch", "--show-current", root=folder)
		status = version_control_py_module.run_git_raw("status", "--porcelain", root=folder)
		if version_control_branch.returncode != 0 or status.returncode != 0:
			detail = (version_control_branch.stderr or status.stderr).strip()
			warnings.append(f"{label}: git failed: {detail}")
			continue
		codebases.append({
			"name": folder.name,
			"version_control_branch": version_control_branch.stdout.strip() or None,
			"dirty": bool(status.stdout.strip()),
		})
	return codebases


def _raisers_of_problems() -> list[str]:
	return [section["concept"] for section in heading_hook_py_module.collect(_RAISES_PROBLEMS)]


def _problems_of(concept: str) -> list[str]:
	# A reading that breaks must not stop the `@AI Session`, nor hide what the others raise.
	try:
		py_module = importlib.import_module(py_lib_py_module.identifier_from_concept(concept) + "_py_module")
		return py_module.problems()
	except Exception as exc:
		return [f"`@{concept}` failed: {_said(exc)}"]


def _raised_problems() -> list[str]:
	try:
		concepts = _raisers_of_problems()
	except Exception as exc:
		return [f"Finding each `@Concept` that raises problems failed: {_said(exc)}"]
	return [problem for concept in concepts for problem in _problems_of(concept)]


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


def _tend_folder(payload: dict, *, warnings: list[str]) -> None:
	try:
		version_control_branch = version_control_py_module.current_version_control_branch()
		in_work_grove = py_lib_py_module.is_work_grove()
		grove = py_lib_py_module.primary_grove_folder()
		place, orchard = orchard_py_module.orchard_place()
	except Exception as exc:
		warnings.append(f"Reading which folder this is failed: {_said(exc)}")
		return
	root = py_bootstrap.GROVE_FOLDER_ROOT
	# Told before the `@Version Control Branch` is weighed, since an `@Heirloom` is on the `@Main Branch` or the `@Staging Branch`.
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
	# Swept on whichever `@Version Control Branch` the `@Grove - Primary` is on, so an `@Heirloom`,
	# which takes no work and is never on the `@Dev Branch`, keeps each `@Artifact` written in it.
	_sweep_artifact_history(warnings=warnings)
	if version_control_branch != grove_version_control_py_module.DEV_BRANCH:
		return
	payload["folder"] = {"kind": "primary_grove", "dev_branch": version_control_branch, "path": str(root)}
	work_groves =_open_work_groves(grove=grove, warnings=warnings)
	if work_groves is not None:
		payload["work_groves"] = work_groves
	payload["bring_staging_in"] = _bring_staging_in(warnings=warnings)
	# Read once the `@Staging Branch` is up to date, so each `@Landing` it brought is counted.
	try:
		payload["version"] = grove_version_control_py_module.current_version()
	except Exception as exc:
		warnings.append(f"Reading the version of this `@Grove` failed: {_said(exc)}")


def _kind_of(version_control_branch: str | None) -> str:
	return _TRIAL_WORK_GROVE if work_grove_py_module.is_trial_work_grove_branch(version_control_branch) else _WORK_GROVE


def _said(exc: Exception) -> str:
	return str(exc) or type(exc).__name__


def _sweep_artifact_history(*, warnings: list[str]) -> None:
	# Before any work of the session, so a bad edit made in it can be undone
	# to the state the session started from.
	try:
		artifact_history_py_module.sweep(message=_SWEEP_MESSAGE)
	except Exception as exc:
		warnings.append(f"`@Artifact History` was not swept: {_said(exc)}")


def _bring_staging_in(*, warnings: list[str]) -> dict:
	# Never asked to open a merge: a run of `@Start a Session` with nobody in `@AI Chat`
	# leaves no folder mid-merge. A raise has already aborted any merge that
	# call opened, and says so.
	try:
		result = bring_staging_in_py_module.bring_staging_in()
		given_up_at = time.monotonic() + _TURN_WAIT_SECONDS
		while result["status"] == "busy" and time.monotonic() < given_up_at:
			time.sleep(_TURN_POLL_SECONDS)
			result = bring_staging_in_py_module.bring_staging_in()
	except Exception as exc:
		reason = f"The `@Staging Branch` was not brought in: {_said(exc)}"
		warnings.append(reason)
		return {"ok": False, "status": "failed", "reason": reason}
	if result["status"] == "merge_open":
		warnings.append(result["reason"])
	return result


def _open_work_groves(*, grove: Path, warnings: list[str]) -> list[dict] | None:
	try:
		registered = version_control_py_module.registered_worktrees()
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


def _write_bundle(payload: dict) -> Path:
	path = bundle_path()
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(
		json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
		encoding="utf-8",
	)
	return path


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
	py_script_wrapper = Concept.parse(value="Start a Session", facet="Py Script Wrapper")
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
		git_set=py_lib_py_module.git_listed_set(),
		strategy="stem",
		ext_filter=".mdai",
		default_deep=False,
	)[_FILES]
	files: dict[str, str] = {}
	for name, path, mdai_heading_path in autoload:
		if mdai_heading_path:
			files[name] = _part(path, mdai_heading_path=mdai_heading_path)
		# A file git does not list is left out of the bundle, as `@Assemble Files` leaves it.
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
	# An `@Artifact` is not in the `@Grove`'s own commits and may not be filled yet, so Autoload cannot name it.
	path = user_profile_py_module.profile_path()
	if path.is_file():
		if path.stem in files:
			raise RuntimeError(
				f"profile bundle key collision: {path.stem!r}"
			)
		files[path.stem] = path.read_text(encoding="utf-8")
	else:
		warnings.append(
			f"`@{path.stem}` is unfilled; `@Set Up a Grove` fills it"
		)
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


def start_a_session(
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
	codebases = _tended_codebases(_tended_codebases_root(), warnings=warnings)
	if codebases:
		bundle["tended_codebases"] = codebases
	_tend_folder(bundle, warnings=warnings)
	warnings.extend(_raised_problems())
	if warnings:
		bundle[_WARNINGS] = warnings
	payload = _acted_on_first(bundle)
	_write_bundle(payload)
	return payload
