import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping
from functools import cached_property
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import coding_agent_harness_detection_py_module as harness_detection
import concept_reference_py_module
import grove_version_control_py_module
from mdai_file_py_module import MdaiError, MdaiFile
import operating_system_py_module
import orchard_py_module
import py_lib_py_module
import system_probe_py_module
import version_control_branch_py_module
from py_lib_py_module import CommittedFiles
import work_grove_py_module


_WORK_GROVE = "work_grove"
_TRIAL_WORK_GROVE = "trial_work_grove"
# `files` is long enough that a reader may take it in more than one read, so what an `@Agent` acts on comes before it.
_WARNINGS = "warnings"
_FILES = "files"

_BundleFiles = dict[str, str | dict[str, str]]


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


def _bundle_named_file(path: Path, *, source: CommittedFiles, files: _BundleFiles, warnings: list[str]) -> None:
	try:
		text = source.read_text(path)
	except FileNotFoundError:
		return
	except (OSError, RuntimeError, UnicodeError) as exc:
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
		primary = py_lib_py_module.primary_grove_folder() if py_lib_py_module.is_work_grove() else None
		place, orchard = orchard_py_module.orchard_place()
	except Exception as exc:
		warnings.append(f"Reading which folder this is failed: {_said(exc)}")
		return
	root = py_bootstrap.GROVE_FOLDER_ROOT
	payload["orchard"] = {"place": place, "path": None if orchard is None else str(orchard)}
	if orchard is not None:
		promise_facet = orchard_py_module.promise_facet_path(orchard)
		payload["orchard"]["name"] = promise_facet.stem
		try:
			source = CommittedFiles(root=orchard)
		except RuntimeError as exc:
			warnings.append(f"Reading the last commit of {orchard} failed: {_said(exc)}")
		else:
			for path in (promise_facet, orchard_py_module.charter_path(orchard)):
				_bundle_named_file(path, source=source, files=payload[_FILES], warnings=warnings)
	if primary is not None:
		payload["folder"] = {
			"kind": _kind_of(version_control_branch),
			"name": root.name,
			"work_grove_branch": version_control_branch,
			"path": str(root),
			"primary_grove_folder": str(primary),
		}
	elif version_control_branch == grove_version_control_py_module.DEV_BRANCH:
		payload["folder"] = {"kind": "primary_grove", "dev_branch": version_control_branch, "path": str(root)}
	else:
		payload["folder"] = {"kind": "primary_grove", "version_control_branch": version_control_branch, "path": str(root)}


def _kind_of(version_control_branch: str | None) -> str:
	return _TRIAL_WORK_GROVE if work_grove_py_module.is_trial_work_grove_branch(version_control_branch) else _WORK_GROVE


def _said(exc: Exception) -> str:
	return str(exc) or type(exc).__name__


def _acted_on_first(payload: dict) -> dict:
	first = {_WARNINGS: payload[_WARNINGS]} if _WARNINGS in payload else {}
	between = {key: value for key, value in payload.items() if key not in (_WARNINGS, _FILES)}
	return {**first, **between, _FILES: payload[_FILES]}


def _part(text: str, *, mdai_heading_path: list[str]) -> str:
	found = MdaiFile.from_text(text).get_mdai_heading(*mdai_heading_path)
	return f"{'#' * found.level} {found.mdai_heading}\n\n{found.mdai_heading_body}\n"


class _ReadingSource:
	"""A name and a group see the same files, even if a commit arrives between them."""

	def __init__(self, source: CommittedFiles, *, warnings: list[str]) -> None:
		self._shared = {path: data for path, data in source.read_all().items() if not py_lib_py_module.is_artifact_path(path)}
		try:
			snapshot = artifact_history_py_module.snapshot()
			self._artifacts = {path: data for path in snapshot.paths() if (data := snapshot.read_bytes(path)) is not None}
		except (OSError, RuntimeError, ValueError) as exc:
			warnings.append(f"Reading `@Artifact History` failed: {_said(exc)}")
			self._artifacts = {}
		self._files = self._shared | self._artifacts

	def text(self, filename: str) -> str:
		suffix = f"/{filename}"
		matches = [path for path in self._files if path == filename or path.endswith(suffix)]
		if not matches:
			raise RuntimeError(f"No committed file named {filename}")
		if len(matches) > 1:
			raise RuntimeError(f"More than one file named {filename}: {', '.join(matches)}")
		return self._files[matches[0]].decode("utf-8")

	@cached_property
	def records(self) -> list[dict]:
		return system_probe_py_module.scan_system_probe_records(files=self._shared, artifacts=self._artifacts, include_text=True)


def _bundled_files(source: CommittedFiles, *, warnings: list[str]) -> _BundleFiles:
	readings = _ReadingSource(source, warnings=warnings)
	try:
		wrapper = source.named("Prepare an Agent Py Script Wrapper.mdai")
		doc = MdaiFile.from_text(source.read_text(wrapper))
		section = doc.get_mdai_heading("Autoload")
		lines = [line.strip() for line in section.mdai_heading_body_text_lines if line.strip()]
		if not lines:
			raise ValueError("No readings listed")
	except (MdaiError, OSError, RuntimeError, ValueError) as exc:
		warnings.append(f"Reading `@Prepare an Agent Py Script Wrapper - Autoload` failed: {_said(exc)}")
		return {}

	files: _BundleFiles = {}
	for line in lines:
		try:
			if named := concept_reference_py_module.CONCEPT_REFERENCE_RE.fullmatch(line):
				name = named.group(1)
				stem, headings = concept_reference_py_module.split_mdai_heading_path(name)
				text = readings.text(f"{stem}.mdai")
				value = _part(text, mdai_heading_path=headings) if headings else text
			elif reading := re.fullmatch(r"`@System Probe`\s+`([^`]+)`", line):
				name = reading.group(1)
				options = system_probe_py_module.translate_filter(name)
				if "read" not in options:
					raise ValueError("Choose --read definition or --read text")
				value = system_probe_py_module.probe_system(system_probe_records=readings.records, **options)
			else:
				raise ValueError("Invalid entry")
			if name in files:
				raise ValueError("Repeated entry")
			files[name] = value
		except (MdaiError, OSError, RuntimeError, ValueError) as exc:
			warnings.append(f"Cannot read {line} in `## Autoload`: {_said(exc)}")
	return files


def _bundle_harness(
	files: _BundleFiles,
	*,
	source: CommittedFiles,
	environ: Mapping[str, str],
	warnings: list[str],
) -> None:
	try:
		harness = harness_detection.detected_instance(environ)
		if harness is None:
			warnings.append(harness_detection.not_detected_warning())
		else:
			text = source.read_text(source.named(harness.name))
			files[f"{harness.stem} - At Startup"] = _part(text, mdai_heading_path=["At Startup"])
	except (MdaiError, OSError, RuntimeError) as exc:
		warnings.append(f"Reading the instructions for the current `@Coding Agent Harness` failed: {_said(exc)}")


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
	warnings: list[str] = []
	with py_lib_py_module.one_commit() as source:
		bundle: dict = {"commit": source.commit, _FILES: _bundled_files(source, warnings=warnings)}
		_bundle_harness(bundle[_FILES], source=source, environ=env, warnings=warnings)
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
