import importlib
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache, cached_property, partial
from pathlib import Path
from types import ModuleType
from typing import Literal

import py_bootstrap

import artifact_history_py_module
import concept_reference_py_module
import py_lib_py_module
import system_probe_py_module
import version_control_py_module
from mdai_file_py_module import MDAI_SUFFIX, MdaiFile, MdaiHeadingNode, normalize_mdai_heading


# `@Heading Hook Standard - Providing a Heading Hook`
_PROVIDER_HEADING = "Provides a Heading Hook"
_PROVIDER = normalize_mdai_heading(_PROVIDER_HEADING)

# The stem of the `@Concept Hook - Provider` and the path to the `@Heading Hook` on its `@Promise Facet`.
_HookReference = tuple[str, tuple[str, ...]]


def _split(name: str) -> _HookReference:
	stem, mdai_heading_path = concept_reference_py_module.split_mdai_heading_path(name)
	return stem, tuple(normalize_mdai_heading(mdai_heading) for mdai_heading in mdai_heading_path)


def _hook_reference(heading_hook: str) -> _HookReference:
	name = heading_hook.strip().strip("`").removeprefix("@")
	stem, mdai_heading_path = _split(name)
	if len(mdai_heading_path) != 2 or mdai_heading_path[0] != _PROVIDER:
		raise ValueError(f"{name!r} does not name a `@Heading Hook`. Expected <Provider> - {_PROVIDER_HEADING} - <Name>")
	return stem, mdai_heading_path


# Every `@Heading Hook` in the files, with the first line that a section needs to use it.
def _provided(files: Iterable[tuple[str, str, str]]) -> dict[_HookReference, str]:
	first_lines = {}
	for concept, path, text in files:
		if Path(path).stem != concept:
			continue
		for section in MdaiFile.from_text(text).mdai_body_sections:
			if normalize_mdai_heading(section.mdai_heading) != _PROVIDER:
				continue
			for hook in section.mdai_headings:
				title = concept_reference_py_module.CONCEPT_REFERENCE_RE.sub(r"\1", hook.mdai_heading)
				name = f"{concept} - {_PROVIDER_HEADING} - {title}"
				first_lines[_split(name)] = f"`@{name}`"
	return first_lines


# The first line must contain only the `@Concept Reference` of the `@Heading Hook`.
def _reference(line: str) -> _HookReference | None:
	match = concept_reference_py_module.CONCEPT_REFERENCE_RE.fullmatch(line.strip())
	if match is None:
		return None
	stem, mdai_heading_path = _split(match.group(1))
	return (stem, mdai_heading_path) if mdai_heading_path[:1] == (_PROVIDER,) else None


# Every section with the `@Heading Hook` it names. A declaration names none and is left out.
def _sections(mdai_headings: Iterable[MdaiHeadingNode]) -> Iterator[tuple[MdaiHeadingNode, _HookReference | None]]:
	for mdai_heading_node in mdai_headings:
		inner = _sections(mdai_heading_node.mdai_headings)
		if normalize_mdai_heading(mdai_heading_node.mdai_heading) == _PROVIDER:
			yield from (section for section in inner if section[1] is not None)
			continue
		lines = mdai_heading_node.mdai_heading_body_text_lines
		yield mdai_heading_node, _reference(lines[0]) if lines else None
		yield from inner


# Keep everything after the first line, including all subsections.
def _answer(mdai_heading_node: MdaiHeadingNode) -> str:
	lines = mdai_heading_node.mdai_heading_body_lines
	first = next(index for index, line in enumerate(lines) if line.strip())
	return "\n".join(lines[first + 1:]).strip()


@dataclass
class _Scan:
	records: list[dict]

	@cached_property
	def files(self) -> list[tuple[str, str, str]]:
		selected = system_probe_py_module.probe_system(filetype=[MDAI_SUFFIX], system_probe_records=self.records)
		files = []
		for record in selected["system_probe_records"]:
			# An unclassified file has no known `@Concept Hook - Consumer`.
			if record["concept"] is None:
				continue
			if record["text"] is None:
				raise RuntimeError(record["structural_error"] or f"Cannot read {record['path']}")
			files.append((record["concept"], record["path"], record["text"]))
		return files


def _scan(
	_root: Path, *, shared_files: dict[str, bytes] | None = None, include_artifacts: bool = True,
	system_probe_records: list[dict] | None = None,
) -> _Scan:
	if system_probe_records is not None:
		return _Scan(system_probe_records)
	if shared_files is None:
		return _Scan(artifact_history_py_module.records(include_text=True))
	return _Scan(system_probe_py_module.scan_system_probe_records(
		files=shared_files, artifacts=None if include_artifacts else {}, include_text=True,
	))


def records() -> list[dict]:
	return _read.get()(py_bootstrap.GROVE_FOLDER_ROOT).records


def _shared_promise_facets(provider: str, *, commit: str, root: Path | None) -> list[tuple[str, str, str]]:
	# The provider's own title and every consumer's reference name the
	# provider. Search that commit alone, even while its files are being edited.
	files = []
	for path in version_control_py_module.paths_containing(
		provider, commit=commit, root=root, pattern=f"{py_bootstrap.CULTIVAR_INSTANCES}/*{MDAI_SUFFIX}"
	):
		promise_facet = Path(path)
		if promise_facet.stem == promise_facet.parent.name and not py_lib_py_module.is_artifact_path(path):
			text = version_control_py_module.text_at(path, commit=commit, root=root)
			if text is None:
				raise RuntimeError(f"Could not read {path} at {commit}")
			files.append((promise_facet.stem, path, text))
	return files


# One install or check reads several hooks. Share its view of the files only
# within that call, so the next check sees the next commit in each `@Grove`.
_read: ContextVar[Callable[[Path], _Scan]] = ContextVar("read", default=_scan)


@contextmanager
def one_scan(
	*, shared_files: dict[str, bytes] | None = None, include_artifacts: bool = True,
	system_probe_records: list[dict] | None = None,
) -> Iterator[None]:
	if system_probe_records is not None and (shared_files is not None or not include_artifacts):
		raise ValueError("Supply either a completed scan or the files to scan")
	if not include_artifacts and shared_files is None:
		shared_files = py_lib_py_module.CommittedFiles().read_all()
	with artifact_history_py_module.one_snapshot():
		read = partial(
			_scan, shared_files=shared_files, include_artifacts=include_artifacts, system_probe_records=system_probe_records,
		)
		token = _read.set(cache(read))
		try:
			yield
		finally:
			_read.reset(token)


def collect(heading_hook: str, *, shared_promise_facets_at: str | None = None, root: Path | None = None) -> list[dict]:
	hook = _hook_reference(heading_hook)
	mention = f"@{hook[0]}"
	sections: list[dict] = []
	files = (
		_read.get()(py_bootstrap.GROVE_FOLDER_ROOT).files
		if shared_promise_facets_at is None
		else _shared_promise_facets(hook[0], commit=shared_promise_facets_at, root=root)
	)
	if hook not in _provided(file for file in files if file[0] == hook[0]):
		raise ValueError(f"{heading_hook} names no `@Heading Hook` on the `@Promise Facet` of {hook[0]!r}")
	for concept, path, text in files:
		# Skip parsing files that never mention the `@Concept Hook - Provider`.
		if mention not in text:
			continue
		for mdai_heading_node, named in _sections(MdaiFile.from_text(text).mdai_body_sections):
			if named == hook:
				sections.append({
					"concept": concept,
					"path": path,
					"line": mdai_heading_node.line,
					"mdai_heading": mdai_heading_node.mdai_heading,
					"answer": _answer(mdai_heading_node),
				})
	return sorted(sections, key=lambda section: (section["concept"].casefold(), section["path"]))


def disconnected() -> list[tuple[str, int, str]]:
	# `collect` passes over each of these without a word.
	scan = _read.get()(py_bootstrap.GROVE_FOLDER_ROOT)
	provided = _provided(scan.files)
	first_lines = {title: first_line for (_, (_, title)), first_line in provided.items()}
	problems = []
	for record in scan.records:
		if not record["path"].endswith(MDAI_SUFFIX) or record["text"] is None:
			continue
		for section, named in _sections(MdaiFile.from_text(record["text"]).mdai_body_sections):
			title = normalize_mdai_heading(section.mdai_heading)
			if named is None and title in first_lines:
				problem = f"Start {section.mdai_heading} with {first_lines[title]}"
			elif named is not None and named not in provided:
				problem = f"{section.mdai_heading_body_text_lines[0].strip()} names no `@Heading Hook`"
			elif named is not None and record["concept"] is None:
				problem = f"{section.mdai_heading} is never collected here: {record['structural_error']}"
			else:
				continue
			problems.append((record["path"], section.line, problem))
	return problems


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def consumer_module(section: dict) -> ModuleType:
	name = py_lib_py_module.identifier_from_concept(section["concept"])
	return importlib.import_module(name + "_py_module")


@dataclass(frozen=True, kw_only=True)
class Response:
	reference: str
	section: dict | None
	status: Literal["ok", "warn", "fail"]
	value: object = None
	error: str | None = None


def _message(exc: Exception) -> str:
	return str(exc).strip() or type(exc).__name__


@dataclass(frozen=True, kw_only=True)
class Hook:
	reference: str
	respond: Callable[[dict, object], object]
	on_error: Literal["warn", "fail"]
	problem: Callable[[object], str | None] | None = None
	shared_promise_facets_at: Callable[[object], str] | None = None
	root: Path | None = None

	def __post_init__(self) -> None:
		if self.on_error not in ("warn", "fail"):
			raise ValueError("on_error must be 'warn' or 'fail'")

	@artifact_history_py_module.one_snapshot()
	def gather(self, *, report_error: Callable[[Response], object]) -> list:
		entries = []
		for response in self._responses(gather=True):
			if response.status == "ok":
				entries.extend(response.value)
			else:
				entries.append(report_error(response))
		return entries

	def _responses(self, *, result: object = None, gather: bool = False) -> list[Response]:
		try:
			if self.shared_promise_facets_at is None:
				sections = collect(self.reference)
			else:
				sections = collect(
					self.reference, shared_promise_facets_at=self.shared_promise_facets_at(result), root=self.root
				)
		except Exception as exc:
			return [Response(reference=self.reference, section=None, status=self.on_error, error=_message(exc))]

		responses = []
		for section in sections:
			value = None
			try:
				value = self.respond(section, result)
				if gather and not isinstance(value, list):
					raise TypeError("Expected a list of entries")
				error = self.problem(value) if self.problem is not None else None
			except Exception as exc:
				error = _message(exc)
			responses.append(Response(
				reference=self.reference, section=section, value=value,
				status="ok" if error is None else self.on_error, error=error,
			))
		return responses


@dataclass(frozen=True, kw_only=True)
class Outcome:
	before: list[Response]
	result: object
	succeeded: bool
	after: list[Response]
	error: str | None = None

	@property
	def ok(self) -> bool:
		return self.succeeded and all(response.status != "fail" for response in self.after)


@artifact_history_py_module.one_snapshot()
def run(
	*,
	before: Iterable[Hook] = (),
	operation: Callable[[list], object],
	succeeded: Callable[[object], bool] | None = None,
	after: Iterable[Hook] = (),
) -> Outcome:
	prepared = [response for hook in before for response in hook._responses()]
	if any(response.status == "fail" for response in prepared):
		return Outcome(before=prepared, result=None, succeeded=False, after=[])

	result = None
	try:
		result = operation([response.value for response in prepared if response.status == "ok"])
		success = succeeded is None or succeeded(result)
	except Exception as exc:
		return Outcome(before=prepared, result=result, succeeded=False, after=[], error=_message(exc))

	followed = [response for hook in after for response in hook._responses(result=result)] if success else []
	return Outcome(before=prepared, result=result, succeeded=success, after=followed)
