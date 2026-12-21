import importlib
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Literal

import py_bootstrap

import concept_reference_py_module
import py_lib_py_module
import system_probe_py_module
from mdai_file_py_module import MDAI_SUFFIX, MdaiError, MdaiFile, MdaiHeadingNode


# `@Heading Hook Standard - Providing a Heading Hook`
_PROVIDER_HEADING = "Provides a Heading Hook"

# The stem of the `@Concept Hook - Provider` and the path to the `@Heading Hook` on its `@Spec`.
_HookReference = tuple[str, tuple[str, ...]]


# Like the `@Mdai Linter`, ignore case and surrounding spaces when matching an `@Mdai Heading`.
def _key(mdai_heading: str) -> str:
	return mdai_heading.strip().casefold()


def _split(name: str) -> _HookReference:
	stem, mdai_heading_path = concept_reference_py_module.split_mdai_heading_path(name)
	return stem, tuple(_key(mdai_heading) for mdai_heading in mdai_heading_path)


def _resolve_hook(heading_hook: str) -> _HookReference:
	name = heading_hook.strip().strip("`").removeprefix("@")
	stem, mdai_heading_path = _split(name)
	if len(mdai_heading_path) != 2 or mdai_heading_path[0] != _key(_PROVIDER_HEADING):
		raise ValueError(f"{name!r} does not name a `@Heading Hook`. Expected <Provider> - {_PROVIDER_HEADING} - <Name>")
	try:
		section = MdaiFile.read_concept_reference(name, required=False)
	except MdaiError as exc:
		raise ValueError(f"{name!r} cannot be resolved to a `@Heading Hook`: {exc}") from None
	if section is None:
		raise ValueError(f"{name!r} names no `@Heading Hook` on the `@Spec` of {stem!r}")
	return stem, mdai_heading_path


# The first line must contain only the `@Concept Reference` of the `@Heading Hook`.
def _reference(line: str) -> _HookReference | None:
	match = concept_reference_py_module.CONCEPT_REFERENCE_RE.fullmatch(line.strip())
	return _split(match.group(1)) if match is not None else None


def _sections(mdai_heading_node: MdaiHeadingNode, *, hook: _HookReference) -> Iterator[MdaiHeadingNode]:
	lines = mdai_heading_node.mdai_heading_body_text_lines
	if lines and _reference(lines[0]) == hook:
		yield mdai_heading_node
	for child in mdai_heading_node.mdai_headings:
		yield from _sections(child, hook=hook)


# Keep everything after the first line, including all subsections.
def _answer(mdai_heading_node: MdaiHeadingNode) -> str:
	lines = mdai_heading_node.mdai_heading_body_lines
	first = next(index for index, line in enumerate(lines) if line.strip())
	return "\n".join(lines[first + 1:]).strip()


def _read_files(root: Path) -> list[tuple[str, str, str]]:
	files = []
	for record in system_probe_py_module.probe_system(filetype=[MDAI_SUFFIX])["system_probe_records"]:
		# An unclassified file has no known `@Concept Hook - Consumer`.
		if record["concept"] is not None:
			path = record["path"]
			files.append((record["concept"], path, (root / path).read_text(encoding="utf-8")))
	return files


# One install or check reads several hooks. Share its view of the files only
# within that call, so a later check sees each edit, removal and new file.
_read: ContextVar[Callable[[Path], list[tuple[str, str, str]]]] = ContextVar("read", default=_read_files)


@contextmanager
def one_scan() -> Iterator[None]:
	token = _read.set(cache(_read_files))
	try:
		yield
	finally:
		_read.reset(token)


def collect(heading_hook: str) -> list[dict]:
	hook = _resolve_hook(heading_hook)
	mention = f"@{hook[0]}"
	sections: list[dict] = []
	read = _read.get()
	for concept, path, text in read(py_bootstrap.GROVE_FOLDER_ROOT):
		# Skip parsing files that never mention the `@Concept Hook - Provider`.
		if mention not in text:
			continue
		for mdai_body_section in MdaiFile.from_text(text).mdai_body_sections:
			for mdai_heading_node in _sections(mdai_body_section, hook=hook):
				sections.append({
					"concept": concept,
					"path": path,
					"mdai_heading": mdai_heading_node.mdai_heading,
					"answer": _answer(mdai_heading_node),
				})
	return sorted(sections, key=lambda section: (section["concept"].casefold(), section["path"]))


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

	def __post_init__(self) -> None:
		if self.on_error not in ("warn", "fail"):
			raise ValueError("on_error must be 'warn' or 'fail'")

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
			sections = collect(self.reference)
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
