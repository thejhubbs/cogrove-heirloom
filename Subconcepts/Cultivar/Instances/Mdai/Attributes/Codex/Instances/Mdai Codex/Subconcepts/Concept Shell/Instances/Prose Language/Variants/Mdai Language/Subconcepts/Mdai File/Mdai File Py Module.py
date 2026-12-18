from dataclasses import dataclass, field

import hashlib
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, overload

import py_bootstrap

import mdai_element_py_module
import py_lib_py_module

from concept_reference_py_module import (
	CONCEPT_REFERENCE_RE,
	TextualConceptReference,
	check_text_for_concept_references,
	split_mdai_heading_path,
)


# The canonical `.mdai` suffix, owned here per `@Mdai File Py Module Wrapper - MDAI_SUFFIX` — file-ness is file domain.
# Python has no partial import, so `from mdai_file_py_module import
# MDAI_SUFFIX` executes this whole module; that is why `@Grove Version Control`
# is imported lazily, inside `write`.
MDAI_SUFFIX = ".mdai"

NO_LINT_DIRECTIVE = "<!-- mdai-no-lint -->"
NO_LINT_CONCEPT_REFERENCE_DIRECTIVE = "<!-- mdai-no-lint concept-reference -->"

# Whole-file first: where a file carries both, that is the one that holds.
_NO_LINT_DIRECTIVES = (NO_LINT_DIRECTIVE, NO_LINT_CONCEPT_REFERENCE_DIRECTIVE)

# =============================================================================
# `@Mdai File` document core. One public import carries the
# whole supported surface: `MdaiFile`, the node/block protocols it returns,
# the `@Mdai Table` live views, the finding/span types, and the public errors.
# Structure comes from `@Mdai Element`'s fence-aware scanner — nothing here
# re-walks lines with a second grammar.
# =============================================================================

_scan_mdai_heading_token = mdai_element_py_module.scan_mdai_heading_token
_step_fence = mdai_element_py_module.step_fence
_scan_mdai_elements = mdai_element_py_module.scan_mdai_elements
_is_separator_line = mdai_element_py_module.is_separator_line
_ScannedMdaiHeading = mdai_element_py_module.ScannedMdaiHeading
_ScannedMdaiSeparator = mdai_element_py_module.ScannedMdaiSeparator
_MDAI_SEPARATOR = mdai_element_py_module.SEPARATOR
_MDAI_HEADING_NODE_MIN_LEVEL = mdai_element_py_module.MDAI_HEADING_NODE_MIN_LEVEL
_MDAI_HEADING_NODE_MAX_LEVEL = mdai_element_py_module.MDAI_HEADING_NODE_MAX_LEVEL

_ROOT_LEVEL = 1
_ADDRESS_DELIMITER = " - "
_MDAI_FENCE_TAG = "mdai"
_BOM = "\ufeff"


class MdaiError(Exception):
	pass


class MdaiNotFoundError(MdaiError):
	pass


class MdaiAmbiguousAddressError(MdaiError):
	pass


class MdaiResolutionError(MdaiError):
	pass


class MdaiResolutionAbsentError(MdaiResolutionError):
	pass


class MdaiResolutionCollisionError(MdaiResolutionError):
	pass


class MdaiDetachedError(MdaiError):
	pass


class MdaiOwnershipError(MdaiError):
	pass


class MdaiWriteConflictError(MdaiError):
	pass


@dataclass(frozen=True)
class MdaiSourceSpan:
	start_line: int
	end_line: int


@dataclass(frozen=True)
class MdaiKeyLine:
	key: str
	value: str


def _read_key_block(lines: Sequence[str]) -> tuple[MdaiKeyLine, ...]:
	# `@Key Block Standard - Key Line`. A line with no value reads as an
	# empty one, so its owner refuses it in its own words.
	key_lines: list[MdaiKeyLine] = []
	for line in lines:
		stripped = line.strip()
		if not stripped:
			continue
		key, _, value = stripped.partition(" ")
		key_lines.append(MdaiKeyLine(key=key, value=value.strip()))
	return tuple(key_lines)


def _normalize_address(value: str) -> str:
	# `@Concept Reference Standard - Resolution`: a `@Concept Reference` in an `@Mdai Heading` matches by its name.
	return CONCEPT_REFERENCE_RE.sub(r"\1", value).strip().casefold()


def _is_blank(line: str) -> bool:
	return not line.strip()


def _opens_fence(line: str) -> bool:
	return _step_fence(line, open_run=0) != 0


def _mdai_heading_line(*, level: int, mdai_heading: str) -> str:
	return f"{'#' * level} {mdai_heading}"


def _as_input_lines(body: object) -> list[str]:
	if isinstance(body, str):
		return body.splitlines()
	if isinstance(body, (list, tuple)):
		lines: list[str] = []
		for item in body:
			if not isinstance(item, str):
				raise ValueError("body lines must be strings")
			lines.extend(item.splitlines() or [""])
		return lines
	raise ValueError("body must be a string or a list of strings")


def _normalize_body_lines(lines: Sequence[str]) -> tuple[str, ...]:
	# The one body-extraction semantic: edge blanks dropped, blank runs
	# collapsed to one, every line inside a fence kept verbatim.
	normalized: list[str] = []
	open_run = 0
	pending_blank = False
	for line in lines:
		after = _step_fence(line, open_run=open_run)
		if open_run:
			normalized.append(line)
			open_run = after
			continue
		if after:
			if normalized and pending_blank:
				normalized.append("")
			pending_blank = False
			normalized.append(line)
			open_run = after
			continue
		if _is_blank(line):
			pending_blank = True
			continue
		if normalized and pending_blank:
			normalized.append("")
		pending_blank = False
		normalized.append(line)
	return tuple(normalized)


def _split_blank_groups(
	lines: Sequence[str], *, origin: int = 1
) -> list[tuple[list[str], MdaiSourceSpan]]:
	# `origin` is the 1-indexed source line of `lines[0]`. The span covers
	# the group's own content lines, not the blank rhythm around them.
	groups: list[tuple[list[str], MdaiSourceSpan]] = []
	current: list[str] = []
	start_line: int | None = None
	end_line: int | None = None
	open_run = 0
	for index, line in enumerate(lines):
		line_no = origin + index
		after = _step_fence(line, open_run=open_run)
		if open_run:
			current.append(line)
			end_line = line_no
			open_run = after
			continue
		if after:
			if start_line is None:
				start_line = line_no
			current.append(line)
			end_line = line_no
			open_run = after
			continue
		if _is_blank(line):
			if current and start_line is not None and end_line is not None:
				groups.append((
					current,
					MdaiSourceSpan(start_line=start_line, end_line=end_line),
				))
				current = []
				start_line = None
				end_line = None
			continue
		if start_line is None:
			start_line = line_no
		current.append(line)
		end_line = line_no
	if current and start_line is not None and end_line is not None:
		groups.append((
			current,
			MdaiSourceSpan(start_line=start_line, end_line=end_line),
		))
	return groups


def _fences_balanced(lines: Sequence[str]) -> bool:
	open_run = 0
	for line in lines:
		open_run = _step_fence(line, open_run=open_run)
	return open_run == 0


def _scan_mdai_preamble_end(lines: Sequence[str]) -> tuple[int, bool]:
	# The `@Mdai Preamble` ends at the first top-level `---` — its
	# boundary — or, when a document forgot its boundary, at the first
	# top-level `@Mdai Heading` of H2 or deeper, which belongs to the `@Mdai Body`
	# rather than the `@Mdai Preamble`.
	open_run = 0
	for index, line in enumerate(lines):
		after = _step_fence(line, open_run=open_run)
		if open_run or after:
			open_run = after
			continue
		if _is_separator_line(line):
			return index, True
		mdai_heading_token = _scan_mdai_heading_token(line)
		if mdai_heading_token is not None and mdai_heading_token[0] >= _MDAI_HEADING_NODE_MIN_LEVEL:
			return index, False
	return len(lines), False


def _reject_structure(lines: Sequence[str], *, message: str) -> None:
	for token in _scan_mdai_elements(lines):
		if isinstance(token, _ScannedMdaiSeparator):
			raise ValueError(message)
		if (
			isinstance(token, _ScannedMdaiHeading)
			and token.level >= _MDAI_HEADING_NODE_MIN_LEVEL
		):
			raise ValueError(message)


class MdaiTextBlock:
	# Text ahead of the first H2, which the structured builders correctly
	# refuse to create: retained so a tolerant parse stays diagnosable and
	# repairable.

	def __init__(
		self,
		*,
		lines: Sequence[str],
		document: MdaiFile | None = None,
		source_span: MdaiSourceSpan | None = None,
	) -> None:
		self._lines = _normalize_body_lines(lines)
		self._document = document
		self._source_span = source_span
		self._detached = False
		self._chunk_index = -1
		self._index_revision = -1

	@property
	def lines(self) -> tuple[str, ...]:
		return self._lines

	@property
	def text(self) -> str:
		return "\n".join(self._lines).strip()

	@property
	def source_span(self) -> MdaiSourceSpan | None:
		return self._source_span

	@property
	def line(self) -> int | None:
		if self._detached or self._document is None:
			return None
		return self._document._line_of(self)

	def replace(self, text: str | list[str]) -> MdaiTextBlock:
		self._guard_attached()
		lines = _normalize_body_lines(_as_input_lines(text))
		if not lines:
			raise ValueError("replacement text is empty; call remove() instead")
		if not _fences_balanced(lines):
			raise ValueError("replacement leaves an unterminated code fence")
		_reject_structure(
			lines,
			message=(
				"a text block holds no `@Mdai Heading`; build each one "
				"through append_mdai_heading"
			),
		)
		document = self._document
		self._lines = lines
		document._bump_revision()
		return self

	def remove(self) -> None:
		self._guard_attached()
		document = self._document
		document._remove_block(self)
		self._detached = True
		self._document = None
		document._bump_revision()

	def _guard_attached(self) -> None:
		if self._detached or self._document is None:
			raise MdaiDetachedError("this block is no longer attached to a document")

	def _needs_separator(self) -> bool:
		return False


class _MdaiNodeOwner:
	# `@Mdai File Py Module Wrapper - MdaiHeadingNode` composes the same
	# child, query, and mutate members onto the document root and onto the
	# node of every `@Mdai Heading`, so one address means one thing at both.

	def _owner_document(self) -> MdaiFile:
		raise NotImplementedError

	def _owner_level(self) -> int:
		raise NotImplementedError

	def _owner_children(self) -> list[MdaiHeadingNode]:
		raise NotImplementedError

	def _owner_place(
		self, node: MdaiHeadingNode, *, before: MdaiHeadingNode | None
	) -> None:
		raise NotImplementedError

	def _owner_detach(self, node: MdaiHeadingNode) -> None:
		raise NotImplementedError

	def _owner_guard(self) -> None:
		raise NotImplementedError

	@overload
	def get_mdai_heading(
		self, *path: str, required: Literal[True] = True
	) -> MdaiHeadingNode:
		...

	@overload
	def get_mdai_heading(
		self, *path: str, required: Literal[False]
	) -> MdaiHeadingNode | None:
		...

	def get_mdai_heading(
		self, *path: str, required: bool = True
	) -> MdaiHeadingNode | None:
		if not path:
			raise ValueError("get_mdai_heading needs at least one `@Mdai Heading`")
		owner: _MdaiNodeOwner = self
		found: MdaiHeadingNode | None = None
		for segment in path:
			found = _match_child(owner, mdai_heading=segment)
			if found is None:
				if required:
					raise MdaiNotFoundError(
						f"no `@Mdai Heading` {segment!r} under {_owner_label(owner)}"
					)
				return None
			owner = found
		return found

	@overload
	def key_block(
		self, *path: str, required: Literal[True] = True
	) -> tuple[MdaiKeyLine, ...]:
		...

	@overload
	def key_block(
		self, *path: str, required: Literal[False]
	) -> tuple[MdaiKeyLine, ...] | None:
		...

	def key_block(
		self, *path: str, required: bool = True
	) -> tuple[MdaiKeyLine, ...] | None:
		# A node with no path reads its own text; the document root has none.
		if path:
			node = self.get_mdai_heading(*path, required=required)
			if node is None:
				return None
		elif isinstance(self, MdaiHeadingNode):
			node = self
		else:
			raise ValueError("key_block needs at least one `@Mdai Heading`")
		return _read_key_block(node._mdai_heading_body_text_lines)

	@property
	def mdai_tables(self) -> tuple[MdaiTable, ...]:
		return tuple(
			MdaiTable(node)
			for node in _walk_mdai_table_candidates(self._owner_children())
			if _is_mdai_table(node)
		)

	@overload
	def mdai_table(self, *path: str, required: Literal[True] = True) -> MdaiTable:
		...

	@overload
	def mdai_table(self, *path: str, required: Literal[False]) -> MdaiTable | None:
		...

	def mdai_table(self, *path: str, required: bool = True) -> MdaiTable | None:
		if not path:
			raise ValueError("mdai_table needs at least one `@Mdai Heading`")
		node = self.get_mdai_heading(*path, required=False)
		if node is None or not _is_mdai_table(node):
			if required:
				raise MdaiNotFoundError(f"no `@Mdai Table` at {' - '.join(path)!r}")
			return None
		return MdaiTable(node)

	def upsert_mdai_table(self, mdai_heading: str, *, before: str | None = None) -> MdaiTable:
		self._owner_guard()
		# Found first: an existing `@Mdai Table` answers to any casing. Only a
		# new `@Mdai Heading` has to end in its suffix.
		existing = _match_child(self, mdai_heading=mdai_heading)
		if existing is not None:
			if not _is_mdai_table(existing):
				raise ValueError(
					f"{existing._mdai_heading!r} already stands under {_owner_label(self)} "
					"and is no `@Mdai Table`"
				)
			if before is not None:
				anchor = _resolve_sibling(self, before=before)
				if anchor is existing:
					raise ValueError("before names the upsert target itself")
				self._owner_detach(existing)
				self._owner_place(existing, before=anchor)
				self._owner_document()._bump_revision()
			return MdaiTable(existing)
		if not _names_mdai_table(mdai_heading.strip()):
			raise ValueError(
				f"the `@Mdai Heading` of an `@Mdai Table` must end with the format suffix "
				f"{_MDAI_TABLE_SUFFIX!r} as its final word"
			)
		if self._owner_level() + 1 > _MDAI_TABLE_MAX_LEVEL:
			raise ValueError(
				f"an `@Mdai Table` stands at H{_MDAI_TABLE_MAX_LEVEL} at most, "
				"so that its columns fit"
			)
		if isinstance(self, MdaiHeadingNode) and _within_mdai_table(self, inclusive=True):
			raise ValueError(
				f"{_owner_label(self)} is part of an `@Mdai Table`, so nothing under it is one"
			)
		created = (
			self.append_mdai_heading(mdai_heading, mdai_heading_body="")
			if before is None
			else self.insert_mdai_heading(mdai_heading, mdai_heading_body="", before=before)
		)
		return MdaiTable(created)

	def remove_mdai_table(self, mdai_heading: str) -> None:
		self._owner_guard()
		node = _match_child(self, mdai_heading=mdai_heading)
		if node is None or not _is_mdai_table(node):
			raise MdaiNotFoundError(
				f"no `@Mdai Table` {mdai_heading!r} under {_owner_label(self)} to remove"
			)
		node.remove()

	def append_mdai_heading(
		self, mdai_heading: str, *, mdai_heading_body: str | list[str] = ""
	) -> MdaiHeadingNode:
		return self._create_mdai_heading(
			mdai_heading=mdai_heading, mdai_heading_body=mdai_heading_body, before=None, positioned=False
		)

	def insert_mdai_heading(
		self, mdai_heading: str, *, mdai_heading_body: str | list[str] = "", before: str
	) -> MdaiHeadingNode:
		return self._create_mdai_heading(
			mdai_heading=mdai_heading, mdai_heading_body=mdai_heading_body, before=before, positioned=True
		)

	def replace_mdai_heading(
		self, mdai_heading: str, *, mdai_heading_body: str | list[str]
	) -> MdaiHeadingNode:
		self._owner_guard()
		node = _match_child(self, mdai_heading=mdai_heading)
		if node is None:
			raise MdaiNotFoundError(
				f"no `@Mdai Heading` {mdai_heading!r} under {_owner_label(self)} to replace"
			)
		lines, children = _parse_mdai_heading_body(mdai_heading_body, owner_level=node._level)
		node._replace_content(lines=lines, children=children)
		self._owner_document()._bump_revision()
		return node

	def upsert_mdai_heading(
		self,
		mdai_heading: str,
		*,
		mdai_heading_body: str | list[str],
		before: str | None = None,
	) -> MdaiHeadingNode:
		self._owner_guard()
		node = _match_child(self, mdai_heading=mdai_heading)
		if node is None:
			return self._create_mdai_heading(
				mdai_heading=mdai_heading,
				mdai_heading_body=mdai_heading_body,
				before=before,
				positioned=before is not None,
			)
		anchor = _resolve_sibling(self, before=before) if before is not None else None
		if anchor is node:
			raise ValueError("before names the upsert target itself")
		lines, children = _parse_mdai_heading_body(mdai_heading_body, owner_level=node._level)
		node._replace_content(lines=lines, children=children)
		if anchor is not None:
			self._owner_detach(node)
			self._owner_place(node, before=anchor)
		self._owner_document()._bump_revision()
		return node

	def remove_mdai_heading(self, mdai_heading: str) -> None:
		self._owner_guard()
		node = _match_child(self, mdai_heading=mdai_heading)
		if node is None:
			raise MdaiNotFoundError(
				f"no `@Mdai Heading` {mdai_heading!r} under {_owner_label(self)} to remove"
			)
		self._owner_detach(node)
		node._parent = None
		_detach_subtree(node)
		self._owner_document()._bump_revision()

	def _create_mdai_heading(
		self,
		*,
		mdai_heading: str,
		mdai_heading_body: str | list[str],
		before: str | None,
		positioned: bool,
	) -> MdaiHeadingNode:
		self._owner_guard()
		level = self._owner_level() + 1
		if level > _MDAI_HEADING_NODE_MAX_LEVEL:
			raise ValueError(
				f"an H{_MDAI_HEADING_NODE_MAX_LEVEL} cannot take children"
			)
		clean = _validate_written_mdai_heading(
			mdai_heading, level=level, siblings=self._owner_children()
		)
		anchor = _resolve_sibling(self, before=before) if positioned else None
		lines, children = _parse_mdai_heading_body(mdai_heading_body, owner_level=level)
		document = self._owner_document()
		node = MdaiHeadingNode(mdai_heading=clean, level=level)
		node._mdai_heading_body_text_lines = list(lines)
		node._parent = self
		node._document = document
		node._adopt_children(children)
		self._owner_place(node, before=anchor)
		document._bump_revision()
		return node


class MdaiHeadingNode(_MdaiNodeOwner):
	def __init__(self, *, mdai_heading: str, level: int) -> None:
		self._mdai_heading = mdai_heading
		self._level = level
		self._parent: _MdaiNodeOwner | None = None
		self._document: MdaiFile | None = None
		self._mdai_heading_body_text_lines: list[str] = []
		self._children: list[MdaiHeadingNode] = []
		self._source_span: MdaiSourceSpan | None = None
		self._span_start: int | None = None
		self._span_end: int | None = None
		self._detached = False
		self._chunk_index = -1
		self._index_revision = -1

	@property
	def mdai_heading(self) -> str:
		return self._mdai_heading

	@mdai_heading.setter
	def mdai_heading(self, value: str) -> None:
		self._guard_attached()
		siblings = self._parent._owner_children()
		self._mdai_heading = _validate_written_mdai_heading(
			value, level=self._level, siblings=siblings, existing=self
		)
		self._document._bump_revision()

	@property
	def level(self) -> int:
		return self._level

	@property
	def source_span(self) -> MdaiSourceSpan | None:
		return self._source_span

	@property
	def line(self) -> int | None:
		if self._detached or self._document is None:
			return None
		return self._document._line_of(self)

	@property
	def parent(self) -> MdaiHeadingNode | MdaiFile | None:
		return self._parent

	@property
	def mdai_heading_body_text_lines(self) -> tuple[str, ...]:
		return tuple(self._mdai_heading_body_text_lines)

	@property
	def mdai_heading_body_text(self) -> str:
		return "\n".join(self._mdai_heading_body_text_lines).strip()

	@property
	def mdai_heading_body_lines(self) -> tuple[str, ...]:
		chunks: list[list[str]] = []
		_extend_mdai_heading_chunks(self, chunks=chunks, revision=None)
		return tuple(_flatten_chunks(chunks[1:]))

	@property
	def mdai_heading_body(self) -> str:
		return "\n".join(self.mdai_heading_body_lines).strip()

	@property
	def mdai_headings(self) -> tuple[MdaiHeadingNode, ...]:
		return tuple(self._children)

	def set_mdai_heading_body(self, mdai_heading_body: str | list[str]) -> MdaiHeadingNode:
		self._guard_attached()
		lines, children = _parse_mdai_heading_body(mdai_heading_body, owner_level=self._level)
		self._replace_content(lines=lines, children=children)
		self._document._bump_revision()
		return self

	def remove(self) -> None:
		self._guard_attached()
		document = self._document
		parent = self._parent
		if parent is None:
			raise MdaiOwnershipError("this `@Mdai Heading` has no parent to detach from")
		parent._owner_detach(self)
		self._parent = None
		_detach_subtree(self)
		document._bump_revision()

	def _owner_document(self) -> MdaiFile:
		return self._document

	def _owner_level(self) -> int:
		return self._level

	def _owner_children(self) -> list[MdaiHeadingNode]:
		return self._children

	def _owner_place(
		self, node: MdaiHeadingNode, *, before: MdaiHeadingNode | None
	) -> None:
		if before is None:
			self._children.append(node)
		else:
			self._children.insert(self._children.index(before), node)

	def _owner_detach(self, node: MdaiHeadingNode) -> None:
		if not any(child is node for child in self._children):
			raise MdaiOwnershipError(
				f"{node._mdai_heading!r} is not a child of {self._mdai_heading!r}"
			)
		self._children = [child for child in self._children if child is not node]

	def _owner_guard(self) -> None:
		self._guard_attached()

	def _guard_attached(self) -> None:
		if self._detached or self._document is None:
			raise MdaiDetachedError(
				"this `@Mdai Heading` is no longer attached to a document"
			)

	def _needs_separator(self) -> bool:
		return self._level == _MDAI_HEADING_NODE_MIN_LEVEL

	def _adopt_children(self, children: Sequence[MdaiHeadingNode]) -> None:
		for child in children:
			child._parent = self
			child._bind_document(self._document)
			self._children.append(child)

	def _bind_document(self, document: MdaiFile | None) -> None:
		self._document = document
		self._detached = False
		for child in self._children:
			child._bind_document(document)

	def _replace_content(
		self, *, lines: Sequence[str], children: Sequence[MdaiHeadingNode]
	) -> None:
		for child in self._children:
			child._parent = None
			_detach_subtree(child)
		self._children = []
		self._mdai_heading_body_text_lines = list(lines)
		self._adopt_children(children)


MdaiBlock = MdaiHeadingNode | MdaiTextBlock


def _owner_label(owner: _MdaiNodeOwner) -> str:
	if isinstance(owner, MdaiHeadingNode):
		return repr(owner._mdai_heading)
	return "the document root"


def _mdai_fences(lines: Sequence[str]) -> list[tuple[int, list[str]]]:
	# Each closed `mdai`-tagged fence in `lines`: the index of its opening
	# line, and the lines between its delimiters.
	fences: list[tuple[int, list[str]]] = []
	open_run = 0
	opened_at = 0
	tagged = False
	content: list[str] = []
	for index, line in enumerate(lines):
		after = _step_fence(line, open_run=open_run)
		if not open_run and after:
			opened_at = index
			tagged = line[after:].strip() == _MDAI_FENCE_TAG
			content = []
		elif open_run and not after:
			if tagged:
				fences.append((opened_at, content))
		elif open_run:
			content.append(line)
		open_run = after
	return fences


def _mdai_fence_documents(node: MdaiHeadingNode) -> list[MdaiFile]:
	# Each `mdai`-tagged fence in the `@Mdai Heading - Body - Text` of `node`, parsed as its own
	# document, per `@Concept Reference Standard - Format - Fenced Mdai Heading`.
	# A fence that never closes holds nothing.
	return [
		MdaiFile.from_text("\n".join(content) + "\n")
		for _opened_at, content in _mdai_fences(node._mdai_heading_body_text_lines)
	]


def _concept_reference_children(owner: _MdaiNodeOwner) -> list[MdaiHeadingNode]:
	# What a `@Concept Reference Standard - Format - Heading Path` can step to
	# from here: the real children, then each top-level `@Mdai Heading` in each
	# `mdai` fence that the `@Mdai Heading` here holds. Only the walk of one
	# reads a fence; `get_mdai_heading` keeps it as text.
	children = list(owner._owner_children())
	if isinstance(owner, MdaiHeadingNode):
		for fenced in _mdai_fence_documents(owner):
			children.extend(fenced._owner_children())
	return children


def _match_child(
	owner: _MdaiNodeOwner, *, mdai_heading: str, fenced: bool = False
) -> MdaiHeadingNode | None:
	if not isinstance(mdai_heading, str) or not mdai_heading.strip():
		raise ValueError("each `@Mdai Heading` of an address must be a nonblank string")
	normalized = _normalize_address(mdai_heading)
	children = _concept_reference_children(owner) if fenced else owner._owner_children()
	matches = [
		child
		for child in children
		if _normalize_address(child._mdai_heading) == normalized
	]
	if len(matches) > 1:
		raise MdaiAmbiguousAddressError(
			f"{len(matches)} under {_owner_label(owner)} match the `@Mdai Heading` "
			f"{mdai_heading!r}"
		)
	return matches[0] if matches else None


def _walk_concept_reference_path(
	document: MdaiFile, *, segments: Sequence[str], required: bool
) -> MdaiHeadingNode | None:
	# `get_mdai_heading`'s walk, widened to `mdai` fences.
	owner: _MdaiNodeOwner = document
	found: MdaiHeadingNode | None = None
	for segment in segments:
		found = _match_child(owner, mdai_heading=segment, fenced=True)
		if found is None:
			if required:
				raise MdaiNotFoundError(
					f"no `@Mdai Heading` {segment!r} under {_owner_label(owner)}"
				)
			return None
		owner = found
	return found


def _resolve_sibling(owner: _MdaiNodeOwner, *, before: str) -> MdaiHeadingNode:
	node = _match_child(owner, mdai_heading=before)
	if node is None:
		raise MdaiNotFoundError(
			f"no `@Mdai Heading` {before!r} under {_owner_label(owner)} to position "
			"before"
		)
	return node


def _validate_written_mdai_heading(
	mdai_heading: str,
	*,
	level: int,
	siblings: Sequence[MdaiHeadingNode],
	existing: MdaiHeadingNode | None = None,
) -> str:
	if not isinstance(mdai_heading, str):
		raise ValueError("an `@Mdai Heading` must be a string")
	if "\n" in mdai_heading:
		raise ValueError("an `@Mdai Heading` is one line")
	clean = mdai_heading.strip()
	if not clean:
		raise ValueError("an `@Mdai Heading` cannot be blank")
	if _scan_mdai_heading_token(clean) is not None:
		raise ValueError(
			"an `@Mdai Heading` is given without its hashes; its level comes "
			"from where it is placed"
		)
	if _ADDRESS_DELIMITER in clean:
		raise ValueError(
			f"{_ADDRESS_DELIMITER!r} is the address delimiter and cannot "
			"appear in an `@Mdai Heading`"
		)
	normalized = _normalize_address(clean)
	for sibling in siblings:
		if sibling is existing:
			continue
		if _normalize_address(sibling._mdai_heading) == normalized:
			raise ValueError(
				f"a sibling `@Mdai Heading` already matches {clean!r} "
				"case-insensitively"
			)
	return clean


def _validate_mdai_file_title(mdai_file_title: str) -> str:
	if not isinstance(mdai_file_title, str):
		raise ValueError("an `@Mdai File Title` must be a string")
	if "\n" in mdai_file_title:
		raise ValueError("an `@Mdai File Title` is one line")
	clean = mdai_file_title.strip()
	if not clean:
		raise ValueError("an `@Mdai File Title` cannot be blank")
	if _ADDRESS_DELIMITER in clean:
		raise ValueError(
			f"{_ADDRESS_DELIMITER!r} is the address delimiter and cannot "
			"appear in an `@Mdai File Title`"
		)
	return clean


def _validate_definition(definition: str) -> str:
	if not isinstance(definition, str):
		raise ValueError("a definition must be a string, or None to clear it")
	if "\n" in definition:
		raise ValueError("a definition is one line")
	clean = definition.strip()
	if not clean:
		raise ValueError("a definition cannot be blank; assign None to clear it")
	if _scan_mdai_heading_token(clean) is not None:
		raise ValueError("a definition line cannot be an `@Mdai Heading`")
	if clean == _MDAI_SEPARATOR or _opens_fence(clean):
		raise ValueError(
			"a definition line cannot be a separator or a code fence"
		)
	return clean


def _validate_structured_body(lines: Sequence[str], *, owner_level: int) -> None:
	if not _fences_balanced(lines):
		# A body whose fence never closes would swallow every sibling and
		# child the next parse reads, so the builders refuse to create one
		# even though a tolerant parse retains it from source.
		raise ValueError("body input leaves an unterminated code fence")
	for token in _scan_mdai_elements(lines):
		if isinstance(token, _ScannedMdaiSeparator):
			if owner_level > _ROOT_LEVEL:
				raise ValueError(
					"a structural separator in body input would escape the "
					"`@Mdai Heading` that owns it"
				)
			continue
		if not isinstance(token, _ScannedMdaiHeading):
			continue
		if token.level <= owner_level:
			raise ValueError(
				f"each `@Mdai Heading` in it must be deeper than H{owner_level}; found "
				f"H{token.level} {token.mdai_heading!r}"
			)


def _parse_mdai_heading_body(
	mdai_heading_body: str | list[str], *, owner_level: int
) -> tuple[tuple[str, ...], list[MdaiHeadingNode]]:
	lines = _as_input_lines(mdai_heading_body)
	_validate_structured_body(lines, owner_level=owner_level)
	own, _, children = _build_subtree(
		lines, owner_level=owner_level, line_offset=None, strict=True
	)
	return _normalize_body_lines(own), children


def _build_subtree(
	lines: Sequence[str],
	*,
	owner_level: int,
	line_offset: int | None,
	strict: bool,
) -> tuple[list[str], MdaiSourceSpan | None, list[MdaiHeadingNode]]:
	own: list[str] = []
	own_bounds: list[int] = []
	children: list[MdaiHeadingNode] = []
	stack: list[MdaiHeadingNode] = []

	def absolute(index: int) -> int | None:
		return None if line_offset is None else line_offset + index + 1

	def touch(end_line: int | None) -> None:
		if end_line is None:
			return
		for node in stack:
			if node._span_end is None or end_line > node._span_end:
				node._span_end = end_line

	def sink(sunk: list[str], *, start_index: int) -> None:
		# Text of the `@Mdai Body` belongs to the deepest open `@Mdai Heading`. The
		# root sink only ever fills before the first one, because the one token that
		# empties the stack is a separator and the scanner emits a separator
		# solely ahead of an H2.
		if stack:
			stack[-1]._mdai_heading_body_text_lines.extend(sunk)
		content = [offset for offset, line in enumerate(sunk) if not _is_blank(line)]
		if not stack:
			own.extend(sunk)
			for offset in (content[:1] + content[-1:]) if content else []:
				bound = absolute(start_index + offset)
				if bound is not None:
					own_bounds.append(bound)
		if content:
			# Provenance covers the content itself, not the blank rhythm that
			# separates it from the next structural line.
			touch(absolute(start_index + content[-1]))

	for token in _scan_mdai_elements(lines):
		if isinstance(token, _ScannedMdaiSeparator):
			del stack[:]
			continue
		if isinstance(token, _ScannedMdaiHeading):
			level = token.level
			if level < _MDAI_HEADING_NODE_MIN_LEVEL:
				# Only H2 through H6 are structural; an H1 line is text of
				# the `@Mdai Body` that survives verbatim.
				sink(
					[_mdai_heading_line(level=level, mdai_heading=token.mdai_heading)],
					start_index=token.line_index,
				)
				continue
			while stack and stack[-1]._level >= level:
				stack.pop()
			parent = stack[-1] if stack else None
			siblings = parent._children if parent is not None else children
			mdai_heading = token.mdai_heading
			if strict:
				mdai_heading = _validate_written_mdai_heading(
					mdai_heading, level=level, siblings=siblings
				)
			node = MdaiHeadingNode(mdai_heading=mdai_heading, level=level)
			start = absolute(token.line_index)
			node._span_start = start
			node._span_end = start
			touch(start)
			siblings.append(node)
			node._parent = parent
			stack.append(node)
			continue
		if all(_is_blank(line) for line in token.lines):
			# A blank run between two H1 lines is the blank between two lines
			# of text, so it is kept for the normalizer to collapse. With no
			# text before it, there is nothing for it to stand after.
			if stack:
				stack[-1]._mdai_heading_body_text_lines.extend(token.lines)
			elif own:
				own.extend(token.lines)
			continue
		sink(list(token.lines), start_index=token.line_index)

	_finalize_nodes(children)
	own_span = (
		MdaiSourceSpan(start_line=min(own_bounds), end_line=max(own_bounds))
		if own_bounds
		else None
	)
	return own, own_span, children


def _finalize_nodes(nodes: Sequence[MdaiHeadingNode]) -> None:
	for node in nodes:
		node._mdai_heading_body_text_lines = list(_normalize_body_lines(node._mdai_heading_body_text_lines))
		if node._span_start is not None and node._span_end is not None:
			node._source_span = MdaiSourceSpan(
				start_line=node._span_start, end_line=node._span_end
			)
		_finalize_nodes(node._children)


def _detach_subtree(node: MdaiHeadingNode) -> None:
	# The removed subtree keeps its internal parent chain; only its document
	# attachment goes.
	node._detached = True
	node._document = None
	for child in node._children:
		_detach_subtree(child)


def _extend_mdai_heading_chunks(
	node: MdaiHeadingNode, *, chunks: list[list[str]], revision: int | None
) -> None:
	if revision is not None:
		node._chunk_index = len(chunks)
		node._index_revision = revision
	chunks.append([_mdai_heading_line(level=node._level, mdai_heading=node._mdai_heading)])
	if node._mdai_heading_body_text_lines:
		chunks.append(list(node._mdai_heading_body_text_lines))
	for child in node._children:
		_extend_mdai_heading_chunks(child, chunks=chunks, revision=revision)


def _flatten_chunks(chunks: Sequence[list[str]]) -> list[str]:
	lines: list[str] = []
	for index, chunk in enumerate(chunks):
		if index:
			lines.append("")
		lines.extend(chunk)
	return lines


def _mdai_heading_node_lines(node: MdaiHeadingNode) -> list[str]:
	chunks: list[list[str]] = []
	_extend_mdai_heading_chunks(node, chunks=chunks, revision=None)
	return _flatten_chunks(chunks)


def _build_region(
	lines: Sequence[str], *, line_offset: int | None, strict: bool
) -> list[object]:
	own, own_span, nodes = _build_subtree(
		lines, owner_level=_ROOT_LEVEL, line_offset=line_offset, strict=strict
	)
	blocks: list[object] = []
	if own:
		blocks.append(MdaiTextBlock(lines=own, source_span=own_span))
	blocks.extend(nodes)
	return blocks



def _fold_no_lint(blocks: list[object]) -> str | None:
	# The directive lives after the first `---`, in the first bucket of the
	# `@Mdai Body` — identity, not an `@Mdai Body Section` with no `@Mdai Body Section - Title`. Returns the
	# form found. A line that only resembles a directive is not one, and stays
	# text of the `@Mdai Body`.
	if not blocks or not isinstance(blocks[0], MdaiTextBlock):
		return None
	block = blocks[0]
	written = {line.strip() for line in block._lines}
	found = next(
		(form for form in _NO_LINT_DIRECTIVES if form in written), None
	)
	if found is None:
		return None
	kept = [
		line for line in block._lines if line.strip() not in _NO_LINT_DIRECTIVES
	]
	remaining = _normalize_body_lines(kept)
	if remaining:
		block._lines = remaining
	else:
		del blocks[0]
	return found


def _sha256_hex(data: bytes) -> str:
	return hashlib.sha256(data).hexdigest()


def _same_destination(*, loaded: Path | None, target: Path) -> bool:
	if loaded is None:
		return False
	try:
		return loaded.resolve() == target.resolve()
	except OSError:
		return loaded == target


def _validate_commit_message_shape(message: str) -> None:
	if not isinstance(message, str) or not message.strip():
		raise ValueError(
			"a commit message must be a nonblank string naming the "
			"operation and the affected handle"
		)


def _validate_repository_membership(target: Path) -> None:
	# `commit_writeset` adds every path relative to
	# `py_bootstrap.GROVE_FOLDER_ROOT`; a path outside it would fail deep inside
	# that call with a bare `Path.relative_to` `ValueError`. Checking here,
	# before any byte touches the destination, keeps the write/commit
	# door's own typed failure and never leaves a partial write behind it.
	root = py_bootstrap.GROVE_FOLDER_ROOT.resolve()
	resolved = target.resolve()
	if not resolved.is_relative_to(root):
		raise ValueError(
			f"{target} is outside the repository at {root}; a committed "
			"write must target a path the `@Grove` tracks"
		)


def _atomic_replace_file(target: Path, *, data: bytes) -> None:
	# Same-directory temp file, flush, one atomic rename. Binary mode
	# writes the already-encoded bytes verbatim, so there is no newline
	# translation to disable -- it never enters the picture.
	descriptor, temp_name = tempfile.mkstemp(
		dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
	)
	temp_path = Path(temp_name)
	try:
		with os.fdopen(descriptor, "wb") as handle:
			handle.write(data)
			handle.flush()
		os.replace(temp_path, target)
	except BaseException:
		temp_path.unlink(missing_ok=True)
		raise


class MdaiFile(_MdaiNodeOwner):
	def __init__(self) -> None:
		self._path: Path | None = None
		self._source_digest: str | None = None
		self._mdai_file_title: str | None = None
		self._definition: str | None = None
		self._mdai_preamble_extra: tuple[tuple[str, ...], ...] = ()
		self._mdai_file_title_span: MdaiSourceSpan | None = None
		self._mdai_preamble_extra_spans: tuple[MdaiSourceSpan, ...] = ()
		self._source_text: str | None = None
		self._source_lines: tuple[str, ...] | None = None
		self._directive: str | None = None
		self._blocks: list[object] = []
		self._revision = 0
		self._chunk_cache: tuple[int, list[list[str]], list[int]] | None = None

	@classmethod
	def from_path(cls, path: Path | str) -> MdaiFile:
		resolved = Path(path)
		raw = resolved.read_bytes()
		return cls._parse(
			raw.decode("utf-8"),
			path=resolved,
			digest=hashlib.sha256(raw).hexdigest(),
		)

	@classmethod
	def from_text(cls, text: str) -> MdaiFile:
		if not isinstance(text, str):
			raise ValueError("from_text takes a string")
		return cls._parse(text)

	@classmethod
	def from_stem(cls, stem: str) -> MdaiFile:
		filename = f"{stem}{MDAI_SUFFIX}"
		matches = [
			line for line in py_lib_py_module.git_listed_paths(filename)
			if line == filename or line.endswith(f"/{filename}")
		]
		if not matches:
			raise MdaiResolutionAbsentError(f"no .mdai found for stem {stem!r}")
		if len(matches) > 1:
			raise MdaiResolutionCollisionError(
				f"multiple .mdai paths for stem {stem!r} (stem collision?): {matches}"
			)
		return cls.from_path(py_bootstrap.GROVE_FOLDER_ROOT / matches[0])

	@classmethod
	def create(
		cls,
		*,
		mdai_file_title: str,
		definition: str | None = None,
		no_lint: bool = False,
		path: Path | str | None = None,
	) -> MdaiFile:
		document = cls()
		document._mdai_file_title = _validate_mdai_file_title(mdai_file_title)
		if definition is not None:
			document._definition = _validate_definition(definition)
		document._directive = NO_LINT_DIRECTIVE if no_lint else None
		if path is not None:
			document._path = Path(path)
		return document

	@classmethod
	def _parse(
		cls,
		text: str,
		*,
		path: Path | None = None,
		digest: str | None = None,
	) -> MdaiFile:
		document = cls()
		document._path = path
		document._source_digest = digest
		# Kept verbatim so canonical-form compares the loaded bytes, while
		# `_source_lines` is the line split findings cite. A mutation
		# bumps `_revision` and both stop being the document's text.
		document._source_text = text
		if text.startswith(_BOM):
			text = text[len(_BOM):]
		lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
		document._source_lines = tuple(lines)
		mdai_preamble_end, boundary = _scan_mdai_preamble_end(lines)
		document._ingest_mdai_preamble(lines[:mdai_preamble_end])
		mdai_body_start = mdai_preamble_end + 1 if boundary else mdai_preamble_end
		blocks = _build_region(
			lines[mdai_body_start:], line_offset=mdai_body_start, strict=False
		)
		document._directive = _fold_no_lint(blocks)
		document._blocks = blocks
		document._adopt_blocks()
		return document

	def _ingest_mdai_preamble(self, region: Sequence[str]) -> None:
		self._mdai_file_title_span = None
		rest = list(region)
		origin = 1
		if rest:
			mdai_heading_token = _scan_mdai_heading_token(rest[0])
			if mdai_heading_token is not None and mdai_heading_token[0] == _ROOT_LEVEL:
				self._mdai_file_title = mdai_heading_token[1]
				self._mdai_file_title_span = MdaiSourceSpan(start_line=1, end_line=1)
				rest = rest[1:]
				origin = 2
		spanned = _split_blank_groups(rest, origin=origin)
		if spanned:
			candidate, _span = spanned[0]
			if (
				len(candidate) == 1
				and _scan_mdai_heading_token(candidate[0]) is None
				and not _is_separator_line(candidate[0])
			):
				self._definition = candidate[0]
				spanned = spanned[1:]
		self._mdai_preamble_extra = tuple(tuple(group) for group, _span in spanned)
		self._mdai_preamble_extra_spans = tuple(span for _group, span in spanned)

	@property
	def path(self) -> Path | None:
		return self._path

	@property
	def mdai_file_title(self) -> str | None:
		return self._mdai_file_title

	@mdai_file_title.setter
	def mdai_file_title(self, value: str) -> None:
		self._mdai_file_title = _validate_mdai_file_title(value)
		self._bump_revision()

	@property
	def definition(self) -> str | None:
		return self._definition

	@definition.setter
	def definition(self, value: str | None) -> None:
		self._definition = None if value is None else _validate_definition(value)
		self._bump_revision()

	@property
	def no_lint(self) -> bool:
		return self._directive == NO_LINT_DIRECTIVE

	@no_lint.setter
	def no_lint(self, value: bool) -> None:
		self._set_directive(NO_LINT_DIRECTIVE, present=bool(value))

	@property
	def no_lint_concept_reference(self) -> bool:
		return self._directive == NO_LINT_CONCEPT_REFERENCE_DIRECTIVE

	@no_lint_concept_reference.setter
	def no_lint_concept_reference(self, value: bool) -> None:
		self._set_directive(NO_LINT_CONCEPT_REFERENCE_DIRECTIVE, present=bool(value))

	def _set_directive(self, form: str, *, present: bool) -> None:
		# One slot, one directive: adding a form replaces the other, and
		# removing a form the file does not carry leaves the slot alone.
		if present:
			self._directive = form
		elif self._directive == form:
			self._directive = None
		self._bump_revision()

	@property
	def blocks(self) -> tuple[object, ...]:
		return tuple(self._blocks)

	@property
	def mdai_body_sections(self) -> tuple[MdaiHeadingNode, ...]:
		return tuple(
			block for block in self._blocks if isinstance(block, MdaiHeadingNode)
		)

	def set_mdai_body(self, mdai_body: str | list[str]) -> MdaiFile:
		lines = _as_input_lines(mdai_body)
		_validate_structured_body(lines, owner_level=_ROOT_LEVEL)
		blocks = _build_region(lines, line_offset=None, strict=True)
		directive = _fold_no_lint(blocks)
		if any(isinstance(block, MdaiTextBlock) for block in blocks):
			raise ValueError(
				"body content sits under an H2; text ahead of the first H2 "
				"has no `@Mdai Heading` to own it"
			)
		for block in blocks:
			if block._level != _MDAI_HEADING_NODE_MIN_LEVEL:
				raise ValueError(
					"body content sits under an H2; "
					f"H{block._level} {block._mdai_heading!r} has no H2 above it"
				)
		for block in self._blocks:
			if isinstance(block, MdaiHeadingNode):
				block._parent = None
				_detach_subtree(block)
			else:
				block._detached = True
				block._document = None
		self._blocks = blocks
		self._adopt_blocks()
		if directive is not None:
			self._directive = directive
		self._bump_revision()
		return self

	def render(self) -> str:
		self._chunk_starts()
		lines = _flatten_chunks(self._chunk_cache[1])
		while lines and _is_blank(lines[-1]):
			lines.pop()
		return "\n".join(lines) + "\n"

	def write(
		self,
		*,
		path: Path | str | None = None,
		commit: str | None = None,
		force: bool = False,
	) -> str | None:
		target = Path(path) if path is not None else self._path
		if target is None:
			raise ValueError(
				"write needs an explicit path or a document loaded/created "
				"with one"
			)

		# The message and the `@Version Control Repository` are validated before the write: a bad commit door never
		# touches the destination.
		if commit is not None:
			_validate_commit_message_shape(commit)
			_validate_repository_membership(target)

		if not force:
			self._check_write_conflict(target)

		# Render and encode fully before touching the destination; a
		# render/encoding failure never reaches the temp-write step below.
		encoded = self.render().encode("utf-8")
		_atomic_replace_file(target, data=encoded)

		# Path and fingerprint move only after the replacement above
		# succeeded.
		self._path = target
		self._source_digest = _sha256_hex(encoded)

		if commit is None:
			return None

		# Lazy so a bare `import mdai_file_py_module` -- and, through it,
		# `MDAI_SUFFIX` -- does not drag in the git subprocess surface of
		# `@Grove Version Control`.
		import grove_version_control_py_module

		try:
			sha = grove_version_control_py_module.commit_writeset([target], message=commit)
		except Exception:
			self._synchronize_from_disk(target)
			raise
		self._synchronize_from_disk(target)
		return sha

	def _check_write_conflict(self, target: Path) -> None:
		# A path-loaded document writing back to its own loaded path
		# compares bytes against the loaded fingerprint; every other case
		# -- created, `from_text`, or a path-loaded document writing
		# somewhere else -- expects the destination absent.
		if self._source_digest is not None and _same_destination(
			loaded=self._path, target=target
		):
			if not target.exists():
				raise MdaiWriteConflictError(
					f"{target} no longer exists; the loaded revision "
					"cannot be verified"
				)
			if _sha256_hex(target.read_bytes()) != self._source_digest:
				raise MdaiWriteConflictError(
					f"{target} has changed on disk since it was loaded"
				)
			return
		if target.exists():
			raise MdaiWriteConflictError(
				f"{target} already exists; pass force=True to overwrite "
				"generated output"
			)

	def _synchronize_from_disk(self, target: Path) -> None:
		raw = target.read_bytes()
		fresh = MdaiFile._parse(
			raw.decode("utf-8"), path=target, digest=_sha256_hex(raw)
		)
		self._mdai_file_title = fresh._mdai_file_title
		self._definition = fresh._definition
		self._mdai_preamble_extra = fresh._mdai_preamble_extra
		self._mdai_file_title_span = fresh._mdai_file_title_span
		self._mdai_preamble_extra_spans = fresh._mdai_preamble_extra_spans
		self._source_text = fresh._source_text
		self._source_lines = fresh._source_lines
		self._directive = fresh._directive
		self._blocks = fresh._blocks
		self._path = fresh._path
		self._source_digest = fresh._source_digest
		self._adopt_blocks()
		self._bump_revision()

	def _owner_document(self) -> MdaiFile:
		return self

	def _owner_level(self) -> int:
		return _ROOT_LEVEL

	def _owner_children(self) -> list[MdaiHeadingNode]:
		return [
			block for block in self._blocks if isinstance(block, MdaiHeadingNode)
		]

	def _owner_place(
		self, node: MdaiHeadingNode, *, before: MdaiHeadingNode | None
	) -> None:
		if before is None:
			self._blocks.append(node)
			return
		for index, block in enumerate(self._blocks):
			if block is before:
				self._blocks.insert(index, node)
				return
		raise MdaiOwnershipError("the anchor `@Mdai Heading` left this document")

	def _owner_detach(self, node: MdaiHeadingNode) -> None:
		if not any(block is node for block in self._blocks):
			raise MdaiOwnershipError(
				f"{node._mdai_heading!r} is not a child of this document"
			)
		self._blocks = [block for block in self._blocks if block is not node]

	def _owner_guard(self) -> None:
		return None

	def _remove_block(self, block: object) -> None:
		if not any(item is block for item in self._blocks):
			raise MdaiOwnershipError("that block is not part of this document")
		self._blocks = [item for item in self._blocks if item is not block]

	def _adopt_blocks(self) -> None:
		for block in self._blocks:
			block._document = self
			if isinstance(block, MdaiHeadingNode):
				block._parent = self
				block._bind_document(self)

	def _bump_revision(self) -> None:
		self._revision += 1
		self._chunk_cache = None

	def _render_chunks(self) -> list[list[str]]:
		chunks: list[list[str]] = []
		if self._mdai_file_title is not None:
			chunks.append([_mdai_heading_line(level=_ROOT_LEVEL, mdai_heading=self._mdai_file_title)])
		if self._definition is not None:
			chunks.append([self._definition])
		for group in self._mdai_preamble_extra:
			chunks.append(list(group))
		chunks.append([_MDAI_SEPARATOR])
		boundary_index = len(chunks) - 1
		if self._directive is not None:
			chunks.append([self._directive])
		for block in self._blocks:
			if block._needs_separator() and len(chunks) - 1 > boundary_index:
				chunks.append([_MDAI_SEPARATOR])
			if isinstance(block, MdaiHeadingNode):
				_extend_mdai_heading_chunks(
					block, chunks=chunks, revision=self._revision
				)
			else:
				block._chunk_index = len(chunks)
				block._index_revision = self._revision
				chunks.append(list(block._lines))
		return chunks

	def _chunk_starts(self) -> list[int]:
		if self._chunk_cache is None or self._chunk_cache[0] != self._revision:
			chunks = self._render_chunks()
			starts: list[int] = []
			position = 1
			for chunk in chunks:
				starts.append(position)
				position += len(chunk) + 1
			self._chunk_cache = (self._revision, chunks, starts)
		return self._chunk_cache[2]

	def _line_of(self, handle: object) -> int | None:
		starts = self._chunk_starts()
		if handle._index_revision != self._revision:
			return None
		return starts[handle._chunk_index]

	def lint(
		self, *, context: MdaiResolutionContext
	) -> tuple[MdaiFinding, ...]:
		# `no_lint` short-circuits before the resolution context is
		# read, per `@Mdai File Py Module Wrapper - MdaiFile - lint`.
		# `no_lint_concept_reference` drops each `@Concept Reference` finding: the
		# shape of the file is still judged.
		if self.no_lint:
			return ()
		findings: list[MdaiFinding] = []
		findings.extend(_scan_mdai_preamble_findings(self))
		findings.extend(_scan_mdai_heading_findings(self))
		findings.extend(_scan_address_delimiters(self))
		findings.extend(_scan_missing_h2_separators(self))
		findings.extend(_scan_untitled_body(self))
		findings.extend(_scan_stray_separators(self))
		findings.extend(_scan_mdai_body_h1(self))
		findings.extend(_scan_unclosed_fences(self))
		findings.extend(_scan_mdai_table_format(self))
		if not self.no_lint_concept_reference:
			findings.extend(_scan_concept_reference_findings(self, context=context))
			findings.extend(_scan_own_mdai_heading_mentions(self))
		findings.extend(_scan_canonical_form(self))
		findings.extend(_scan_mdai_fence_findings(self))
		return tuple(findings)

	@overload
	@classmethod
	def read_concept_reference(
		cls, concept_reference: str, *, required: Literal[True] = True
	) -> str:
		...

	@overload
	@classmethod
	def read_concept_reference(
		cls, concept_reference: str, *, required: Literal[False]
	) -> str | None:
		...

	@classmethod
	def read_concept_reference(
		cls, concept_reference: str, *, required: bool = True
	) -> str | None:
		# Splits once through the splitter in `@Concept Reference Py Module`, resolves
		# the stem once through `from_stem`, loads
		# through `from_path`, then walks actual child edges, `mdai`
		# fences included -- never the broad `Concept.parse` facet/file
		# resolver. `required` controls the absence of an `@Mdai Heading` only;
		# stem absence/collision and an ambiguous `@Mdai Heading` always raise,
		# because both `from_stem` and the walk already raise loudly.
		token = _normalize_concept_reference_token(concept_reference)
		stem, segments = split_mdai_heading_path(token)
		document = cls.from_stem(stem)
		if not segments:
			# A bare stem is the whole canonical rendered document.
			return document.render()
		node = _walk_concept_reference_path(
			document, segments=segments, required=required
		)
		if node is None:
			return None
		# The `@Mdai Heading - Body - Text` of the deepest `@Mdai Heading` addressed -- the full
		# subtree is a `get_mdai_heading(...).mdai_heading_body` job, not this one's.
		return node.mdai_heading_body_text


# =============================================================================
# `@Mdai Table` live views. `MdaiTable` / `MdaiRow` / `MdaiColumnValue` write
# through to the same `MdaiHeadingNode` nodes above -- no independent tree for an `@Mdai Table`,
# no second parser.
# =============================================================================

_MDAI_TABLE_SUFFIX = "Table"
# Rows sit one level below an `@Mdai Table` and columns one below those, so an
# H4 is the deepest that keeps its columns within H6.
_MDAI_TABLE_MAX_LEVEL = _MDAI_HEADING_NODE_MAX_LEVEL - 2


def _names_mdai_table(mdai_heading: str) -> bool:
	# The exact format suffix is the final space-separated word of the
	# `@Mdai Heading` (`<Name> Table`) or the whole of it (a bare `Table`). A
	# camel-case identifier that merely ends in the same letters (`MdaiTable`)
	# carries no suffix and is no `@Mdai Table` -- per `@Mdai Table Standard - Format`.
	if mdai_heading == _MDAI_TABLE_SUFFIX:
		return True
	return mdai_heading.endswith(" " + _MDAI_TABLE_SUFFIX)


def _within_mdai_table(node: MdaiHeadingNode, *, inclusive: bool) -> bool:
	# Each `@Mdai Heading` under an `@Mdai Table` is part of it, whatever its
	# title, per `@Mdai Table Standard - Format`.
	current: object = node if inclusive else node._parent
	while isinstance(current, MdaiHeadingNode):
		if _names_mdai_table(current._mdai_heading):
			return True
		current = current._parent
	return False


def _is_mdai_table(node: MdaiHeadingNode) -> bool:
	return (
		_names_mdai_table(node._mdai_heading)
		and node._level <= _MDAI_TABLE_MAX_LEVEL
		and not _within_mdai_table(node, inclusive=False)
	)


def _walk_mdai_table_candidates(
	nodes: Sequence[MdaiHeadingNode],
) -> list[MdaiHeadingNode]:
	# Each `@Mdai Heading` titled as an `@Mdai Table`, in document order. The
	# walk stops at one, since what sits under it is its own rows and columns.
	found: list[MdaiHeadingNode] = []
	for node in nodes:
		if _names_mdai_table(node._mdai_heading):
			found.append(node)
		else:
			found.extend(_walk_mdai_table_candidates(node._children))
	return found


def _mdai_table_level_children(
	node: MdaiHeadingNode, *, level: int
) -> list[MdaiHeadingNode]:
	return [child for child in node._children if child._level == level]


def _guard_mdai_table_lineage(node: MdaiHeadingNode, *, depth: int) -> None:
	# A view of an `@Mdai Table` stays valid while its node and each one above
	# it is attached, *and* the `@Mdai Table` `depth` levels up is still one --
	# a plain change of its `@Mdai Heading` (bypassing the `@Mdai Table` door)
	# invalidates every row and column view under it, per `@Mdai File Py Module Wrapper - MdaiTable`.
	node._guard_attached()
	mdai_table_node = node
	current = node
	steps = 0
	while current._level > _MDAI_HEADING_NODE_MIN_LEVEL:
		parent = current._parent
		if not isinstance(parent, MdaiHeadingNode):
			raise MdaiDetachedError(
				"the `@Mdai Table` above this handle is no longer attached"
			)
		parent._guard_attached()
		current = parent
		steps += 1
		if steps == depth:
			mdai_table_node = current
	if steps < depth or not _is_mdai_table(mdai_table_node):
		raise MdaiDetachedError(
			f"{mdai_table_node._mdai_heading!r} is no longer an `@Mdai Table`; "
			"this view of it is invalidated"
		)


def _match_child_at_level(
	node: MdaiHeadingNode, *, mdai_heading: str, level: int
) -> MdaiHeadingNode | None:
	if not isinstance(mdai_heading, str) or not mdai_heading.strip():
		raise ValueError("the address of an `@Mdai Table` must be a nonblank string")
	normalized = _normalize_address(mdai_heading)
	matches = [
		child
		for child in node._children
		if child._level == level and _normalize_address(child._mdai_heading) == normalized
	]
	if len(matches) > 1:
		raise MdaiAmbiguousAddressError(
			f"{len(matches)} entries under {node._mdai_heading!r} match {mdai_heading!r}"
		)
	return matches[0] if matches else None


def _canonical_column_order(mdai_table_node: MdaiHeadingNode) -> list[str]:
	# Union of all rows' column sequences, first appearance wins, walking
	# rows in document order -- the one derivation both the live
	# `column_order` property and write placement below share, because the
	# format has no place to declare the order directly.
	seen: set[str] = set()
	order: list[str] = []
	row_level = mdai_table_node._level + 1
	for row in _mdai_table_level_children(mdai_table_node, level=row_level):
		for col in _mdai_table_level_children(row, level=row_level + 1):
			norm = _normalize_address(col._mdai_heading)
			if norm not in seen:
				seen.add(norm)
				order.append(col._mdai_heading)
	return order


def _placement_anchor(
	mdai_table_node: MdaiHeadingNode, *, row_node: MdaiHeadingNode, name: str
) -> str | None:
	# A column already known elsewhere in the `@Mdai Table` lands in its
	# established relative position within *this* row; a globally new
	# column appends. Existing columns elsewhere in the row are never
	# reordered -- an unrelated `set` does not repair unrelated malformed
	# order.
	canonical = _canonical_column_order(mdai_table_node)
	index_map = {_normalize_address(entry): i for i, entry in enumerate(canonical)}
	normalized_name = _normalize_address(name)
	if normalized_name not in index_map:
		return None
	target_index = index_map[normalized_name]
	row_level = row_node._level + 1
	for column in _mdai_table_level_children(row_node, level=row_level):
		column_index = index_map.get(_normalize_address(column._mdai_heading))
		if column_index is not None and column_index > target_index:
			return column._mdai_heading
	return None


def _validate_cell_text(text: str) -> None:
	lines = _as_input_lines(text)
	if not _fences_balanced(lines):
		raise ValueError("a cell value of an `@Mdai Table` leaves an unterminated code fence")
	for token in _scan_mdai_elements(lines):
		if isinstance(token, (_ScannedMdaiHeading, _ScannedMdaiSeparator)):
			raise ValueError(
				"a cell value of an `@Mdai Table` is leaf text; it cannot contain an "
				"`@Mdai Heading` or a structural separator"
			)


def _normalize_cell_text(value: str | None) -> str:
	if value is None:
		return ""
	if not isinstance(value, str):
		raise ValueError("a column value must be a string, or None for boolean")
	if not value.strip():
		# The format cannot express an empty non-boolean cell, so a
		# whitespace-only value is indistinguishable from absence.
		return ""
	_validate_cell_text(value)
	return value


class MdaiColumnValue:
	def __init__(self, node: MdaiHeadingNode) -> None:
		self._node = node

	def _guard(self) -> None:
		_guard_mdai_table_lineage(self._node, depth=2)

	@property
	def name(self) -> str:
		self._guard()
		return self._node.mdai_heading

	@name.setter
	def name(self, value: str) -> None:
		self._guard()
		self._node.mdai_heading = value

	@property
	def value(self) -> str | None:
		self._guard()
		return self._node.mdai_heading_body_text or None

	@value.setter
	def value(self, value: str | None) -> None:
		self._guard()
		self._node.set_mdai_heading_body(_normalize_cell_text(value))

	@property
	def is_boolean(self) -> bool:
		self._guard()
		return not self._node._mdai_heading_body_text_lines

	def remove(self) -> None:
		self._guard()
		self._node.remove()


class MdaiRow:
	def __init__(self, node: MdaiHeadingNode) -> None:
		self._node = node

	def _guard(self) -> None:
		_guard_mdai_table_lineage(self._node, depth=1)

	def _mdai_table_node(self) -> MdaiHeadingNode:
		parent = self._node._parent
		if not isinstance(parent, MdaiHeadingNode):
			raise MdaiDetachedError("the `@Mdai Table` of this row is no longer attached")
		return parent

	@property
	def id(self) -> str:
		self._guard()
		return self._node.mdai_heading

	@id.setter
	def id(self, value: str) -> None:
		self._guard()
		self._node.mdai_heading = value

	@property
	def columns(self) -> tuple[MdaiColumnValue, ...]:
		self._guard()
		level = self._node._level + 1
		return tuple(
			MdaiColumnValue(child)
			for child in _mdai_table_level_children(self._node, level=level)
		)

	@property
	def column_names(self) -> tuple[str, ...]:
		return tuple(column.name for column in self.columns)

	def column(self, name: str) -> MdaiColumnValue | None:
		self._guard()
		level = self._node._level + 1
		node = _match_child_at_level(self._node, mdai_heading=name, level=level)
		return MdaiColumnValue(node) if node is not None else None

	def set(self, name: str, *, value: str | None) -> MdaiRow:
		self._guard()
		level = self._node._level + 1
		mdai_heading_body = _normalize_cell_text(value)
		existing = _match_child_at_level(self._node, mdai_heading=name, level=level)
		if existing is not None:
			existing.set_mdai_heading_body(mdai_heading_body)
			return self
		anchor_mdai_heading = _placement_anchor(
			self._mdai_table_node(), row_node=self._node, name=name
		)
		if anchor_mdai_heading is None:
			self._node.append_mdai_heading(name, mdai_heading_body=mdai_heading_body)
		else:
			self._node.insert_mdai_heading(name, mdai_heading_body=mdai_heading_body, before=anchor_mdai_heading)
		return self

	def remove_column(self, name: str) -> None:
		self._guard()
		level = self._node._level + 1
		node = _match_child_at_level(self._node, mdai_heading=name, level=level)
		if node is None:
			raise MdaiNotFoundError(
				f"no column {name!r} in row {self._node._mdai_heading!r}"
			)
		node.remove()

	def remove(self) -> None:
		self._guard()
		self._node.remove()


class MdaiTable:
	def __init__(self, node: MdaiHeadingNode) -> None:
		self._node = node

	def _guard(self) -> None:
		_guard_mdai_table_lineage(self._node, depth=0)

	@property
	def mdai_heading(self) -> str:
		self._guard()
		return self._node.mdai_heading

	@mdai_heading.setter
	def mdai_heading(self, value: str) -> None:
		self._guard()
		if not isinstance(value, str) or not _names_mdai_table(value.strip()):
			raise ValueError(
				f"the `@Mdai Heading` of an `@Mdai Table` must end with the format suffix "
				f"{_MDAI_TABLE_SUFFIX!r} as its final word"
			)
		self._node.mdai_heading = value

	@property
	def rows(self) -> tuple[MdaiRow, ...]:
		self._guard()
		level = self._node._level + 1
		return tuple(
			MdaiRow(child) for child in _mdai_table_level_children(self._node, level=level)
		)

	@property
	def row_ids(self) -> tuple[str, ...]:
		return tuple(row.id for row in self.rows)

	@property
	def column_order(self) -> tuple[str, ...]:
		self._guard()
		return tuple(_canonical_column_order(self._node))

	def row(self, row_id: str) -> MdaiRow | None:
		self._guard()
		level = self._node._level + 1
		node = _match_child_at_level(self._node, mdai_heading=row_id, level=level)
		return MdaiRow(node) if node is not None else None

	def upsert_row(self, row_id: str, *, before: str | None = None) -> MdaiRow:
		self._guard()
		level = self._node._level + 1
		existing = _match_child_at_level(self._node, mdai_heading=row_id, level=level)
		if existing is not None:
			if before is not None:
				anchor = _resolve_sibling(self._node, before=before)
				if anchor is existing:
					raise ValueError("before names the upsert target itself")
				self._node._owner_detach(existing)
				self._node._owner_place(existing, before=anchor)
				self._node._document._bump_revision()
			return MdaiRow(existing)
		created = (
			self._node.append_mdai_heading(row_id, mdai_heading_body="")
			if before is None
			else self._node.insert_mdai_heading(row_id, mdai_heading_body="", before=before)
		)
		return MdaiRow(created)

	def remove_row(self, row_id: str) -> None:
		self._guard()
		level = self._node._level + 1
		node = _match_child_at_level(self._node, mdai_heading=row_id, level=level)
		if node is None:
			raise MdaiNotFoundError(
				f"no row {row_id!r} in `@Mdai Table` {self._node._mdai_heading!r}"
			)
		node.remove()

	def remove(self) -> None:
		self._guard()
		self._node.remove()


@dataclass(frozen=True)
class MdaiFinding:
	code: str
	severity: Literal["error", "warning"]
	message: str
	span: MdaiSourceSpan


def _parsed_revision(document: MdaiFile) -> bool:
	# Mutation bumps `_revision`. Only the untouched parse still
	# corresponds, line for line, to the text that was loaded.
	return document._revision == 0 and document._source_lines is not None


def _current_span(node: MdaiHeadingNode) -> MdaiSourceSpan:
	# The author's line on a fresh parse. `node.line` is the rendered
	# `@Mdai Heading`, and that number drifts once blank runs collapse or a
	# missing separator is inserted. After a mutation the loaded lines
	# are stale, so the rendered line is the one the finding belongs to.
	document = node._document
	if (
		document is not None
		and _parsed_revision(document)
		and node._source_span is not None
	):
		line = node._source_span.start_line
		return MdaiSourceSpan(start_line=line, end_line=line)
	line = node.line
	position = line if line is not None else 0
	return MdaiSourceSpan(start_line=position, end_line=position)


def _scan_mdai_table_format(document: MdaiFile) -> list[MdaiFinding]:
	findings: list[MdaiFinding] = []
	for node in _walk_mdai_table_candidates(document._owner_children()):
		if node._level > _MDAI_TABLE_MAX_LEVEL:
			findings.append(MdaiFinding(
				code="table-too-deep",
				severity="error",
				message=(
					f"H{node._level} {node._mdai_heading!r} is titled as an `@Mdai Table`, "
					f"and one stands at H{_MDAI_TABLE_MAX_LEVEL} at most, so that its columns fit"
				),
				span=_current_span(node),
			))
			continue
		findings.extend(_scan_one_mdai_table(node))
	return findings


def _scan_one_mdai_table(mdai_table_node: MdaiHeadingNode) -> list[MdaiFinding]:
	findings: list[MdaiFinding] = []
	row_level = mdai_table_node._level + 1
	mdai_table_span = _current_span(mdai_table_node)

	if mdai_table_node._mdai_heading_body_text_lines:
		findings.append(MdaiFinding(
			code="table-stray-text",
			severity="error",
			message=(
				f"stray text directly under `@Mdai Table` {mdai_table_node._mdai_heading!r}"
			),
			span=mdai_table_span,
		))

	seen_rows: set[str] = set()
	rows: list[MdaiHeadingNode] = []
	for child in mdai_table_node._children:
		if child._level != row_level:
			findings.append(MdaiFinding(
				code="table-wrong-level-child",
				severity="error",
				message=(
					f"H{child._level} {child._mdai_heading!r} is not a row "
					f"directly under `@Mdai Table` {mdai_table_node._mdai_heading!r}"
				),
				span=_current_span(child),
			))
			continue
		rows.append(child)
		if not child._mdai_heading.strip():
			findings.append(MdaiFinding(
				code="table-blank-row",
				severity="error",
				message=f"blank row id in `@Mdai Table` {mdai_table_node._mdai_heading!r}",
				span=_current_span(child),
			))
			continue
		norm = _normalize_address(child._mdai_heading)
		if norm in seen_rows:
			findings.append(MdaiFinding(
				code="table-duplicate-row",
				severity="error",
				message=(
					f"duplicate row id {child._mdai_heading!r} in `@Mdai Table` "
					f"{mdai_table_node._mdai_heading!r}"
				),
				span=_current_span(child),
			))
		else:
			seen_rows.add(norm)

	for row in rows:
		findings.extend(_scan_one_row(row))
	findings.extend(_scan_column_order(
		mdai_table_node, rows=rows
	))
	return findings


def _scan_one_row(row_node: MdaiHeadingNode) -> list[MdaiFinding]:
	findings: list[MdaiFinding] = []
	column_level = row_node._level + 1

	if row_node._mdai_heading_body_text_lines:
		findings.append(MdaiFinding(
			code="table-stray-text",
			severity="error",
			message=f"stray text directly under row {row_node._mdai_heading!r}",
			span=_current_span(row_node),
		))

	seen_columns: set[str] = set()
	for child in row_node._children:
		if child._level != column_level:
			findings.append(MdaiFinding(
				code="table-wrong-level-child",
				severity="error",
				message=(
					f"H{child._level} {child._mdai_heading!r} is not a column "
					f"directly under row {row_node._mdai_heading!r}"
				),
				span=_current_span(child),
			))
			continue
		if not child._mdai_heading.strip():
			findings.append(MdaiFinding(
				code="table-blank-column",
				severity="error",
				message=f"blank column name in row {row_node._mdai_heading!r}",
				span=_current_span(child),
			))
		else:
			norm = _normalize_address(child._mdai_heading)
			if norm in seen_columns:
				findings.append(MdaiFinding(
					code="table-duplicate-column",
					severity="error",
					message=(
						f"duplicate column {child._mdai_heading!r} in row "
						f"{row_node._mdai_heading!r}"
					),
					span=_current_span(child),
				))
			else:
				seen_columns.add(norm)
		if child._children:
			findings.append(MdaiFinding(
				code="table-nested-cell-content",
				severity="error",
				message=(
					f"column {child._mdai_heading!r} in row {row_node._mdai_heading!r} "
					"carries content nested below its cell"
				),
				span=_current_span(child),
			))
	return findings


def _scan_column_order(
	mdai_table_node: MdaiHeadingNode,
	*,
	rows: Sequence[MdaiHeadingNode],
) -> list[MdaiFinding]:
	findings: list[MdaiFinding] = []
	row_col_orders: list[list[str]] = []
	row_col_norms: list[list[str]] = []
	for row in rows:
		level = row._level + 1
		names = [c._mdai_heading for c in _mdai_table_level_children(row, level=level)]
		row_col_orders.append(names)
		row_col_norms.append([_normalize_address(n) for n in names])

	pair_row_index: dict[tuple[str, str], int] = {}
	for row_idx, col_order in enumerate(row_col_norms):
		original_order = row_col_orders[row_idx]
		for i, col_a in enumerate(col_order):
			for j in range(i + 1, len(col_order)):
				col_b = col_order[j]
				pair = (col_a, col_b)
				reverse_pair = (col_b, col_a)
				if reverse_pair in pair_row_index:
					first_row = rows[pair_row_index[reverse_pair]]
					current_row = rows[row_idx]
					findings.append(MdaiFinding(
						code="table-inconsistent-order",
						severity="error",
						message=(
							f"inconsistent column order in `@Mdai Table` "
							f"{mdai_table_node._mdai_heading!r}: "
							f"{original_order[i]!r} before "
							f"{original_order[j]!r} in row "
							f"{current_row._mdai_heading!r}, but "
							f"{original_order[j]!r} before "
							f"{original_order[i]!r} in row "
							f"{first_row._mdai_heading!r}"
						),
						span=_current_span(current_row),
					))
				elif pair not in pair_row_index:
					pair_row_index[pair] = row_idx
	return findings


# =============================================================================
# `@Mdai File Py Module Wrapper - MdaiFile - lint`. `doc.lint()` derives findings from the retained parse evidence
# (`_mdai_preamble_extra`, an empty or duplicate `@Mdai Heading`, the address delimiter,
# a missing H2 separator, text ahead of the first H2, bytes that are not canonical form,
# `mdai_file_title is None`) and adds current `@Mdai Table` judgment and `@Concept Reference` judgment — stem, shape, and `@Concept Reference Standard - Format - Heading Path` — against an injected
# `MdaiResolutionContext`. Line numbers name the loaded
# source on that parse and the rendered revision after a mutation.
# `read_concept_reference` is the scalar door that reads a `@Concept Reference`, on the class.
# =============================================================================


@dataclass(frozen=True)
class MdaiResolutionContext:
	# What one lint pass resolves each `@Concept Reference` against: every
	# stem git lists, read once, so judging each `@Concept Reference` in each
	# file never lists the `@Version Control Repository` again. `@Mdai Linter` builds one and injects it into every
	# `doc.lint(context=...)` call in a pass. `stem_paths` is that same
	# listing, so judgment of a
	# `@Concept Reference Standard - Format - Heading Path`
	# loads targets through `from_path` instead of `from_stem`
	# (each `from_stem` would spawn `git ls-files`). Parsed targets cache
	# on the instance; the walk never lints or follows a `@Concept Reference`
	# in the target.
	stems: frozenset[str]
	stem_paths: Mapping[str, tuple[Path, ...]] = field(default_factory=dict)
	_parsed_targets: dict[str, MdaiFile] = field(
		default_factory=dict, compare=False, repr=False
	)

	@classmethod
	def from_system_probe_records(
		cls, system_probe_records: Sequence[dict]
	) -> MdaiResolutionContext:
		# A `@Concept Reference` names the stem of any file git lists, not
		# only an `.mdai` one. `@System Probe Py Module` is a `.py` `@Facet`
		# with no `.mdai` beside it, and `@Module Probe Cache Output` sits at
		# the `@Grove` `@Folder - Root`, outside the `@Cultivar - Ecosystem` that
		# `@System Probe` walks. So the stems widen to every listed file,
		# which is what `from_stem` and `Concept.parse` can resolve, and each
		# `@System Probe - Record` is folded in too, so one the caller
		# passes is never silently ignored.
		listed = py_lib_py_module.git_listed_set()
		stems = {
			Path(system_probe_record["path"]).stem
			for system_probe_record in system_probe_records
		}
		stems.update(path.stem for path in listed)
		paths_by_stem: dict[str, list[Path]] = {}
		for path in listed:
			paths_by_stem.setdefault(path.stem, []).append(path)
		root = py_bootstrap.GROVE_FOLDER_ROOT
		for system_probe_record in system_probe_records:
			path = (root / system_probe_record["path"]).resolve()
			bucket = paths_by_stem.setdefault(path.stem, [])
			if path not in bucket:
				bucket.append(path)
		return cls(
			stems=frozenset(stems),
			stem_paths={
				stem: tuple(paths) for stem, paths in paths_by_stem.items()
			},
		)

	def _mdai_heading_target(self, stem: str) -> tuple[str, MdaiFile | None]:
		# ("ok", document), ("non_mdai", None), ("collision", None), or
		# ("skip", None) when this context has no paths for the stem
		# (injected test stems).
		paths = self.stem_paths.get(stem)
		if not paths:
			return "skip", None
		mdai_paths = tuple(
			path for path in paths if path.suffix == MDAI_SUFFIX
		)
		if not mdai_paths:
			return "non_mdai", None
		if len(mdai_paths) > 1:
			return "collision", None
		cached = self._parsed_targets.get(stem)
		if cached is None:
			cached = MdaiFile.from_path(mdai_paths[0])
			self._parsed_targets[stem] = cached
		return "ok", cached


def _normalize_concept_reference_token(value: str) -> str:
	token = value.strip()
	if token.startswith("`") and token.endswith("`") and len(token) >= 2:
		token = token[1:-1].strip()
	if token.startswith("@"):
		token = token[1:].strip()
	return token


def _chunk_positions(document: MdaiFile) -> tuple[list[list[str]], list[int]]:
	starts = document._chunk_starts()
	return document._chunk_cache[1], starts


def _degenerate_mdai_preamble_span(document: MdaiFile) -> MdaiSourceSpan:
	# What the `@Mdai Preamble` holds (its `@Mdai File Title`, its `@Mdai Definition`, and any
	# retained extra content) has no source span of its own the way the node of an `@Mdai Heading` does,
	# so each of its findings anchors to the H1's current position,
	# falling back to line 1 when even the H1 itself is missing.
	if document._mdai_file_title is None:
		return MdaiSourceSpan(start_line=1, end_line=1)
	_chunks, starts = _chunk_positions(document)
	position = starts[0] if starts else 1
	return MdaiSourceSpan(start_line=position, end_line=position)


def _scan_mdai_preamble_findings(document: MdaiFile) -> list[MdaiFinding]:
	findings: list[MdaiFinding] = []

	if document._mdai_file_title is None:
		findings.append(MdaiFinding(
			code="file-title-missing",
			severity="error",
			message="the document has no `@Mdai File Title`",
			span=MdaiSourceSpan(start_line=1, end_line=1),
		))
	elif document._path is not None and document._path.stem != document._mdai_file_title:
		findings.append(MdaiFinding(
			code="file-title-stem-mismatch",
			severity="error",
			message=(
				f"the H1 {document._mdai_file_title!r} does not match the file stem "
				f"{document._path.stem!r}"
			),
			span=_mdai_file_title_finding_span(document),
		))

	if document._mdai_preamble_extra:
		use_source = (
			_parsed_revision(document)
			and len(document._mdai_preamble_extra_spans) == len(document._mdai_preamble_extra)
		)
		if use_source:
			spans = list(document._mdai_preamble_extra_spans)
		else:
			spans = _rendered_mdai_preamble_extra_spans(document)
		for group, span in zip(document._mdai_preamble_extra, spans):
			findings.append(MdaiFinding(
				code="preamble-extra-content",
				severity="error",
				message=(
					"unrecognized content between the `@Mdai File Title` and "
					"the boundary of the `@Mdai Preamble`: " + " / ".join(group)
				),
				span=span,
			))
	return findings


def _mdai_file_title_finding_span(document: MdaiFile) -> MdaiSourceSpan:
	if _parsed_revision(document) and document._mdai_file_title_span is not None:
		return document._mdai_file_title_span
	return _degenerate_mdai_preamble_span(document)


def _rendered_mdai_preamble_extra_spans(
	document: MdaiFile,
) -> list[MdaiSourceSpan]:
	# After a mutation the stored source spans name the old file. The
	# rendered chunks are the text the extra content occupies now.
	chunks, starts = _chunk_positions(document)
	base = (1 if document._mdai_file_title is not None else 0) + (
		1 if document._definition is not None else 0
	)
	spans: list[MdaiSourceSpan] = []
	for offset, _group in enumerate(document._mdai_preamble_extra):
		index = base + offset
		if index < len(starts):
			start = starts[index]
			end = start + max(len(chunks[index]) - 1, 0)
		else:
			start = end = 1
		spans.append(MdaiSourceSpan(start_line=start, end_line=end))
	return spans


def _scan_address_delimiters(document: MdaiFile) -> list[MdaiFinding]:
	# ` - ` is how a `@Concept Reference Standard - Format - Heading Path`
	# walks parent-child edges. An `@Mdai Heading` that contains it cannot be named by that path. Parse keeps the `@Mdai Heading`;
	# the write door already refuses to create one.
	findings: list[MdaiFinding] = []
	if document._mdai_file_title and _ADDRESS_DELIMITER in document._mdai_file_title:
		findings.append(MdaiFinding(
			code="heading-address-delimiter",
			severity="error",
			message=(
				f"`@Mdai Heading` {document._mdai_file_title!r} contains the address "
				f"delimiter {_ADDRESS_DELIMITER!r}"
			),
			span=_mdai_file_title_finding_span(document),
		))

	def walk(nodes: Sequence[MdaiHeadingNode]) -> None:
		for node in nodes:
			if _ADDRESS_DELIMITER in node._mdai_heading:
				findings.append(MdaiFinding(
					code="heading-address-delimiter",
					severity="error",
					message=(
						f"`@Mdai Heading` {node._mdai_heading!r} contains the address "
						f"delimiter {_ADDRESS_DELIMITER!r}"
					),
					span=_current_span(node),
				))
			walk(node._children)

	walk(document._owner_children())
	return findings


def _scan_missing_h2_separators(document: MdaiFile) -> list[MdaiFinding]:
	# `@Mdai Separator` is about the file text:
	# every H2 line is preceded by `---`. Render inserts the missing ones,
	# so a rendered walk would never see them. After a mutation, render is
	# the document and the loaded lines are no longer that text.
	if not _parsed_revision(document) or document._source_lines is None:
		return []
	lines = document._source_lines
	findings: list[MdaiFinding] = []
	for token in _scan_mdai_elements(lines):
		if not isinstance(token, _ScannedMdaiHeading):
			continue
		if token.level != _MDAI_HEADING_NODE_MIN_LEVEL:
			continue
		previous = token.line_index - 1
		while previous >= 0 and _is_blank(lines[previous]):
			previous -= 1
		if previous >= 0 and _is_separator_line(lines[previous]):
			continue
		line = token.line_index + 1
		findings.append(MdaiFinding(
			code="heading-missing-separator",
			severity="error",
			message=(
				f"H2 {token.mdai_heading!r} is not preceded by a `---` separator"
			),
			span=MdaiSourceSpan(start_line=line, end_line=line),
		))
	return findings


def _scan_untitled_body(document: MdaiFile) -> list[MdaiFinding]:
	# An `@Mdai Body` holds content only in an `@Mdai Body Section`. Text ahead of the
	# first H2 belongs to no `@Mdai Heading`, and a deeper one there opens one that
	# no H2 owns. Parse keeps both so they can be repaired; the root
	# `set_mdai_body` door already refuses to create either.
	findings: list[MdaiFinding] = []
	for block in document._blocks:
		if isinstance(block, MdaiHeadingNode):
			if block._level != _MDAI_HEADING_NODE_MIN_LEVEL:
				findings.append(MdaiFinding(
					code="body-untitled-text",
					severity="error",
					message=(
						f"H{block._level} {block._mdai_heading!r} sits under no H2"
					),
					span=_current_span(block),
				))
			continue
		if not isinstance(block, MdaiTextBlock):
			continue
		if _parsed_revision(document) and block._source_span is not None:
			span = block._source_span
		else:
			line = block.line
			start = line if line is not None else 0
			span = MdaiSourceSpan(
				start_line=start,
				end_line=start + max(len(block._lines) - 1, 0),
			)
		findings.append(MdaiFinding(
			code="body-untitled-text",
			severity="error",
			message="body text ahead of the first H2 sits under no `@Mdai Heading`",
			span=span,
		))
	return findings


def _scan_stray_separators(
	document: MdaiFile, *, fragment: bool = False
) -> list[MdaiFinding]:
	# A `---` that does not introduce an H2 scans as text of the `@Mdai Body`, so the
	# canonical-form comparison passes it. The boundary of the `@Mdai Preamble` is the one
	# other `---` the format allows; any further one is stray. A fragment of an
	# `@Mdai Body` has no `@Mdai Preamble`, so its every line is `@Mdai Body`.
	if not _parsed_revision(document) or document._source_lines is None:
		return []
	lines = document._source_lines
	if fragment:
		mdai_body_start = 0
	else:
		mdai_preamble_end, boundary = _scan_mdai_preamble_end(lines)
		mdai_body_start = mdai_preamble_end + 1 if boundary else mdai_preamble_end
	mdai_body_lines = lines[mdai_body_start:]
	structural = {
		mdai_body_start + token.line_index
		for token in _scan_mdai_elements(mdai_body_lines)
		if isinstance(token, _ScannedMdaiSeparator)
	}
	findings: list[MdaiFinding] = []
	open_run = 0
	for index in range(mdai_body_start, len(lines)):
		line = lines[index]
		after = _step_fence(line, open_run=open_run)
		if open_run or after:
			open_run = after
			continue
		if not _is_separator_line(line) or index in structural:
			continue
		findings.append(MdaiFinding(
			code="separator-stray",
			severity="error",
			message="a `---` separator is not followed by an H2",
			span=MdaiSourceSpan(start_line=index + 1, end_line=index + 1),
		))
	return findings


def _current_lines(document: MdaiFile) -> Sequence[str]:
	# The loaded lines on a fresh parse, so a finding names the line the
	# author sees; the rendered lines once a mutation has made them stale.
	if _parsed_revision(document) and document._source_lines is not None:
		return document._source_lines
	return document.render().splitlines()


def _scan_unclosed_fences(document: MdaiFile) -> list[MdaiFinding]:
	# `@Code Fence Standard - Delimiters`. A fence that never closes runs to
	# the end, so parse keeps it as text there; the builders already refuse
	# to create one. Only the last fence opened can be left open.
	lines = _current_lines(document)
	open_run = 0
	opened_at = 0
	for index, line in enumerate(lines):
		after = _step_fence(line, open_run=open_run)
		if not open_run and after:
			opened_at = index
		open_run = after
	if not open_run:
		return []
	line = opened_at + 1
	return [MdaiFinding(
		code="fence-unclosed",
		severity="error",
		message="a code fence opens here and never closes",
		span=MdaiSourceSpan(start_line=line, end_line=line),
	)]


def _scan_mdai_body_h1(
	document: MdaiFile, *, fragment: bool = False
) -> list[MdaiFinding]:
	# `@Mdai Heading Standard - H1`. Parse keeps an H1 of the `@Mdai Body`
	# as text where it sits, and the builders refuse to create one. A
	# fragment of an `@Mdai Body` has no `@Mdai Preamble`, so its every line
	# is `@Mdai Body`.
	lines = _current_lines(document)
	if fragment:
		mdai_body_start = 0
	else:
		mdai_preamble_end, boundary = _scan_mdai_preamble_end(lines)
		mdai_body_start = mdai_preamble_end + 1 if boundary else mdai_preamble_end
	findings: list[MdaiFinding] = []
	for token in _scan_mdai_elements(lines[mdai_body_start:]):
		if not isinstance(token, _ScannedMdaiHeading) or token.level != _ROOT_LEVEL:
			continue
		line = mdai_body_start + token.line_index + 1
		findings.append(MdaiFinding(
			code="heading-h1-in-body",
			severity="error",
			message=(
				f"H1 {token.mdai_heading!r} sits in the `@Mdai Body`; the one H1 "
				"is the `@Mdai File Title`"
			),
			span=MdaiSourceSpan(start_line=line, end_line=line),
		))
	return findings


def _first_different_line(*, source: str, rendered: str) -> int:
	source_parts = source.splitlines(keepends=True)
	rendered_parts = rendered.splitlines(keepends=True)
	limit = min(len(source_parts), len(rendered_parts))
	for index in range(limit):
		if source_parts[index] != rendered_parts[index]:
			return index + 1
	if source_parts or rendered_parts:
		return limit + 1
	return 1


def _scan_canonical_form(document: MdaiFile) -> list[MdaiFinding]:
	# One finding at the first line that is not `@Mdai File Standard - Canonical Form`. Singular on purpose: the drift is a property of
	# the file, and the line says where to look. A mutated document is
	# not the loaded file anymore, so the comparison does not apply.
	if not _parsed_revision(document) or document._source_text is None:
		return []
	rendered = document.render()
	if rendered == document._source_text:
		return []
	line = _first_different_line(source=document._source_text, rendered=rendered)
	return [MdaiFinding(
		code="non-canonical-form",
		severity="error",
		message="the file differs from canonical form",
		span=MdaiSourceSpan(start_line=line, end_line=line),
	)]


# =============================================================================
# `@Mdai Fence Standard`. An `mdai` fence is parsed as its
# own document and judged by the scans above. Each `@Concept Reference` in it is
# already judged with the file that holds it, whose text it sits in.
# =============================================================================

_SLOT_MDAI_HEADING_CODES = frozenset({
	"heading-address-delimiter",
	"heading-duplicate",
})


def _has_slot(text: str) -> bool:
	return "[ " in text and " ]" in text


def _is_slot_line(line: str) -> bool:
	stripped = line.strip()
	return stripped.startswith("[ ") and stripped.endswith(" ]")


def _fence_allows(
	finding: MdaiFinding, *, lines: Sequence[str], whole: bool
) -> bool:
	start = finding.span.start_line - 1
	line = lines[start] if 0 <= start < len(lines) else ""
	if finding.code in _SLOT_MDAI_HEADING_CODES:
		mdai_heading_token = _scan_mdai_heading_token(line)
		return mdai_heading_token is not None and _has_slot(mdai_heading_token[1])
	if finding.code == "separator-stray":
		following = next(
			(later for later in lines[start + 1:] if not _is_blank(later)), ""
		)
		return _is_slot_line(following)
	if finding.code == "body-untitled-text":
		written = [
			text
			for text in lines[start:finding.span.end_line]
			if not _is_blank(text)
		]
		return bool(written) and all(_is_slot_line(text) for text in written)
	if finding.code == "heading-missing-separator" and not whole:
		first = next(
			(
				token.line_index
				for token in _scan_mdai_elements(lines)
				if isinstance(token, _ScannedMdaiHeading)
			),
			None,
		)
		return first == start
	return False


def _lint_fenced(content: Sequence[str]) -> list[MdaiFinding]:
	nested = MdaiFile.from_text("\n".join(content) + "\n")
	lines = nested._source_lines or ()
	# An H1 opens a whole file. Anything else is part of an `@Mdai Body`, which has
	# no `@Mdai Preamble`, may open at any level, and is not held to canonical form.
	whole = nested._mdai_file_title is not None
	findings: list[MdaiFinding] = []
	if whole:
		findings.extend(_scan_mdai_preamble_findings(nested))
	findings.extend(_scan_mdai_heading_findings(nested))
	findings.extend(_scan_address_delimiters(nested))
	findings.extend(_scan_missing_h2_separators(nested))
	if whole:
		findings.extend(_scan_untitled_body(nested))
	findings.extend(_scan_stray_separators(nested, fragment=not whole))
	findings.extend(_scan_mdai_body_h1(nested, fragment=not whole))
	findings.extend(_scan_unclosed_fences(nested))
	findings.extend(_scan_mdai_table_format(nested))
	if whole:
		findings.extend(_scan_canonical_form(nested))
	findings.extend(_scan_mdai_fence_findings(nested))
	return [
		finding
		for finding in findings
		if not _fence_allows(finding, lines=lines, whole=whole)
	]


def _scan_mdai_fence_findings(document: MdaiFile) -> list[MdaiFinding]:
	# Read from the loaded lines, so a finding names the line the author
	# sees. After a mutation those lines are stale and the scan does not
	# apply, as with the other source-text scans.
	if not _parsed_revision(document) or document._source_lines is None:
		return []
	findings: list[MdaiFinding] = []
	for opened_at, content in _mdai_fences(document._source_lines):
		# `opened_at` is 0-indexed and the content starts one line below it.
		offset = opened_at + 1
		for finding in _lint_fenced(content):
			findings.append(MdaiFinding(
				code=finding.code,
				severity=finding.severity,
				message=finding.message,
				span=MdaiSourceSpan(
					start_line=finding.span.start_line + offset,
					end_line=finding.span.end_line + offset,
				),
			))
	return findings


# =============================================================================
# `@Concept Reference Standard - Same File Mdai Heading`. A backticked `@Mdai Heading` names
# one in its own file, at the level its hashes say. The file's `mdai` fences
# count, since a template's own prose names each `@Mdai Heading` it lays out.
# =============================================================================

_OWN_MDAI_HEADING_RE = re.compile(r"(?<!`)`(#{2,6}) ([^`]+?)`(?!`)")
_PLACEHOLDER_MDAI_HEADING_RE = re.compile(r"<[^<>]+>")
# A span fenced by two or more backticks quotes its content, backticks and
# all, so an `@Mdai Heading` written inside one is shown, not named.
_QUOTED_SPAN_RE = re.compile(r"(?<!`)(`{2,})(?!`).*?(?<!`)\1(?!`)")


def _collect_own_mdai_headings(
	lines: Sequence[str], *, found: set[tuple[int, str]]
) -> None:
	for token in _scan_mdai_elements(lines):
		if isinstance(token, _ScannedMdaiHeading):
			found.add((token.level, _normalize_address(token.mdai_heading)))
	for _opened_at, content in _mdai_fences(lines):
		_collect_own_mdai_headings(content, found=found)


def _scan_own_mdai_heading_mentions(document: MdaiFile) -> list[MdaiFinding]:
	if _parsed_revision(document) and document._source_lines is not None:
		lines: Sequence[str] = document._source_lines
	else:
		lines = document.render().splitlines()
	mdai_headings: set[tuple[int, str]] = set()
	_collect_own_mdai_headings(lines, found=mdai_headings)
	findings: list[MdaiFinding] = []
	open_run = 0
	for index, line in enumerate(lines):
		after = _step_fence(line, open_run=open_run)
		if open_run or after:
			open_run = after
			continue
		shown = _QUOTED_SPAN_RE.sub(lambda span: " " * len(span.group(0)), line)
		for match in _OWN_MDAI_HEADING_RE.finditer(shown):
			level = len(match.group(1))
			mdai_heading = match.group(2).strip()
			if _PLACEHOLDER_MDAI_HEADING_RE.search(mdai_heading):
				continue
			if (level, _normalize_address(mdai_heading)) in mdai_headings:
				continue
			findings.append(MdaiFinding(
				code="concept-reference-own-heading-missing",
				severity="error",
				message=(
					f"`{match.group(1)} {mdai_heading}` names no H{level} in this "
					"file"
				),
				span=MdaiSourceSpan(start_line=index + 1, end_line=index + 1),
			))
	return findings


def _scan_mdai_heading_findings(document: MdaiFile) -> list[MdaiFinding]:
	findings: list[MdaiFinding] = []
	_scan_sibling_group(document._owner_children(), findings=findings)
	return findings


def _scan_sibling_group(
	siblings: Sequence[MdaiHeadingNode], *, findings: list[MdaiFinding]
) -> None:
	seen: dict[str, MdaiHeadingNode] = {}
	for node in siblings:
		if not node._mdai_heading.strip():
			findings.append(MdaiFinding(
				code="heading-empty",
				severity="error",
				message="an `@Mdai Heading` is empty",
				span=_current_span(node),
			))
		else:
			normalized = _normalize_address(node._mdai_heading)
			if normalized in seen:
				findings.append(MdaiFinding(
					code="heading-duplicate",
					severity="error",
					message=(
						f"`@Mdai Heading` {node._mdai_heading!r} normalizes the same "
						"as an earlier sibling"
					),
					span=_current_span(node),
				))
			else:
				seen[normalized] = node
		_scan_sibling_group(node._children, findings=findings)



def _scan_concept_reference_findings(
	document: MdaiFile, *, context: MdaiResolutionContext
) -> list[MdaiFinding]:
	# Stem resolution and the shape of each `@Concept Reference`, then the walk of each
	# `@Concept Reference Standard - Format - Heading Path` against
	# cached target documents. The loaded lines are the file the author
	# has open; `render()` has already collapsed blanks and inserted
	# separators, so its numbers drift. After a mutation those loaded
	# lines are stale and the render is the text to scan.
	findings: list[MdaiFinding] = []
	if _parsed_revision(document) and document._source_lines is not None:
		text = "\n".join(document._source_lines)
	else:
		text = document.render()
	for concept_reference in check_text_for_concept_references(text, stems=context.stems):
		findings.extend(findings_for_concept_reference(concept_reference, context=context))
	return findings


def findings_for_concept_reference(
	concept_reference: TextualConceptReference,
	*,
	context: MdaiResolutionContext,
) -> list[MdaiFinding]:
	end_line = concept_reference.end_line if concept_reference.end_line is not None else concept_reference.line
	span = MdaiSourceSpan(start_line=concept_reference.line, end_line=end_line)
	if concept_reference.status == "spans_lines":
		return [MdaiFinding(
			code="concept-reference-spans-lines",
			severity="error",
			message="a backtick concept_reference continues onto the next line",
			span=span,
		)]
	if concept_reference.status == "broken":
		return [MdaiFinding(
			code="concept-reference-broken",
			severity="error",
			message=(
				f"`@{concept_reference.concept_name}` resolves to no file"
			),
			span=span,
		)]
	if concept_reference.status == "placeholder_stem":
		return [MdaiFinding(
			code="concept-reference-placeholder-stem",
			severity="error",
			message=(
				f"`@{concept_reference.concept_name}` wraps a real stem in placeholder "
				"brackets"
			),
			span=span,
		)]
	if concept_reference.status == "bare_mention":
		return [MdaiFinding(
			code="concept-reference-bare-mention",
			severity="error",
			message=(
				f"{concept_reference.concept_name!r} names a known @Concept "
				"but is not written as a `@Concept Reference`, in backticks"
			),
			span=span,
		)]
	if concept_reference.status == "valid":
		return _scan_mdai_heading_path_findings(
			concept_reference.concept_name, context=context, span=span
		)
	return []


def _scan_mdai_heading_path_findings(
	concept_name: str,
	*,
	context: MdaiResolutionContext,
	span: MdaiSourceSpan,
) -> list[MdaiFinding]:
	stem, segments = split_mdai_heading_path(concept_name)
	if not segments:
		return []
	if any(not segment.strip() for segment in segments):
		return [MdaiFinding(
			code="concept-reference-heading-malformed",
			severity="error",
			message=f"`@{concept_name}` has an empty `@Mdai Heading`",
			span=span,
		)]
	kind, target = context._mdai_heading_target(stem)
	if kind == "skip" or kind == "collision":
		# Unmapped injected stems, and colliding `.mdai` stems, which the
		# stem-collision rule of `@Mdai Linter Standard - Ecosystem Rules` already
		# reports, are not findings about a
		# `@Concept Reference Standard - Format - Heading Path`.
		return []
	if kind == "non_mdai":
		return [MdaiFinding(
			code="concept-reference-heading-non-mdai",
			severity="error",
			message=(
				f"`@{concept_name}` names an `@Mdai Heading` on a stem that is "
				"not an .mdai file"
			),
			span=span,
		)]
	if target is None:
		return []
	try:
		node = _walk_concept_reference_path(target, segments=segments, required=False)
	except MdaiAmbiguousAddressError:
		return [MdaiFinding(
			code="concept-reference-heading-ambiguous",
			severity="error",
			message=(
				f"`@{concept_name}` matches more than one `@Mdai Heading` in "
				"that document"
			),
			span=span,
		)]
	if node is None:
		return [MdaiFinding(
			code="concept-reference-heading-missing",
			severity="error",
			message=(
				f"`@{concept_name}` does not resolve to an `@Mdai Heading` in "
				"that document"
			),
			span=span,
		)]
	return []
